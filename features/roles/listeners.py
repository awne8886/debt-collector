"""Role events: the join role on on_member_join and reaction roles on raw
reaction add/remove. Sets these bot events. Depends on core.
"""

import logging
from typing import Any, Dict, List, Optional

import discord

from core.bot import bot

log: logging.Logger = logging.getLogger("debt-collector.roles.listeners")


@bot.event
async def on_member_join(member: discord.Member) -> None:
    settings: Dict[str, Any] = bot.settings.peek_settings(member.guild.id)
    join_roles: List[Any] = settings.get("joinroles") or []
    if not join_roles:
        return

    me: Optional[discord.Member] = member.guild.me
    if me is None or not me.guild_permissions.manage_roles:
        return

    roles_to_add: List[discord.Role] = []
    for raw_id in join_roles:
        try:
            role: Optional[discord.Role] = member.guild.get_role(int(raw_id))
        except (TypeError, ValueError):
            continue
        if role is not None and not role.managed and role < me.top_role:
            roles_to_add.append(role)

    if not roles_to_add:
        return

    try:
        await member.add_roles(*roles_to_add, reason="Auto join role")
    except discord.Forbidden:
        log.warning("Join roles blocked by hierarchy in guild %s.", member.guild.id)
    except discord.HTTPException as exc:
        bot.log_error("joinrole", exc, guild=member.guild, user=member)


@bot.event
async def on_raw_reaction_add(payload: discord.RawReactionActionEvent) -> None:
    if payload.user_id == bot.user.id or not payload.guild_id:
        return
    settings = bot.settings.peek_settings(payload.guild_id)
    reactionroles = settings.get("reactionroles", {})

    key = f"{payload.message_id}_{str(payload.emoji)}"
    role_id = reactionroles.get(key)
    if not role_id:
        return

    guild = bot.get_guild(payload.guild_id)
    if not guild:
        return
    member = payload.member or guild.get_member(payload.user_id)
    if not member:
        try:
            member = await guild.fetch_member(payload.user_id)
        except discord.HTTPException:
            return
    role = guild.get_role(int(role_id))
    if role and role < guild.me.top_role:
        try:
            await member.add_roles(role, reason="Reaction role")
        except discord.Forbidden:
            log.warning("Reaction role blocked by hierarchy in guild %s.", guild.id)
        except discord.HTTPException as exc:
            bot.log_error("reactionrole:add", exc, guild=guild, user=member)


@bot.event
async def on_raw_reaction_remove(payload: discord.RawReactionActionEvent) -> None:
    if payload.user_id == bot.user.id or not payload.guild_id:
        return
    settings = bot.settings.peek_settings(payload.guild_id)
    reactionroles = settings.get("reactionroles", {})

    key = f"{payload.message_id}_{str(payload.emoji)}"
    role_id = reactionroles.get(key)
    if not role_id:
        return

    guild = bot.get_guild(payload.guild_id)
    if not guild:
        return
    member = guild.get_member(payload.user_id)
    if not member:
        try:
            member = await guild.fetch_member(payload.user_id)
        except discord.HTTPException:
            return
    role = guild.get_role(int(role_id))
    if role and role < guild.me.top_role:
        try:
            await member.remove_roles(role, reason="Reaction role")
        except discord.Forbidden:
            log.warning(
                "Reaction role removal blocked by hierarchy in guild %s.", guild.id
            )
        except discord.HTTPException as exc:
            bot.log_error("reactionrole:remove", exc, guild=guild, user=member)
