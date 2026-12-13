"""/lock, /unlock, /slowmode and /nickname: channel and member controls.
Registers these commands. Depends on core.modlog.
"""

from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from core.permissions import (
    member_has_perms,
    mod_block_reason,
)
from core.bot import bot


@bot.hybrid_command(
    name="lock", description="Lock a channel (block @everyone from sending)"
)
@app_commands.default_permissions(manage_channels=True)
@commands.guild_only()
async def lock_cmd(
    ctx: commands.Context, channel: Optional[discord.TextChannel] = None
):
    if not member_has_perms(ctx.author, manage_channels=True):
        return await ctx.send("❌ You need Manage Channels permission.", ephemeral=True)
    c = channel or ctx.channel
    await c.set_permissions(ctx.guild.default_role, send_messages=False)
    await ctx.send(f"🔒 {c.mention} is now locked.")


@bot.hybrid_command(name="unlock", description="Unlock a channel")
@app_commands.default_permissions(manage_channels=True)
@commands.guild_only()
async def unlock_cmd(
    ctx: commands.Context, channel: Optional[discord.TextChannel] = None
):
    if not member_has_perms(ctx.author, manage_channels=True):
        return await ctx.send("❌ You need Manage Channels permission.", ephemeral=True)
    c = channel or ctx.channel
    await c.set_permissions(ctx.guild.default_role, send_messages=True)
    await ctx.send(f"🔓 {c.mention} is now unlocked.")


@bot.hybrid_command(name="slowmode", description="Set channel slowmode (0 to disable)")
@app_commands.default_permissions(manage_channels=True)
@commands.guild_only()
async def slowmode_cmd(
    ctx: commands.Context, seconds: int, channel: Optional[discord.TextChannel] = None
):
    if not member_has_perms(ctx.author, manage_channels=True):
        return await ctx.send("❌ You need Manage Channels permission.", ephemeral=True)
    c = channel or ctx.channel
    await c.edit(slowmode_delay=max(0, seconds))
    await ctx.send(f"⏱️ Slowmode in {c.mention} set to {seconds}s.")


@bot.hybrid_command(
    name="nickname", description="Change a member's nickname (leave empty to reset)"
)
@app_commands.default_permissions(manage_nicknames=True)
@commands.guild_only()
async def nickname_cmd(
    ctx: commands.Context, user: discord.Member, *, name: Optional[str] = None
):
    if not member_has_perms(ctx.author, manage_nicknames=True):
        return await ctx.send(
            "❌ You need Manage Nicknames permission.", ephemeral=True
        )
    err = mod_block_reason(ctx.author, user, ctx.guild.me)
    if err:
        return await ctx.send(err, ephemeral=True)
    await user.edit(nick=name)
    await ctx.send(f"✅ Changed **{user}**'s nickname.")
