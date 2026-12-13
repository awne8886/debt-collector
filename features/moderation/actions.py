"""/ban, /unban, /kick, /softban, /timeout and /untimeout.

Each checks the mod hierarchy (core.permissions.mod_block_reason), acts, records a
case and posts to the mod log (core.modlog). Registers these commands.
"""

from datetime import timedelta
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from core.permissions import (
    member_has_perms,
    mod_block_reason,
)
from core.bot import bot
from core.modlog import post_modlog


# --------------------------------------------------------------------------- #
# MODERATION & UTILITY
# --------------------------------------------------------------------------- #


@bot.hybrid_command(
    name="ban",
    description="Permanently ban a member from the server",
)
@app_commands.default_permissions(ban_members=True)
@commands.guild_only()
async def ban_cmd(
    ctx: commands.Context,
    user: discord.Member,
    *,
    reason: Optional[str] = "No reason given",
    dm: bool = False,
):
    if not member_has_perms(ctx.author, ban_members=True):
        return await ctx.send("❌ You need Ban Members permission.", ephemeral=True)
    err = mod_block_reason(ctx.author, user, ctx.guild.me)
    if err:
        return await ctx.send(err, ephemeral=True)
    if dm:
        try:
            await user.send(
                f"You have been banned from **{ctx.guild.name}**. Reason: {reason}"
            )
        except discord.DiscordException:
            pass
    await user.ban(reason=reason)
    await ctx.send(f"🔨 **{user}** was banned. Reason: {reason}")
    embed = discord.Embed(title="Member Banned", color=discord.Color.red())
    embed.add_field(name="User", value=f"{user} ({user.id})", inline=False)
    embed.add_field(
        name="Moderator", value=f"{ctx.author} ({ctx.author.id})", inline=False
    )
    embed.add_field(name="Reason", value=reason, inline=False)
    await post_modlog(ctx.guild, embed)


@bot.hybrid_command(name="unban", description="Unban a user by their ID")
@app_commands.default_permissions(ban_members=True)
@commands.guild_only()
async def unban_cmd(ctx: commands.Context, user_id: str):
    if not member_has_perms(ctx.author, ban_members=True):
        return await ctx.send("❌ You need Ban Members permission.", ephemeral=True)
    try:
        user = await bot.fetch_user(int(user_id))
        await ctx.guild.unban(user)
        await ctx.send(f"✅ **{user}** was unbanned.")
        embed = discord.Embed(title="Member Unbanned", color=discord.Color.green())
        embed.add_field(name="User", value=f"{user} ({user.id})", inline=False)
        embed.add_field(
            name="Moderator", value=f"{ctx.author} ({ctx.author.id})", inline=False
        )
        await post_modlog(ctx.guild, embed)
    except Exception as e:
        await ctx.send(f"❌ Failed to unban: {e}", ephemeral=True)


@bot.hybrid_command(
    name="kick",
    description="Remove a member; they can rejoin with a new invite",
)
@app_commands.default_permissions(kick_members=True)
@commands.guild_only()
async def kick_cmd(
    ctx: commands.Context,
    user: discord.Member,
    *,
    reason: Optional[str] = "No reason given",
    dm: bool = False,
):
    if not member_has_perms(ctx.author, kick_members=True):
        return await ctx.send("❌ You need Kick Members permission.", ephemeral=True)
    err = mod_block_reason(ctx.author, user, ctx.guild.me)
    if err:
        return await ctx.send(err, ephemeral=True)
    if dm:
        try:
            await user.send(
                f"You have been kicked from **{ctx.guild.name}**. Reason: {reason}"
            )
        except discord.DiscordException:
            pass
    await user.kick(reason=reason)
    await ctx.send(f"👢 **{user}** was kicked. Reason: {reason}")
    embed = discord.Embed(title="Member Kicked", color=discord.Color.orange())
    embed.add_field(name="User", value=f"{user} ({user.id})", inline=False)
    embed.add_field(
        name="Moderator", value=f"{ctx.author} ({ctx.author.id})", inline=False
    )
    embed.add_field(name="Reason", value=reason, inline=False)
    await post_modlog(ctx.guild, embed)


