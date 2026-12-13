"""/rollback_clone: restore this server from its latest backup. Registers
the command. Depends on core.bot.
"""

import asyncio

import discord
from discord.ext import commands

from core.permissions import is_guild_owner
from core.bot import bot


@bot.hybrid_command(
    name="rollback_clone",
    description="Rollback the server to the last backup. Owner only.",
)
@is_guild_owner()
async def rollback_clone(ctx: commands.Context):
    await ctx.defer()

    if not ctx.guild.me.guild_permissions.administrator:
        return await ctx.send(
            "I need Administrator permissions to rollback the server."
        )

    try:
        # Find the latest backup for this guild
        backup = await asyncio.to_thread(
            bot.settings.backups.find_one,
            {"guild_id": ctx.guild.id},
            sort=[("createdAt", -1)],
        )
    except Exception as e:
        bot.log_error(
            "rollback_clone:fetch_backup",
            e,
            guild=ctx.guild,
            channel=ctx.channel,
            user=ctx.author,
        )
        return await ctx.send("Failed to query backups.")

    if not backup:
        return await ctx.send("No recent backup found for this server.")

    await ctx.send("Starting the rollback process... this may take up to 10 minutes.")

    # Deletion Process (Delete current state)
    for channel in ctx.guild.channels:
        try:
            await channel.delete()
            await asyncio.sleep(0.5)
        except Exception as e:
            bot.log_error(
                "rollback_clone:delete_channel",
                e,
                guild=ctx.guild,
                channel=ctx.channel,
                user=ctx.author,
            )

    for category in ctx.guild.categories:
        try:
            await category.delete()
            await asyncio.sleep(0.5)
        except Exception as e:
            bot.log_error(
                "rollback_clone:delete_category",
                e,
                guild=ctx.guild,
                channel=ctx.channel,
                user=ctx.author,
            )

    for role in ctx.guild.roles:
        if (
            role.is_default()
            or role.is_bot_managed()
            or role.is_premium_subscriber()
            or role.is_integration()
        ):
            continue
        try:
            await role.delete()
            await asyncio.sleep(0.5)
        except Exception as e:
            bot.log_error(
                "rollback_clone:delete_role",
                e,
                guild=ctx.guild,
                channel=ctx.channel,
                user=ctx.author,
            )

    for emoji in ctx.guild.emojis:
        try:
            await emoji.delete()
            await asyncio.sleep(0.5)
        except Exception as e:
            bot.log_error(
                "rollback_clone:delete_emoji",
                e,
                guild=ctx.guild,
                channel=ctx.channel,
                user=ctx.author,
            )

    id_map = {}

    # Creation Process (Restore from backup)
    try:
        await ctx.guild.edit(
            name=backup.get("name", ctx.guild.name),
            icon=backup.get("icon"),
            banner=backup.get("banner"),
        )
    except Exception as e:
        bot.log_error(
            "rollback_clone:edit_guild",
            e,
            guild=ctx.guild,
            channel=ctx.channel,
            user=ctx.author,
        )

    bot_highest_role = ctx.guild.me.top_role

    roles_data = backup.get("roles", [])
    roles_data.sort(key=lambda r: r.get("position", 0))
    for r_data in roles_data:
        try:
            new_role = await ctx.guild.create_role(
                name=r_data["name"],
                permissions=discord.Permissions(r_data["permissions"]),
                color=discord.Color(r_data["color"]),
                hoist=r_data["hoist"],
                mentionable=r_data["mentionable"],
            )
            id_map[str(r_data["id"])] = str(new_role.id)
            if new_role.position >= bot_highest_role.position:
                await new_role.edit(position=bot_highest_role.position - 1)
            await asyncio.sleep(0.5)
        except Exception as e:
            bot.log_error(
                "rollback_clone:create_role",
                e,
                guild=ctx.guild,
                channel=ctx.channel,
                user=ctx.author,
            )

    def restore_overwrites(overwrites_data, id_map, guild):
        import discord

        new_overwrites = {}
        for ow_data in overwrites_data:
            target = None
            if ow_data.get("is_default"):
                target = guild.default_role
            else:
                new_id_str = id_map.get(str(ow_data["target_id"]))
                if not new_id_str:
                    continue

                new_id = int(new_id_str)
                if ow_data["target_type"] == "role":
                    target = guild.get_role(new_id)
                elif ow_data["target_type"] == "member":
                    target = guild.get_member(new_id)

            if target:
                allow = discord.Permissions(ow_data["allow"])
                deny = discord.Permissions(ow_data["deny"])
                new_overwrites[target] = discord.PermissionOverwrite.from_pair(
                    allow, deny
                )

        return new_overwrites

    categories_data = backup.get("categories", [])
    categories_data.sort(key=lambda c: c.get("position", 0))
    for c_data in categories_data:
        try:
            new_cat = await ctx.guild.create_category(
                name=c_data["name"],
                position=c_data.get("position"),
                overwrites=restore_overwrites(
                    c_data.get("overwrites", []), id_map, ctx.guild
                ),
            )
            try:
                if c_data.get("nsfw", False):
                    await new_cat.edit(nsfw=True)
            except Exception:
                pass
            id_map[str(c_data["id"])] = str(new_cat.id)
            await asyncio.sleep(0.5)
        except Exception as e:
            bot.log_error(
                "rollback_clone:create_category",
                e,
                guild=ctx.guild,
                channel=ctx.channel,
                user=ctx.author,
            )

    channels_data = backup.get("channels", [])
    channels_data.sort(key=lambda c: c.get("position", 0))
    for ch_data in channels_data:
        try:
            category = None
            if ch_data.get("category_id"):
                new_cat_id = id_map.get(str(ch_data["category_id"]))
                if new_cat_id:
                    category = ctx.guild.get_channel(int(new_cat_id))

            ch_type = ch_data.get("type", "text")

            chan_overwrites = restore_overwrites(
                ch_data.get("overwrites", []), id_map, ctx.guild
            )

            if "text" in ch_type:
                new_chan = await ctx.guild.create_text_channel(
                    name=ch_data["name"],
                    category=category,
                    position=ch_data.get("position"),
                    topic=ch_data.get("topic"),
                    nsfw=ch_data.get("nsfw", False),
                    slowmode_delay=ch_data.get("slowmode_delay", 0),
                    overwrites=chan_overwrites,
                )
            elif "voice" in ch_type:
                new_chan = await ctx.guild.create_voice_channel(
                    name=ch_data["name"],
                    category=category,
                    position=ch_data.get("position"),
                    bitrate=ch_data.get("bitrate", 64000),
                    user_limit=ch_data.get("user_limit", 0),
                    overwrites=chan_overwrites,
                )
            elif "stage" in ch_type:
                new_chan = await ctx.guild.create_stage_channel(
                    name=ch_data["name"],
                    category=category,
                    position=ch_data.get("position"),
                    topic=ch_data.get("topic"),
                    overwrites=chan_overwrites,
                )
            elif "forum" in ch_type:
                new_chan = await ctx.guild.create_forum(
                    name=ch_data["name"],
                    category=category,
                    position=ch_data.get("position"),
                    topic=ch_data.get("topic"),
                    nsfw=ch_data.get("nsfw", False),
                    overwrites=chan_overwrites,
                )
            else:
                continue

            id_map[str(ch_data["id"])] = str(new_chan.id)
            await asyncio.sleep(0.5)
        except Exception as e:
            bot.log_error(
                "rollback_clone:create_channel",
                e,
                guild=ctx.guild,
                channel=ctx.channel,
                user=ctx.author,
            )

    for emoji_data in backup.get("emojis", []):
        try:
            if emoji_data.get("bytes"):
                await ctx.guild.create_custom_emoji(
                    name=emoji_data["name"], image=emoji_data["bytes"]
                )
                await asyncio.sleep(1)
        except Exception as e:
            bot.log_error(
                "rollback_clone:create_emoji",
                e,
                guild=ctx.guild,
                channel=ctx.channel,
                user=ctx.author,
            )

    try:
        old_settings = backup.get("bot_settings")
        if old_settings:

            def replace_ids(obj):
                if isinstance(obj, dict):
                    new_obj = {}
                    for k, v in obj.items():
                        new_k = id_map.get(str(k), k)
                        new_obj[new_k] = replace_ids(v)
                    return new_obj
                elif isinstance(obj, list):
                    return [replace_ids(i) for i in obj]
                elif isinstance(obj, str):
                    return id_map.get(obj, obj)
                elif isinstance(obj, int):
                    mapped = id_map.get(str(obj))
                    return int(mapped) if mapped else obj
                return obj

            new_settings = replace_ids(old_settings)
            new_settings.pop("guildid", None)
            new_settings.pop("_id", None)
            await bot.settings.push_settings(ctx.guild.id, new_settings)
    except Exception as e:
        bot.log_error(
            "rollback_clone:migrate_settings",
            e,
            guild=ctx.guild,
            channel=ctx.channel,
            user=ctx.author,
        )

    completion_channel = next(
        (
            c
            for c in ctx.guild.text_channels
            if c.permissions_for(ctx.guild.me).send_messages
        ),
        None,
    )
    if completion_channel:
        await completion_channel.send(
            f"{ctx.author.mention}, the rollback is complete!"
        )
