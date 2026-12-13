"""/warn, /warnings and /clearwarns: member warnings stored as mod cases.
Registers these commands. Depends on core.modlog.
"""

import time
from typing import List, Optional

import discord
from discord import app_commands
from discord.ext import commands

from utils.pagination import build_pages, send_pages
from core.permissions import (
    member_has_perms,
)
from core.bot import bot
from core.modlog import post_modlog


@bot.hybrid_command(
    name="warn",
    description="Log a warning against a member and DM them the reason",
)
@app_commands.default_permissions(manage_messages=True)
@commands.guild_only()
async def warn_cmd(
    ctx: commands.Context,
    user: discord.Member,
    *,
    reason: Optional[str] = "No reason given",
    dm: bool = False,
):
    if not member_has_perms(ctx.author, manage_messages=True):
        return await ctx.send("❌ You need Manage Messages permission.", ephemeral=True)
    settings = await bot.settings.fetch_settings(ctx.guild.id)
    warns = settings.setdefault("warns", {})
    uw = warns.setdefault(str(user.id), [])
    if dm:
        try:
            await user.send(
                f"You have been warned in **{ctx.guild.name}**. Reason: {reason}"
            )
        except discord.DiscordException:
            pass
    uw.append({"reason": reason, "by": ctx.author.id, "at": int(time.time())})
    await bot.settings.push_settings(ctx.guild.id, {"warns": warns})
    await ctx.send(f"⚠️ **{user}** was warned. Reason: {reason}")
    embed = discord.Embed(title="Member Warned", color=discord.Color.gold())
    embed.add_field(name="User", value=f"{user} ({user.id})", inline=False)
    embed.add_field(
        name="Moderator", value=f"{ctx.author} ({ctx.author.id})", inline=False
    )
    embed.add_field(name="Reason", value=reason, inline=False)
    await post_modlog(ctx.guild, embed)


@bot.hybrid_command(name="warnings", description="Show a member's warnings")
@app_commands.default_permissions(manage_messages=True)
@commands.guild_only()
@app_commands.describe(user="Whose warnings to show")
async def warnings_cmd(ctx: commands.Context, user: discord.Member):
    settings = await bot.settings.fetch_settings(ctx.guild.id)
    uw = settings.get("warns", {}).get(str(user.id), [])
    if not uw:
        return await ctx.send(f"**{user}** has no warnings.", ephemeral=True)

    lines: List[str] = [
        f"**#{position}** · <t:{w['at']}:d> by <@{w['by']}>\n└ {str(w['reason'])[:300]}"
        for position, w in enumerate(uw, start=1)
    ]
    pages = build_pages(
        f"Warnings for {user}",
        lines,
        discord.Color.red(),
        per_page=6,
        thumbnail=user.display_avatar.url,
        footer=f"{len(uw)} total",
    )
    await send_pages(ctx, pages, ephemeral=True)


@bot.hybrid_command(name="clearwarns", description="Clear a member's warnings")
@app_commands.default_permissions(manage_messages=True)
@commands.guild_only()
async def clearwarns_cmd(ctx: commands.Context, user: discord.Member):
    if not member_has_perms(ctx.author, manage_messages=True):
        return await ctx.send("❌ You need Manage Messages permission.", ephemeral=True)
    settings = await bot.settings.fetch_settings(ctx.guild.id)
    warns = settings.get("warns", {})
    if str(user.id) in warns:
        del warns[str(user.id)]
        await bot.settings.push_settings(ctx.guild.id, {"warns": warns})

    strike_key = (ctx.guild.id, user.id)
    if strike_key in bot.automod_strikes:
        bot.automod_strikes[strike_key] = []

    await ctx.send(f"✅ Cleared warnings for **{user}**.")
    embed = discord.Embed(title="Warnings Cleared", color=discord.Color.green())
    embed.add_field(name="User", value=f"{user} ({user.id})", inline=False)
    embed.add_field(
        name="Moderator", value=f"{ctx.author} ({ctx.author.id})", inline=False
    )
    await post_modlog(ctx.guild, embed)
