"""/case (look up mod cases) and timed bans: /tempban and tempban_loop, which
lifts expired tempbans stored in guild settings. Registers both commands and
the loop (STARTUP_LOOPS). Depends on core.modlog and core.settings.
"""

import asyncio
import time
from datetime import timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks
from pymongo.errors import PyMongoError

from utils.pagination import build_pages, send_pages
from core.permissions import (
    member_has_perms,
    mod_block_reason,
)
from core.registry import STARTUP_LOOPS
from core.bot import bot
from core.helpers import parse_duration
from core.modlog import send_modlog


@bot.hybrid_command(name="case", description="Show moderation history for a member")
@app_commands.default_permissions(manage_messages=True)
@commands.guild_only()
@app_commands.describe(
    user="Whose history to show", limit="How many entries (default 15)"
)
async def case_cmd(
    ctx: commands.Context,
    user: discord.User,
    limit: app_commands.Range[int, 1, 50] = 15,
):
    if not member_has_perms(ctx.author, manage_messages=True):
        return await ctx.send(
            "❌ You need the **Manage Messages** permission.", ephemeral=True
        )
    try:
        docs = await asyncio.to_thread(
            lambda: list(
                bot.settings.cases.find(
                    {"guildid": str(ctx.guild.id), "target_id": str(user.id)}
                )
                .sort("case_id", -1)
                .limit(int(limit))
            )
        )
    except PyMongoError as exc:
        bot.log_error("case", exc)
        return await ctx.send(
            "⚠️ The case book is unreachable right now.", ephemeral=True
        )

    if not docs:
        return await ctx.send(
            f"✅ No moderation history for {user.mention}.", ephemeral=True
        )

    lines = [
        f"**#{d['case_id']} · {d['action']}** <t:{int(d['at'].replace(tzinfo=timezone.utc).timestamp())}:R>\n"
        f"└ by `{d.get('actor')}` — {discord.utils.escape_mentions(str(d.get('reason') or ''))[:150]}"
        for d in docs
    ]
    pages = build_pages(f"Cases · {user}", lines, discord.Color.orange(), per_page=6)
    await send_pages(ctx, pages, ephemeral=True)


# --------------------------------------------------------------------------- #
# Temporary bans
# --------------------------------------------------------------------------- #


@bot.hybrid_command(name="tempban", description="Ban a member for a set amount of time")
@app_commands.default_permissions(ban_members=True)
@commands.guild_only()
@app_commands.describe(user="Who to ban", duration="e.g. 30m, 6h, 3d, 1w", reason="Why")
async def tempban_cmd(
    ctx: commands.Context,
    user: discord.Member,
    duration: str,
    *,
    reason: Optional[str] = "No reason given",
):
    if not member_has_perms(ctx.author, ban_members=True):
        return await ctx.send(
            "❌ You need the **Ban Members** permission.", ephemeral=True
        )
    block = mod_block_reason(ctx.author, user, ctx.guild.me)
    if block:
        return await ctx.send(f"❌ {block}", ephemeral=True)

    seconds = parse_duration(duration)
    if seconds is None:
        return await ctx.send(
            "❌ I couldn't read that duration. Try `30m`, `6h`, `3d` or `1w`.",
            ephemeral=True,
        )

    until = int(time.time()) + seconds
    await ctx.guild.ban(
        user,
        reason=f"{reason} (tempban by {ctx.author}, {duration})",
        delete_message_seconds=0,
    )

    settings = await bot.settings.fetch_settings(ctx.guild.id)
    tempbans = dict(settings.get("tempbans") or {})
    tempbans[str(user.id)] = {"until": until, "reason": reason, "by": str(ctx.author)}
    await bot.settings.push_fields(ctx.guild.id, {"tempbans": tempbans})

    await ctx.send(
        f"🔨 Banned **{user}** until <t:{until}:f> (<t:{until}:R>). Reason: {discord.utils.escape_mentions(reason or '')}",
        allowed_mentions=discord.AllowedMentions.none(),
    )


@tasks.loop(seconds=60.0)
async def tempban_loop() -> None:
    now = time.time()
    for guild in list(bot.guilds):
        settings = bot.settings.peek_settings(guild.id)
        tempbans = dict(settings.get("tempbans") or {})
        if not tempbans:
            continue
        expired = [uid for uid, data in tempbans.items() if data.get("until", 0) <= now]
        if not expired:
            continue
        for user_id in expired:
            tempbans.pop(user_id, None)
            try:
                await guild.unban(
                    discord.Object(id=int(user_id)), reason="Temporary ban expired"
                )
                await send_modlog(
                    guild,
                    "♻️ Temporary ban expired",
                    f"<@{user_id}> was unbanned automatically.",
                    discord.Color.green(),
                )
            except discord.NotFound:
                pass
            except discord.DiscordException as exc:
                bot.log_error("tempban:unban", exc)
        await bot.settings.push_fields(guild.id, {"tempbans": tempbans})


@tempban_loop.before_loop
async def before_tempban_loop() -> None:
    await bot.wait_until_ready()


# Started / added by DebtCollectorBot.setup_hook (see core/registry.py).
STARTUP_LOOPS.append(tempban_loop)
