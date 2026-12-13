"""/afk and the AFK hooks called from features.pipeline: _handle_afk_return
(clear AFK when the member talks) and _handle_afk_mentions (tell people who
mention an AFK member). Registers /afk. AFK state lives on the bot (afk_state).
"""

import time
from typing import List, Optional

import discord
from discord import app_commands
from discord.ext import commands

from core.config import AFK_GRACE_SECONDS, AfkPing, AfkRecord
from core.bot import bot
from core.helpers import humanize_seconds


@bot.hybrid_command(
    name="afk", description="Mark yourself AFK; pings are collected until you return."
)
@commands.guild_only()
@app_commands.describe(reason="Why you are going AFK (optional).")
async def afk(ctx: commands.Context, *, reason: str = "AFK") -> None:
    bot.afk_state[ctx.author.id] = AfkRecord(reason=reason[:300], since=time.time())
    await ctx.send(
        f"💤 {ctx.author.mention} is now AFK: **{discord.utils.escape_mentions(reason[:300])}**",
        allowed_mentions=discord.AllowedMentions.none(),
    )


async def _handle_afk_return(message: discord.Message) -> None:
    """Clear AFK only after the 15s grace window, then print the ping summary."""
    record: Optional[AfkRecord] = bot.afk_state.get(message.author.id)
    if record is None:
        return
    elapsed: float = time.time() - record.since
    if elapsed < AFK_GRACE_SECONDS:
        return  # inside the grace window — AFK status stays
    bot.afk_state.pop(message.author.id, None)

    embed: discord.Embed = discord.Embed(
        title="👋 Welcome back!",
        description=(
            f"{message.author.mention}, your AFK status has been removed "
            f"(away for {humanize_seconds(elapsed)})."
        ),
        color=discord.Color.green(),
    )
    if record.pings:
        lines: List[str] = []
        for ping in record.pings[-10:]:
            ago: str = humanize_seconds(time.time() - ping.timestamp)
            content_text: str = (
                ping.content if len(ping.content) <= 80 else ping.content[:80] + "…"
            )
            lines.append(
                f"• **{ping.author}** — {ago} ago: {content_text or '*<no text>*'}"
            )
        overflow: str = (
            f"\n…and {len(record.pings) - 10} more." if len(record.pings) > 10 else ""
        )
        embed.add_field(
            name=f"📬 Pings while you were away ({len(record.pings)})",
            value=("\n".join(lines) + overflow)[:1024],
            inline=False,
        )
    else:
        embed.add_field(
            name="📬 Pings",
            value="Nobody pinged you while you were away.",
            inline=False,
        )
    await message.channel.send(
        embed=embed, allowed_mentions=discord.AllowedMentions.none()
    )


async def _handle_afk_mentions(message: discord.Message) -> None:
    """Log pings against AFK users and announce their AFK status."""
    notices: List[str] = []
    for user in message.mentions:
        record: Optional[AfkRecord] = bot.afk_state.get(user.id)
        if record is None or user.id == message.author.id:
            continue
        record.pings.append(
            AfkPing(
                author=str(message.author),
                content=message.content[:200],
                timestamp=time.time(),
                jump_url=message.jump_url,
            )
        )
        notices.append(
            f"💤 **{getattr(user, 'display_name', str(user))}** is AFK "
            f"({humanize_seconds(time.time() - record.since)} ago): {record.reason}"
        )
    if notices:
        await message.channel.send(
            "\n".join(notices[:5]), allowed_mentions=discord.AllowedMentions.none()
        )
