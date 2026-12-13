"""Starboard config and how an entry is built.

Owns the limits, the in-flight set, _starboard_config, the per-channel webhook
(_starboard_webhook, cached on the bot), _starboard_best_reaction and
_starboard_body. Registers nothing. Depends on core.
"""

import copy
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import discord

from core.config import DEFAULT_SETTINGS
from core.bot import bot

log: logging.Logger = logging.getLogger("debt-collector.starboard.render")


# --------------------------------------------------------------------------- #
# Starboard
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# Starboard - any emoji, relayed through a webhook as the original author
# --------------------------------------------------------------------------- #

STARBOARD_MAX_POSTED: int = 500
STARBOARD_CONTENT_BUDGET: int = 1800
_STARBOARD_DISCORD_RE: re.Pattern = re.compile(r"discord", re.IGNORECASE)
_STARBOARD_INFLIGHT: set = set()


def _starboard_config(guild_id: int) -> Dict[str, Any]:
    stored: Dict[str, Any] = bot.settings.peek_settings(guild_id).get("starboard") or {}
    config: Dict[str, Any] = copy.deepcopy(DEFAULT_SETTINGS["starboard"])
    for key, value in stored.items():
        if key in config:
            config[key] = value
    return config


def _sanitize_webhook_name(raw: str) -> str:
    """Discord rejects webhook usernames containing 'discord' or over 80 chars."""
    cleaned: str = _STARBOARD_DISCORD_RE.sub("d\u200bscord", raw or "").strip()
    cleaned = cleaned[:80].strip()
    return cleaned or "Member"


async def _starboard_webhook(channel: discord.TextChannel) -> Optional[discord.Webhook]:
    """Reusable webhook for the board channel, cached in memory and in settings."""
    cached: Optional[discord.Webhook] = bot.starboard_webhooks.get(channel.id)
    if cached is not None:
        return cached

    config: Dict[str, Any] = _starboard_config(channel.guild.id)
    stored_id: Any = config.get("webhook_id")
    stored_token: Any = config.get("webhook_token")
    if stored_id and stored_token and bot.http_session is not None:
        hook: discord.Webhook = discord.Webhook.partial(
            int(stored_id), str(stored_token), session=bot.http_session
        )
        bot.starboard_webhooks[channel.id] = hook
        return hook

    permissions: discord.Permissions = channel.permissions_for(channel.guild.me)
    if not permissions.manage_webhooks:
        log.warning(
            "Starboard needs Manage Webhooks in channel %s (guild %s).",
            channel.id,
            channel.guild.id,
        )
        return None

    try:
        existing: List[discord.Webhook] = await channel.webhooks()
        hook = discord.utils.find(
            lambda w: w.token is not None
            and w.user is not None
            and bot.user is not None
            and w.user.id == bot.user.id,
            existing,
        )
        if hook is None:
            hook = await channel.create_webhook(
                name="Starboard", reason="Starboard message relay"
            )
    except discord.DiscordException as exc:
        bot.log_error("starboard:webhook", exc, guild=channel.guild)
        return None

    bot.starboard_webhooks[channel.id] = hook
    await bot.settings.push_fields(
        channel.guild.id,
        {
            "starboard.webhook_id": str(hook.id),
            "starboard.webhook_token": str(hook.token),
        },
    )
    return hook


async def _starboard_best_reaction(
    message: discord.Message, config: Dict[str, Any]
) -> Tuple[Optional[str], int]:
    """Highest-counting eligible reaction on a message, as (emoji, count)."""
    blocked: List[str] = [str(e) for e in (config.get("blocked_emojis") or [])]
    allow_self: bool = bool(config.get("self_star"))

    best_emoji: Optional[str] = None
    best_count: int = 0

    sorted_reactions = sorted(
        message.reactions, key=lambda r: int(r.count or 0), reverse=True
    )
    for reaction in sorted_reactions:
        token: str = str(reaction.emoji)
        if token in blocked:
            continue
        count: int = int(reaction.count or 0)

        if count <= best_count:
            break

        if not allow_self and count:
            try:
                async for user in reaction.users(limit=100):
                    if user.id == message.author.id:
                        count -= 1
                        break
            except discord.DiscordException:
                pass

        if count > best_count:
            best_emoji, best_count = token, count

    return best_emoji, best_count


def _starboard_body(message: discord.Message) -> str:
    """Original text plus attachment links, with the jump link appended last."""
    parts: List[str] = []
    content: str = (message.content or "").strip()
    if content:
        parts.append(content[:STARBOARD_CONTENT_BUDGET])

    for attachment in message.attachments[:4]:
        parts.append(attachment.url)
    if message.stickers:
        parts.append(
            "*(sticker: " + ", ".join(s.name for s in message.stickers[:3])[:80] + ")*"
        )
    if not parts:
        parts.append("*(no text content)*")

    parts.append(f"\n[\u21aa jump to the original message]({message.jump_url})")
    return "\n".join(parts)[:2000]
