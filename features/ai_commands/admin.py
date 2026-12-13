"""/ai ignore, reset and stats: who the AI ignores, wiping a channel's memory,
and usage counters. Registers these /ai subcommands. Depends on group.
"""

from typing import Literal, Optional, Union

import discord
from discord import app_commands
from discord.ext import commands

from core.bot import bot
from features.ai import (
    _ai_daily_key,
    _ai_save,
    _clear_ai_history,
    ai_config,
)
from features.ai_commands.group import (
    _require_ai_admin,
    _saved_mark,
    _saved_suffix,
    ai_group,
)


@ai_group.command(
    name="ignore", description="Exclude users or roles from the AI entirely"
)
@app_commands.describe(action="add, remove or list", target="A member or a role")
async def ai_ignore(
    ctx: commands.Context,
    action: Literal["add", "remove", "list"],
    target: Optional[Union[discord.Member, discord.Role]] = None,
):
    if not await _require_ai_admin(ctx):
        return
    config = ai_config(ctx.guild.id)
    users = list(config.get("ignored_users") or [])
    roles = list(config.get("ignored_roles") or [])

    if action == "list":
        text = "**Users:** " + (" ".join(f"<@{u}>" for u in users[:20]) or "none")
        text += "\n**Roles:** " + (" ".join(f"<@&{r}>" for r in roles[:20]) or "none")
        return await ctx.send(
            text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
        )

    if target is None:
        return await ctx.send(
            "❌ Give me a member or a role to add/remove.", ephemeral=True
        )

    bucket = roles if isinstance(target, discord.Role) else users
    target_id = str(target.id)
    if action == "add":
        if target_id not in bucket:
            bucket.append(target_id)
        verb = "will be ignored by"
    else:
        if target_id in bucket:
            bucket.remove(target_id)
        verb = "is no longer ignored by"

    saved = await _ai_save(ctx.guild.id, ignored_users=users, ignored_roles=roles)
    await ctx.send(
        f"{_saved_mark(saved)} {target.mention} {verb} the AI.{_saved_suffix(saved)}",
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )


@ai_group.command(name="reset", description="Wipe the AI's memory of a channel")
@app_commands.describe(channel="Channel to forget (default: this one)")
async def ai_reset(
    ctx: commands.Context, channel: Optional[discord.TextChannel] = None
):
    if not await _require_ai_admin(ctx):
        return
    target = channel or ctx.channel
    await _clear_ai_history(target.id)
    await ctx.send(f"🧠 Memory wiped for {target.mention}.", ephemeral=True)


@ai_group.command(name="stats", description="AI usage since the last restart")
async def ai_stats_cmd(ctx: commands.Context):
    if not await _require_ai_admin(ctx):
        return
    config = ai_config(ctx.guild.id)
    used = bot.ai_daily.get(_ai_daily_key(ctx.guild.id), 0)
    limit = int(config.get("daily_limit") or 0)
    totals = {
        key: sum(stat.get(key, 0) for stat in bot.ai_stats.values())
        for key in ("ok", "fail", "blocked")
    }
    tracked = sum(len(v) for v in bot.ai_history_buffer.values())
    await ctx.send(
        embed=discord.Embed(
            title="AI stats",
            description=(
                f"**Today in this server:** {used} replies"
                + (f" / {limit} allowed" if limit else " (no cap)")
                + f"\n**Since restart (all servers):** {totals['ok']} ok · "
                f"{totals['fail']} failed · {totals['blocked']} blocked\n"
                f"**Channels in memory:** {len(bot.ai_history_buffer)} "
                f"({tracked} messages buffered, {len(bot.ai_history_dirty)} awaiting save)"
            ),
            color=discord.Color.blurple(),
        ),
        ephemeral=True,
    )
