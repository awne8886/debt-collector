"""The AI message handler, called from the on_message pipeline.

Owns _handle_ai (load settings off-loop, filter, decide, prompt, reply, remember),
_ai_is_ignored and _reply_target_is_bot. Registers nothing itself. Depends on every
other features.ai module.
"""

import asyncio
import logging
import random
import time
from typing import Any, Dict, Optional, Tuple

import discord
from pymongo.errors import PyMongoError

from core.config import COMMAND_PREFIX
from core.bot import bot
from core.helpers import sanitize_mass_pings
from features.ai.config import (
    AI_ACTIVE_START_CHANCE,
    AI_CONTEXT_TURNS,
    AI_CONVO_WINDOW,
    ai_config,
)
from features.ai.abuse import _ai_abuse_reason, _ai_normalize
from features.ai.history import _ai_remember, _clear_ai_history, _get_ai_history
from features.ai.quota import _ai_quota_left, _ai_quota_spend
from features.ai.prompt import (
    _ai_names,
    _ai_reply_leaks_prompt,
    _ai_word_limit,
    _format_history,
    _strip_thought_blocks,
    build_system_prompt,
    chunk_text,
)
from features.ai.providers import ai_generate_reply

log: logging.Logger = logging.getLogger("debt-collector.ai.handler")


async def _reply_target_is_bot(
    message: discord.Message,
) -> Tuple[bool, Optional[discord.Message]]:
    reference = message.reference
    if reference is None or reference.message_id is None:
        return False, None
    resolved = reference.resolved
    if isinstance(resolved, discord.Message):
        target = resolved
    else:
        try:
            target = await message.channel.fetch_message(reference.message_id)
        except Exception:
            return False, None
    return bool(bot.user and target.author.id == bot.user.id), target


def _ai_is_ignored(config: Dict[str, Any], member: discord.abc.User) -> bool:
    user_id = str(member.id)
    if user_id in (config.get("optout") or []):
        return True
    if user_id in (config.get("ignored_users") or []):
        return True
    ignored_roles = set(config.get("ignored_roles") or [])
    if ignored_roles:
        member_roles = {str(r.id) for r in getattr(member, "roles", [])}
        if member_roles & ignored_roles:
            return True
    return False


