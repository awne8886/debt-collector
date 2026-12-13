"""/ping, /uptime, /userinfo, /serverinfo, /avatar, /banner, /roleinfo and
/membercount. Registers these commands. Depends on core.
"""

from datetime import datetime, timezone
from typing import Optional

import discord
from discord.ext import commands

from core.bot import bot
from core.helpers import humanize_seconds


@bot.hybrid_command(
    name="ping", description="Check that the bot is alive and see its latency"
)
async def ping_cmd(ctx: commands.Context):
    await ctx.send(f"🏓 Pong! Latency: {round(bot.latency * 1000)}ms")


@bot.hybrid_command(name="uptime", description="How long the bot has been running")
async def uptime_cmd(ctx: commands.Context):
    s = datetime.now(timezone.utc).timestamp() - bot.start_time
    await ctx.send(f"⏱️ Uptime: {humanize_seconds(s)}")


@bot.hybrid_command(
    name="userinfo",
    description="Account age, join date, roles and key permissions for a member",
)
async def userinfo_cmd(ctx: commands.Context, user: Optional[discord.Member] = None):
    user = user or ctx.author
    embed = discord.Embed(title=str(user), color=user.color)
    embed.set_thumbnail(url=user.display_avatar.url)
    embed.add_field(name="ID", value=user.id, inline=False)
    embed.add_field(name="Created", value=f"<t:{int(user.created_at.timestamp())}:R>")
    embed.add_field(name="Joined", value=f"<t:{int(user.joined_at.timestamp())}:R>")
    await ctx.send(embed=embed)


@bot.hybrid_command(
    name="serverinfo",
    description="Member counts, channels, roles, boosts and creation date",
)
@commands.guild_only()
async def serverinfo_cmd(ctx: commands.Context):
    g = ctx.guild
    embed = discord.Embed(title=g.name, color=discord.Color.blurple())
    if g.icon:
        embed.set_thumbnail(url=g.icon.url)
    embed.add_field(name="ID", value=g.id, inline=False)
    embed.add_field(name="Owner", value=f"<@{g.owner_id}>")
    embed.add_field(name="Members", value=str(g.member_count))
    embed.add_field(name="Created", value=f"<t:{int(g.created_at.timestamp())}:R>")
    await ctx.send(embed=embed)


@bot.hybrid_command(name="avatar", description="Show a user's avatar")
async def avatar_cmd(ctx: commands.Context, user: Optional[discord.User] = None):
    user = user or ctx.author
    embed = discord.Embed(
        title=f"{user.display_name}'s avatar", color=discord.Color.blurple()
    )
    embed.set_image(url=user.display_avatar.url)
    await ctx.send(embed=embed)


@bot.hybrid_command(name="banner", description="Show a user's profile banner")
async def banner_cmd(ctx: commands.Context, user: Optional[discord.User] = None):
    user = user or ctx.author
    fetched = await bot.fetch_user(user.id)
    if not fetched.banner:
        return await ctx.send(f"**{user.display_name}** has no banner.", ephemeral=True)
    embed = discord.Embed(
        title=f"{user.display_name}'s banner", color=discord.Color.blurple()
    )
    embed.set_image(url=fetched.banner.url)
    await ctx.send(embed=embed)


@bot.hybrid_command(
    name="roleinfo",
    description="Colour, position, member count and permissions for a role",
)
@commands.guild_only()
async def roleinfo_cmd(ctx: commands.Context, role: discord.Role):
    embed = discord.Embed(title=f"@{role.name}", color=role.color)
    embed.add_field(name="ID", value=role.id, inline=False)
    embed.add_field(name="Members", value=str(len(role.members)))
    embed.add_field(name="Color", value=str(role.color))
    embed.add_field(name="Created", value=f"<t:{int(role.created_at.timestamp())}:R>")
    await ctx.send(embed=embed)


@bot.hybrid_command(name="membercount", description="How many members this server has")
@commands.guild_only()
async def membercount_cmd(ctx: commands.Context):
    await ctx.send(f"👥 **{ctx.guild.member_count}** members.")
