"""_starboard_listener: on a reaction, decide whether a message reaches the
threshold and post or update its starboard entry. Registers the raw reaction
listener on the bot. Depends on render.
"""

import logging
import time
from typing import Any, Dict, Optional

import discord

from core.bot import bot
from features.starboard.render import (
    STARBOARD_MAX_POSTED,
    _STARBOARD_INFLIGHT,
    _sanitize_webhook_name,
    _starboard_best_reaction,
    _starboard_body,
    _starboard_config,
    _starboard_webhook,
)

log: logging.Logger = logging.getLogger("debt-collector.starboard.listener")


@bot.listen("on_raw_reaction_add")
async def _starboard_listener(payload: discord.RawReactionActionEvent) -> None:
    if payload.guild_id is None:
        return
    guild: Optional[discord.Guild] = bot.get_guild(payload.guild_id)
    if guild is None:
        return

    config: Dict[str, Any] = _starboard_config(guild.id)
    if not config.get("enabled") or not config.get("channel_id"):
        return
    if str(payload.emoji) in [str(e) for e in (config.get("blocked_emojis") or [])]:
        return
    if str(payload.channel_id) in [
        str(c) for c in (config.get("ignored_channels") or [])
    ]:
        return

    posted: Dict[str, Any] = dict(config.get("posted") or {})
    for k, v in list(posted.items()):
        if isinstance(v, str):
            posted[k] = {"relayed": v, "last": 0, "count_msg": None}

    if payload.message_id in _STARBOARD_INFLIGHT:
        return

    already_posted = str(payload.message_id) in posted
    if already_posted:
        posted_data = posted[str(payload.message_id)]
        last_update = posted_data.get("last", 0)
        if time.time() - last_update < 7200:
            return
        if not posted_data.get("count_msg"):
            return

    source: Any = guild.get_channel(payload.channel_id)
    board: Any = guild.get_channel(int(config["channel_id"]))
    if not isinstance(source, discord.TextChannel) or not isinstance(
        board, discord.TextChannel
    ):
        return
    if source.id == board.id:
        return
    if getattr(source, "is_nsfw", lambda: False)() and not board.is_nsfw():
        return  # never relay age-restricted content into a normal channel

    try:
        message: discord.Message = await source.fetch_message(payload.message_id)
    except discord.DiscordException:
        return
    if message.author.bot and not config.get("allow_bots"):
        return

    emoji, count = await _starboard_best_reaction(message, config)
    if emoji is None or count < int(config.get("threshold") or 3):
        return

    _STARBOARD_INFLIGHT.add(payload.message_id)
    try:
        if already_posted:
            posted_data = posted[str(payload.message_id)]
            count_msg_id = posted_data.get("count_msg")
            if count_msg_id:
                try:
                    count_msg = await board.fetch_message(int(count_msg_id))
                    await count_msg.edit(
                        content=f"{emoji} **{count}** · from {source.mention}"
                    )
                except discord.DiscordException:
                    pass
            posted_data["last"] = int(time.time())
            await bot.settings.push_fields(guild.id, {"starboard.posted": posted})
            return

        hook: Optional[discord.Webhook] = await _starboard_webhook(board)
        if hook is None:
            return

        author: Any = message.author
        try:
            relayed = await hook.send(
                content=_starboard_body(message),
                username=_sanitize_webhook_name(
                    getattr(author, "display_name", str(author))
                ),
                avatar_url=author.display_avatar.url,
                allowed_mentions=discord.AllowedMentions.none(),
                wait=True,
            )
        except discord.NotFound:
            # Webhook was deleted out from under us - drop it and retry next time.
            bot.starboard_webhooks.pop(board.id, None)
            await bot.settings.push_fields(
                guild.id,
                {"starboard.webhook_id": None, "starboard.webhook_token": None},
            )
            return
        except discord.DiscordException as exc:
            bot.log_error("starboard:send", exc, guild=guild)
            return

        count_msg_id = None
        if config.get("show_count") and relayed is not None:
            try:
                count_msg = await board.send(
                    f"{emoji} **{count}** · from {source.mention}",
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                count_msg_id = str(count_msg.id)
            except discord.DiscordException:
                pass

        posted[str(payload.message_id)] = {
            "relayed": str(getattr(relayed, "id", "1")),
            "last": int(time.time()),
            "count_msg": count_msg_id,
        }
        if len(posted) > STARBOARD_MAX_POSTED:
            for stale in list(posted)[: len(posted) - STARBOARD_MAX_POSTED]:
                posted.pop(stale, None)
        await bot.settings.push_fields(guild.id, {"starboard.posted": posted})
        log.info(
            "Starboard relayed message %s (%s x%d) in guild %s.",
            payload.message_id,
            emoji,
            count,
            guild.id,
        )
    finally:
        _STARBOARD_INFLIGHT.discard(payload.message_id)