@bot.hybrid_command(
    name="softban",
    description="Ban and immediately unban a member to delete their recent messages",
)
@app_commands.default_permissions(ban_members=True)
@commands.guild_only()
async def softban_cmd(
    ctx: commands.Context,
    user: discord.Member,
    *,
    reason: Optional[str] = "No reason given",
    dm: bool = False,
):
    if not member_has_perms(ctx.author, ban_members=True):
        return await ctx.send("❌ You need Ban Members permission.", ephemeral=True)
    err = mod_block_reason(ctx.author, user, ctx.guild.me)
    if err:
        return await ctx.send(err, ephemeral=True)
    if dm:
        try:
            await user.send(
                f"You have been softbanned from **{ctx.guild.name}**. Reason: {reason}\nThis removes your recent messages, but you can rejoin with a new invite."
            )
        except discord.DiscordException:
            pass

    try:
        await user.ban(reason=f"Softban: {reason}", delete_message_days=7)
        await ctx.guild.unban(user, reason="Softban release")
        await ctx.send(f"🔨 **{user}** was softbanned. Reason: {reason}")
        embed = discord.Embed(title="Member Softbanned", color=discord.Color.orange())
        embed.add_field(name="User", value=f"{user} ({user.id})", inline=False)
        embed.add_field(
            name="Moderator", value=f"{ctx.author} ({ctx.author.id})", inline=False
        )
        embed.add_field(name="Reason", value=reason, inline=False)
        await post_modlog(ctx.guild, embed)
    except discord.Forbidden:
        await ctx.send("❌ I do not have permission to ban that user.", ephemeral=True)
    except discord.HTTPException as e:
        await ctx.send(f"❌ Failed to softban: {e}", ephemeral=True)


@bot.hybrid_command(name="timeout", description="Time a member out (mute)")
@app_commands.default_permissions(moderate_members=True)
@commands.guild_only()
async def timeout_cmd(
    ctx: commands.Context,
    user: discord.Member,
    minutes: int,
    *,
    reason: Optional[str] = "No reason given",
    dm: bool = False,
):
    if not member_has_perms(ctx.author, moderate_members=True):
        return await ctx.send("❌ You need Timeout permission.", ephemeral=True)
    err = mod_block_reason(ctx.author, user, ctx.guild.me)
    if err:
        return await ctx.send(err, ephemeral=True)
    if dm:
        try:
            await user.send(
                f"You have been timed out in **{ctx.guild.name}** for {minutes}m. Reason: {reason}"
            )
        except discord.DiscordException:
            pass
    await user.timeout(
        discord.utils.utcnow() + timedelta(minutes=minutes), reason=reason
    )
    await ctx.send(f"🤐 **{user}** is timed out for {minutes}m. Reason: {reason}")
    embed = discord.Embed(title="Member Timed Out", color=discord.Color.orange())
    embed.add_field(name="User", value=f"{user} ({user.id})", inline=False)
    embed.add_field(
        name="Moderator", value=f"{ctx.author} ({ctx.author.id})", inline=False
    )
    embed.add_field(name="Duration", value=f"{minutes} minutes", inline=False)
    embed.add_field(name="Reason", value=reason, inline=False)
    await post_modlog(ctx.guild, embed)


@bot.hybrid_command(name="untimeout", description="Remove a member's timeout")
@app_commands.default_permissions(moderate_members=True)
@commands.guild_only()
async def untimeout_cmd(ctx: commands.Context, user: discord.Member):
    if not member_has_perms(ctx.author, moderate_members=True):
        return await ctx.send("❌ You need Timeout permission.", ephemeral=True)
    err = mod_block_reason(ctx.author, user, ctx.guild.me)
    if err:
        return await ctx.send(err, ephemeral=True)
    await user.timeout(None)
    await ctx.send(f"🔊 **{user}**'s timeout was removed.")
    embed = discord.Embed(title="Member Timeout Removed", color=discord.Color.green())
    embed.add_field(name="User", value=f"{user} ({user.id})", inline=False)
    embed.add_field(
        name="Moderator", value=f"{ctx.author} ({ctx.author.id})", inline=False
    )
    await post_modlog(ctx.guild, embed)
