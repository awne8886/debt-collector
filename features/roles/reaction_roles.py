"""The /reactionrole group: add a reaction role, list them and remove one.
Registers the group. The listeners that apply them are in listeners.py.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

import discord
from discord import app_commands
from discord.ext import commands

from utils.pagination import build_pages, send_pages
from core.permissions import member_has_perms
from core.bot import bot
from core.helpers import extract_message_from_link


@bot.hybrid_group(
    name="reactionrole",
    description="Manage reaction roles",
    fallback="set",
    invoke_without_command=True,
)
@app_commands.default_permissions(manage_roles=True)
@commands.guild_only()
@app_commands.describe(
    link="Link to the message", emoji="Reaction emoji", role="Role to assign"
)
async def reactionrole_group(
    ctx: commands.Context, link: str, emoji: str, *, role: discord.Role
):
    if not member_has_perms(ctx.author, manage_roles=True, administrator=True):
        await ctx.send("❌ You need Administrator permission.", ephemeral=True)
        return

    resolved = role

    msg = await extract_message_from_link(ctx, link)
    if not msg:
        return await ctx.send(
            "❌ Could not find message from the link. Make sure it's in this server.",
            ephemeral=True,
        )

    try:
        await msg.add_reaction(emoji)
    except discord.HTTPException:
        return await ctx.send(
            "❌ Failed to add reaction. Ensure it is a valid default emoji or a server emoji I have access to.",
            ephemeral=True,
        )

    settings = await bot.settings.fetch_settings(ctx.guild.id)
    reactionroles = settings.get("reactionroles", {})
    key = f"{msg.id}_{emoji}"

    if key in reactionroles and reactionroles[key] == str(resolved.id):
        del reactionroles[key]
        await bot.settings.push_settings(ctx.guild.id, {"reactionroles": reactionroles})
        await ctx.send(
            f"✅ Removed reaction role **{resolved.name}** from that message."
        )
    else:
        reactionroles[key] = str(resolved.id)
        await bot.settings.push_settings(ctx.guild.id, {"reactionroles": reactionroles})
        await ctx.send(
            f"✅ Added reaction role **{resolved.name}** to that message. Users who react with {emoji} will receive the role."
        )


def _split_rr_key(key: str) -> Tuple[str, str]:
    """Reaction-role keys are stored as "<message_id>_<emoji>"."""
    message_id, _, emoji = key.partition("_")
    return message_id, emoji


@reactionrole_group.command(
    name="list", description="List every reaction role in this server"
)
async def reactionrole_list(ctx: commands.Context):
    if not member_has_perms(ctx.author, manage_roles=True):
        return await ctx.send("❌ You need Manage Roles permission.", ephemeral=True)

    settings = await bot.settings.fetch_settings(ctx.guild.id)
    reactionroles: Dict[str, Any] = settings.get("reactionroles", {}) or {}
    if not reactionroles:
        return await ctx.send(
            "No reaction roles are set up yet — add one with `/reactionrole set`.",
            ephemeral=True,
        )

    lines: List[str] = []
    stale: int = 0
    for key, role_id in reactionroles.items():
        message_id, emoji = _split_rr_key(key)
        role: Optional[discord.Role] = (
            ctx.guild.get_role(int(role_id)) if str(role_id).isdigit() else None
        )
        if role is None:
            stale += 1
            role_text: str = f"*deleted role* (`{role_id}`)"
        else:
            role_text = role.mention
        lines.append(f"{emoji} → {role_text}\n└ message `{message_id}`")

    footer: str = f"{len(reactionroles)} pairing(s)"
    if stale:
        footer += f" · {stale} point at deleted roles"
    pages = build_pages(
        "Reaction roles", lines, discord.Color.blurple(), per_page=8, footer=footer
    )
    await send_pages(ctx, pages, ephemeral=True)


@reactionrole_group.command(
    name="remove", description="Remove reaction role(s) from a message"
)
@app_commands.describe(
    message="Message ID or message link",
    emoji="Specific emoji (leave empty to remove every pairing on that message)",
)
async def reactionrole_remove(
    ctx: commands.Context, message: str, emoji: Optional[str] = None
):
    if not member_has_perms(ctx.author, manage_roles=True):
        return await ctx.send("❌ You need Manage Roles permission.", ephemeral=True)

    link_match = re.search(r"channels/\d+/\d+/(\d+)", message)
    message_id: str = link_match.group(1) if link_match else message.strip()
    if not message_id.isdigit():
        return await ctx.send(
            "❌ Give me a message ID or a message link.", ephemeral=True
        )

    settings = await bot.settings.fetch_settings(ctx.guild.id)
    reactionroles: Dict[str, Any] = dict(settings.get("reactionroles", {}) or {})
    targets: List[str] = [
        key
        for key in reactionroles
        if _split_rr_key(key)[0] == message_id
        and (emoji is None or _split_rr_key(key)[1] == emoji.strip())
    ]
    if not targets:
        return await ctx.send(
            "❌ No matching reaction role found — check `/reactionrole list`.",
            ephemeral=True,
        )

    for key in targets:
        reactionroles.pop(key, None)
    saved: bool = await bot.settings.push_settings(
        ctx.guild.id, {"reactionroles": reactionroles}
    )

    await ctx.send(
        f"{'✅' if saved else '⚠️'} Removed **{len(targets)}** pairing(s) from message "
        f"`{message_id}`."
        + ("" if saved else " (database write failed)")
        + " The emoji stays on the message — clear the reaction manually if you want it gone.",
        ephemeral=True,
    )
