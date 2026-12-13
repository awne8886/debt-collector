"""/reaction (react to a message by link) and /inrole (list a role's members).
Registers both commands.
"""

from datetime import datetime, timezone
from typing import List

import discord
from discord import app_commands
from discord.ext import commands

from utils.pagination import build_pages, send_pages
from core.permissions import member_has_perms
from core.bot import bot
from core.helpers import extract_message_from_link


@bot.hybrid_command(
    name="reaction",
    description="Make the bot add an emoji reaction to a linked message",
)
@app_commands.default_permissions(manage_messages=True)
@commands.guild_only()
@app_commands.describe(link="Link to the message", emoji="Reaction emoji")
async def reaction_cmd(ctx: commands.Context, link: str, emoji: str):
    if not member_has_perms(ctx.author, manage_messages=True):
        await ctx.send("❌ You need Manage Messages permission.", ephemeral=True)
        return

    msg = await extract_message_from_link(ctx, link)
    if not msg:
        return await ctx.send(
            "❌ Could not find message from the link. Make sure it's in this server.",
            ephemeral=True,
        )

    try:
        await msg.add_reaction(emoji)
        await ctx.send(f"✅ Reacted to the message with {emoji}", ephemeral=True)
    except discord.HTTPException:
        await ctx.send(
            "❌ Failed to add reaction. Ensure it is a valid default emoji or a server emoji I have access to.",
            ephemeral=True,
        )


# --------------------------------------------------------------------------- #
# Role audit
# --------------------------------------------------------------------------- #


@bot.hybrid_command(name="inrole", description="List every member holding a role")
@commands.guild_only()
@app_commands.describe(
    role="The role to audit", show_ids="Include user IDs for exports"
)
async def inrole_cmd(
    ctx: commands.Context,
    role: discord.Role,
    show_ids: bool = False,
) -> None:
    members: List[discord.Member] = sorted(
        role.members, key=lambda m: (m.joined_at or datetime.now(timezone.utc))
    )
    if not members:
        return await ctx.send(
            f"\U0001f4ed Nobody currently has {role.mention}.", ephemeral=True
        )

    if len(members) > 500 and not member_has_perms(ctx.author, manage_roles=True):
        return await ctx.send(
            f"\u274c {role.mention} has **{len(members)}** members - "
            "you need **Manage Roles** to list a role that large.",
            ephemeral=True,
        )

    lines: List[str] = []
    for index, member in enumerate(members, start=1):
        joined: str = (
            f"<t:{int(member.joined_at.timestamp())}:R>"
            if member.joined_at
            else "unknown"
        )
        identifier: str = f" - `{member.id}`" if show_ids else ""
        lines.append(
            f"**{index}.** {member.mention} - `{member}`{identifier} - joined {joined}"
        )

    pages = build_pages(
        f"{role.name} - {len(members)} member{'s' if len(members) != 1 else ''}",
        lines,
        role.color if role.color.value else discord.Color.blurple(),
        per_page=10,
        footer=f"Role created {role.created_at:%Y-%m-%d} - position {role.position}",
    )
    await send_pages(ctx, pages, ephemeral=True)
