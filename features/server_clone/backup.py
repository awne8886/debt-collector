"""backup_guild: snapshot a guild's roles, channels and settings into the
server_backups collection (72 h TTL) before a clone overwrites it. Registers
nothing; it uses the bot passed in, not the core.bot singleton.
"""

import asyncio

import discord
from discord.ext import commands


async def backup_guild(guild: discord.Guild, bot: commands.Bot) -> dict:
    from datetime import datetime, timezone

    backup_data = {
        "guild_id": guild.id,
        "name": guild.name,
        "icon": None,
        "banner": None,
        "createdAt": datetime.now(timezone.utc),
        "roles": [],
        "categories": [],
        "channels": [],
        "emojis": [],
        "bot_settings": None,
    }

    if guild.icon:
        try:
            backup_data["icon"] = await guild.icon.read()
        except Exception:
            pass
    if guild.banner:
        try:
            backup_data["banner"] = await guild.banner.read()
        except Exception:
            pass

    for role in guild.roles:
        if (
            role.is_default()
            or role.is_bot_managed()
            or role.is_premium_subscriber()
            or role.is_integration()
        ):
            continue
        backup_data["roles"].append(
            {
                "id": role.id,
                "name": role.name,
                "permissions": role.permissions.value,
                "color": role.color.value,
                "hoist": role.hoist,
                "mentionable": role.mentionable,
                "position": role.position,
            }
        )

    for category in guild.categories:
        overwrites_data = []
        for target, overwrite in category.overwrites.items():
            if isinstance(target, discord.Role):
                target_type = "role"
            elif isinstance(target, discord.Member):
                target_type = "member"
            else:
                continue
            overwrites_data.append(
                {
                    "target_type": target_type,
                    "target_id": target.id,
                    "is_default": getattr(target, "is_default", lambda: False)(),
                    "allow": overwrite.pair()[0].value,
                    "deny": overwrite.pair()[1].value,
                }
            )

        backup_data["categories"].append(
            {
                "id": category.id,
                "name": category.name,
                "position": category.position,
                "nsfw": category.nsfw,
                "overwrites": overwrites_data,
            }
        )

    for channel in guild.channels:
        if isinstance(channel, discord.CategoryChannel):
            continue
        overwrites_data = []
        for target, overwrite in channel.overwrites.items():
            if isinstance(target, discord.Role):
                target_type = "role"
            elif isinstance(target, discord.Member):
                target_type = "member"
            else:
                continue
            overwrites_data.append(
                {
                    "target_type": target_type,
                    "target_id": target.id,
                    "is_default": getattr(target, "is_default", lambda: False)(),
                    "allow": overwrite.pair()[0].value,
                    "deny": overwrite.pair()[1].value,
                }
            )

        chan_data = {
            "id": channel.id,
            "name": channel.name,
            "position": channel.position,
            "type": str(channel.type),
            "category_id": channel.category.id if channel.category else None,
            "overwrites": overwrites_data,
        }
        if isinstance(channel, discord.TextChannel):
            chan_data["topic"] = channel.topic
            chan_data["nsfw"] = channel.nsfw
            chan_data["slowmode_delay"] = channel.slowmode_delay
        elif isinstance(channel, discord.VoiceChannel):
            chan_data["bitrate"] = channel.bitrate
            chan_data["user_limit"] = channel.user_limit
        backup_data["channels"].append(chan_data)

    for emoji in guild.emojis:
        if emoji.managed:
            continue
        try:
            backup_data["emojis"].append(
                {"name": emoji.name, "url": emoji.url, "bytes": await emoji.read()}
            )
        except Exception:
            pass

    if hasattr(bot, "settings"):
        settings = await bot.settings.fetch_settings(guild.id)
        # Deepcopy to avoid reference issues, just in case
        import copy

        backup_data["bot_settings"] = copy.deepcopy(settings)

    try:
        await asyncio.to_thread(bot.settings.backups.insert_one, backup_data)
        return backup_data
    except Exception as e:
        import logging

        logging.getLogger(__name__).error(f"Failed to save backup for {guild.id}: {e}")
        return backup_data