async def _handle_ai(message: discord.Message) -> None:
    """Store channel chatter and decide whether the AI should answer."""
    trigger_message = message
    assert trigger_message.guild is not None
    if trigger_message.author.bot or bot.user is None:
        return

    # Load the guild off the event loop. If Mongo can't answer, skip this message
    # rather than reply without the guild's personas; the next message retries.
    try:
        await bot.settings.fetch_settings(trigger_message.guild.id, strict=True)
    except PyMongoError as exc:
        log.warning(
            "AI skipped a message in guild %s: its settings could not be loaded (%s).",
            trigger_message.guild.id,
            exc,
        )
        return
    config = ai_config(trigger_message.guild.id)
    if not config["enabled"]:
        return

    channel_id = trigger_message.channel.id
    if str(channel_id) not in (config.get("channels") or []):
        return

    guild_prefix = bot.settings.peek_settings(trigger_message.guild.id).get(
        "prefix", COMMAND_PREFIX
    )
    content = trigger_message.content or ""
    if content.startswith(guild_prefix) or content.startswith(COMMAND_PREFIX):
        return
    if _ai_is_ignored(config, trigger_message.author):
        return

    history = await _get_ai_history(channel_id)
    replying_to_bot, replied_message = await _reply_target_is_bot(trigger_message)
    is_mentioned = (
        bot.user.mentioned_in(trigger_message) and not trigger_message.mention_everyone
    )
    addressed: bool = bool(is_mentioned or replying_to_bot)

    abuse: Optional[str] = _ai_abuse_reason(trigger_message, addressed=addressed)
    if abuse is not None:
        log.debug(
            "AI ignored a message in channel %s from %s (%s).",
            channel_id,
            trigger_message.author.id,
            abuse,
        )
        return

    text = content.strip()
    if not text and trigger_message.stickers:
        names = ", ".join(sticker.name for sticker in trigger_message.stickers)
        text = f"[sticker: {names[:100]}]"
    if not text and trigger_message.attachments:
        text = "[attachment]"
    trigger_entry: Dict[str, Any] = {
        "role": "user",
        "author": trigger_message.author.display_name,
        "author_id": trigger_message.author.id,
        "message_id": trigger_message.id,
        "content": text[:1500],
        "timestamp": time.time(),
    }
    if replied_message is not None:
        replied_author = getattr(replied_message, "author", None)
        if replied_author is not None:
            trigger_entry["reply_to_name"] = getattr(
                replied_author, "display_name", None
            ) or str(replied_author)
            trigger_entry["reply_to_id"] = replied_author.id
        # Quote the replied-to text unless the transcript already shows it.
        replied_text: str = str(getattr(replied_message, "content", "") or "")
        recent_texts = {
            _ai_normalize(str(m.get("content") or "")) for m in history[-AI_CONTEXT_TURNS:]
        }
        if replied_text and _ai_normalize(replied_text) not in recent_texts:
            trigger_entry["reply_to_text"] = replied_text[:300]
    if text:
        _ai_remember(channel_id, trigger_entry)

    now = time.time()
    last_ai = bot.ai_active_conversations.get(channel_id, 0.0)
    elapsed = now - last_ai
    base_chance = float(config.get("probability") or 0.0)

    if is_mentioned or replying_to_bot:
        should_reply = True
    elif elapsed < AI_CONVO_WINDOW:
        decayed = base_chance + (AI_ACTIVE_START_CHANCE - base_chance) * (
            1.0 - (elapsed / AI_CONVO_WINDOW)
        )
        should_reply = random.random() < max(base_chance, decayed) / 100.0
    else:
        should_reply = base_chance > 0 and random.random() < base_chance / 100.0

    if not should_reply:
        return
    if not (is_mentioned or replying_to_bot) and now < bot.ai_next_fire.get(
        channel_id, 0.0
    ):
        return
    if (
        _ai_quota_left(trigger_message.guild.id, int(config.get("daily_limit") or 0))
        <= 0
    ):
        return

    lock = bot.ai_locks.setdefault(channel_id, asyncio.Lock())

    async with lock:
        now_in_lock = time.time()
        if not (is_mentioned or replying_to_bot) and now_in_lock < bot.ai_next_fire.get(
            channel_id, 0.0
        ):
            return

        history = await _get_ai_history(channel_id)
        # Claim the cooldown before the network call so a burst can't double-fire.
        bot.ai_next_fire[channel_id] = now_in_lock + float(
            config.get("cooldown") or 60.0
        )
        bot.ai_active_conversations[channel_id] = now_in_lock
        _ai_quota_spend(trigger_message.guild.id)

        speaker_id: str = str(trigger_message.author.id)
        if not trigger_entry["content"]:
            trigger_entry["content"] = "[message with no text]"
        names: Dict[str, str] = _ai_names(
            trigger_message.guild,
            history,
            {speaker_id: trigger_message.author.display_name},
        )
        relevant_ids = [speaker_id] + [
            str(m.get("author_id"))
            for m in history[-AI_CONTEXT_TURNS:]
            if m.get("author_id") and m.get("role") == "user"
        ]
        system_prompt = build_system_prompt(
            trigger_message.guild,
            channel_id,
            config,
            relevant_ids,
            speaker_id=speaker_id,
            names=names,
        )
        # Ends with the trigger message, whatever was said while this one waited.
        messages = _format_history(history, names, trigger_entry)
        if not messages:
            return

        try:
            async with trigger_message.channel.typing():
                reply, provider = await ai_generate_reply(
                    trigger_message.guild.id, system_prompt, messages, config
                )
        except discord.HTTPException as exc:
            if exc.status == 429:
                bot.log_error("ai:typing_ratelimit", exc)
            else:
                bot.log_error("ai:typing", exc)
            reply, provider = await ai_generate_reply(
                trigger_message.guild.id, system_prompt, messages, config
            )

        if not reply:
            return

        reply = _strip_thought_blocks(reply)
        leak: Optional[str] = _ai_reply_leaks_prompt(
            reply, system_prompt, _ai_word_limit(config)
        )
        if leak is not None:
            log.warning(
                "Suppressed AI reply in channel %s (%s, provider %s).",
                channel_id,
                leak,
                provider,
            )
            bot.log_error(
                f"ai:leak_suppressed ({leak})", reply[:200], guild=trigger_message.guild
            )
            bot.ai_next_fire[channel_id] = time.time() + float(
                config.get("cooldown") or 60.0
            )
            return

        if (
            "I’m sorry, but I can’t help with that" in reply
            or "I'm sorry, but I can't help with that" in reply
        ):
            bot.log_error(
                "ai:refusal",
                "AI responded with a refusal. Resetting channel history.",
                guild=trigger_message.guild,
            )
            await _clear_ai_history(channel_id)
            return

        safe = sanitize_mass_pings(reply)
        chunks = chunk_text(safe)
        if not chunks:
            return

        try:
            sent = await trigger_message.reply(
                chunks[0],
                mention_author=False,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            for extra in chunks[1:]:
                sent = await sent.channel.send(
                    extra, allowed_mentions=discord.AllowedMentions.none()
                )
        except discord.HTTPException as exc:
            bot.log_error("ai:send", exc)
            return

        _ai_remember(
            channel_id,
            {
                "role": "model",
                "author": bot.user.display_name,
                "author_id": bot.user.id,
                "content": safe[:1500],
                "provider": provider,
                "timestamp": time.time(),
            },
        )
        bot.ai_next_fire[channel_id] = time.time() + float(
            config.get("cooldown") or 60.0
        )
        bot.ai_active_conversations[channel_id] = time.time()
