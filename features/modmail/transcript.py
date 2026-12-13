"""Ticket transcripts and delayed channel deletion.

Owns _ticket_transcript_text, _transcript_file and _ticket_delete_later. Registers
nothing. Depends on config and features.messagelog (attachment descriptions).
"""

import asyncio
import io
import logging
from typing import Any, Dict, List, Optional

import discord

from core.bot import bot
from features.messagelog import _describe_attachments
from features.modmail.config import _modmail_config

log: logging.Logger = logging.getLogger("debt-collector.modmail.transcript")


async def _ticket_transcript_text(channel: discord.TextChannel) -> Optional[str]:
    """Plain-text transcript of a ticket, oldest first."""
    try:
        lines: List[str] = []
        async for message in channel.history(limit=500, oldest_first=True):
            stamp: str = message.created_at.strftime("%Y-%m-%d %H:%M:%S")
            body: str = message.content or ""
            if message.attachments:
                body += (
                    " [attachments: "
                    + _describe_attachments(list(message.attachments))
                    + "]"
                )
            if message.embeds and not body.strip():
                body = "[embed]"
            lines.append(f"[{stamp}] {message.author}: {body}")
        if not lines:
            return None
        return "\n".join(lines)
    except discord.DiscordException as exc:
        bot.log_error("ticket:transcript", exc, guild=channel.guild)
        return None


def _transcript_file(text: str, name: str) -> discord.File:
    """A fresh File per recipient - a BytesIO can only be sent once."""
    return discord.File(io.BytesIO(text.encode("utf-8")), filename=f"{name}.txt")


async def _ticket_delete_later(
    channel: discord.TextChannel, delay: int, number: Any
) -> None:
    """Delete a closed ticket channel after the configured grace period."""
    await asyncio.sleep(max(1, delay))
    guild: discord.Guild = channel.guild
    try:
        await channel.delete(reason=f"Ticket #{number} closed")
        log.info("Ticket #%s channel deleted in guild %s.", number, guild.id)
    except discord.NotFound:
        pass
    except discord.Forbidden:
        log.warning("Can't delete ticket channel %s - missing permissions.", channel.id)
        return
    except discord.HTTPException as exc:
        bot.log_error("ticket:delete", exc, guild=guild)
        return

    config: Dict[str, Any] = _modmail_config(guild.id)
    tickets: Dict[str, Any] = dict(config.get("tickets") or {})
    if tickets.pop(str(channel.id), None) is not None:
        await bot.settings.push_fields(guild.id, {"modmail.tickets": tickets})
