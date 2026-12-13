"""/clone_server: copy another server's roles, channels and permissions into
this one, after a backup. Registers the command. Depends on backup.
"""

import asyncio

import discord
from discord.ext import commands

from core.permissions import is_guild_owner
from core.bot import bot
from features.server_clone.backup import backup_guild


@bot.hybrid_command(
    name="clone_server",
    description="Clone a server's roles, channels, and settings. Owner only.",
)
@is_guild_owner()
async def clone_server(ctx: commands.Context, reference_guild_id: str):
    await ctx.defer()

    try:
        ref_guild_id = int(reference_guild_id)
    except ValueError:
        return await ctx.send("Invalid server ID provided.")

    reference_guild = bot.get_guild(ref_guild_id)
    if not reference_guild:
        return await ctx.send("I cannot find that server, or I am not a member of it.")

    if not ctx.guild.me.guild_permissions.administrator:
        return await ctx.send("I need Administrator permissions to clone the server.")

    await ctx.send(
        "Starting the cloning process... this may take up to 10 minutes. I will ping you when it's complete."
    )

    # 1. Backup the current server
    await backup_guild(ctx.guild, bot)

    # 2. Deletion Process
    # Channels
    for channel in ctx.guild.channels:
        try:
            await channel.delete()
            await asyncio.sleep(0.5)
        except Exception as e:
            bot.log_error(
                "clone_server:delete_channel",
                e,
                guild=ctx.guild,
                channel=ctx.channel,
                user=ctx.author,
            )

    # Categories
    for category in ctx.guild.categories:
        try:
            await category.delete()
            await asyncio.sleep(0.5)
        except Exception as e:
            bot.log_error(
                "clone_server:delete_category",
                e,
                guild=ctx.guild,
                channel=ctx.channel,
                user=ctx.author,
            )

    # Roles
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
                "clone_server:delete_role",
                e,
                guild=ctx.guild,
                channel=ctx.channel,
                user=ctx.author,
            )

    # Emojis
    for emoji in ctx.guild.emojis:
        try:
            await emoji.delete()
            await asyncio.sleep(0.5)
        except Exception as e:
            bot.log_error(
                "clone_server:delete_emoji",
                e,
                guild=ctx.guild,
                channel=ctx.channel,
                user=ctx.author,
            )

    # Dictionary to map old IDs to new IDs
    id_map = {}

    def map_overwrites(old_overwrites, id_map, guild):
        import discord

        new_overwrites = {}
        for target, overwrite in old_overwrites.items():
            if isinstance(target, discord.Role):
                if target.is_default():
                    new_overwrites[guild.default_role] = overwrite
                else:
                    new_id = id_map.get(str(target.id))
                    if new_id:
                        new_role = guild.get_role(int(new_id))
                        if new_role:
                            new_overwrites[new_role] = overwrite
            elif isinstance(target, discord.Member):
                new_id = id_map.get(str(target.id))
                if new_id:
                    new_member = guild.get_member(int(new_id))
                    if new_member:
                        new_overwrites[new_member] = overwrite
        return new_overwrites

    # 3. Creation Process
    # Guild Info
    try:
        icon_bytes = await reference_guild.icon.read() if reference_guild.icon else None
        banner_bytes = (
            await reference_guild.banner.read() if reference_guild.banner else None
        )

        await ctx.guild.edit(
            name=reference_guild.name, icon=icon_bytes, banner=banner_bytes
        )
    except Exception as e:
        bot.log_error(
            "clone_server:edit_guild",
            e,
            guild=ctx.guild,
            channel=ctx.channel,
            user=ctx.author,
        )

    # Roles
    roles_to_copy = [
        r
        for r in reference_guild.roles
        if not r.is_default()
        and not r.is_bot_managed()
        and not r.is_premium_subscriber()
        and not r.is_integration()
    ]
    roles_to_copy.sort(key=lambda r: r.position)

    bot_highest_role = ctx.guild.me.top_role

    for old_role in roles_to_copy:
        try:
            new_role = await ctx.guild.create_role(
                name=old_role.name,
                permissions=old_role.permissions,
                color=old_role.color,
                hoist=old_role.hoist,
                mentionable=old_role.mentionable,
            )
            id_map[str(old_role.id)] = str(new_role.id)

            # Re-position slightly below the bot's highest role if necessary
            if new_role.position >= bot_highest_role.position:
                await new_role.edit(position=bot_highest_role.position - 1)

            await asyncio.sleep(0.5)
        except Exception as e:
            bot.log_error(
                "clone_server:create_role",
                e,
                guild=ctx.guild,
                channel=ctx.channel,
                user=ctx.author,
            )

    # Categories
    categories_to_copy = sorted(reference_guild.categories, key=lambda c: c.position)
    for old_cat in categories_to_copy:
        try:
            new_cat = await ctx.guild.create_category(
                name=old_cat.name,
                position=old_cat.position,
                overwrites=map_overwrites(old_cat.overwrites, id_map, ctx.guild),
            )
            try:
                if old_cat.nsfw:
                    await new_cat.edit(nsfw=old_cat.nsfw)
            except Exception:
                pass
            id_map[str(old_cat.id)] = str(new_cat.id)
            await asyncio.sleep(0.5)
        except Exception as e:
            bot.log_error(
                "clone_server:create_category",
                e,
                guild=ctx.guild,
                channel=ctx.channel,
                user=ctx.author,
            )

    # Channels
    channels_to_copy = [
        c
        for c in reference_guild.channels
        if not isinstance(c, discord.CategoryChannel)
    ]
    channels_to_copy.sort(key=lambda c: c.position)
    for old_chan in channels_to_copy:
        try:
            category = None
            if old_chan.category_id:
                new_cat_id = id_map.get(str(old_chan.category_id))
                if new_cat_id:
                    category = ctx.guild.get_channel(int(new_cat_id))

            chan_overwrites = map_overwrites(old_chan.overwrites, id_map, ctx.guild)

            if isinstance(old_chan, discord.TextChannel):
                new_chan = await ctx.guild.create_text_channel(
                    name=old_chan.name,
                    category=category,
                    position=old_chan.position,
                    topic=old_chan.topic,
                    nsfw=old_chan.nsfw,
                    slowmode_delay=old_chan.slowmode_delay,
                    overwrites=chan_overwrites,
                )
            elif isinstance(old_chan, discord.VoiceChannel):
                new_chan = await ctx.guild.create_voice_channel(
                    name=old_chan.name,
                    category=category,
                    position=old_chan.position,
                    bitrate=old_chan.bitrate,
                    user_limit=old_chan.user_limit,
                    overwrites=chan_overwrites,
                )
            elif isinstance(old_chan, discord.StageChannel):
                new_chan = await ctx.guild.create_stage_channel(
                    name=old_chan.name,
                    category=category,
                    position=old_chan.position,
                    topic=old_chan.topic,
                    overwrites=chan_overwrites,
                )
            elif isinstance(old_chan, discord.ForumChannel):
                new_chan = await ctx.guild.create_forum(
                    name=old_chan.name,
                    category=category,
                    position=old_chan.position,
                    topic=old_chan.topic,
                    nsfw=old_chan.nsfw,
                    overwrites=chan_overwrites,
                )
            else:
                continue

            id_map[str(old_chan.id)] = str(new_chan.id)
            await asyncio.sleep(0.5)
        except Exception as e:
            bot.log_error(
                "clone_server:create_channel",
                e,
                guild=ctx.guild,
                channel=ctx.channel,
                user=ctx.author,
            )

    # Emojis
    for old_emoji in reference_guild.emojis:
        if old_emoji.managed:
            continue
        try:
            emoji_bytes = await old_emoji.read()
            await ctx.guild.create_custom_emoji(name=old_emoji.name, image=emoji_bytes)
            await asyncio.sleep(1)
        except Exception as e:
            bot.log_error(
                "clone_server:create_emoji",
                e,
                guild=ctx.guild,
                channel=ctx.channel,
                user=ctx.author,
            )

    # Migrate Settings
    try:
        ref_settings = await bot.settings.fetch_settings(reference_guild.id)

        # We recursively replace any string value that appears in id_map
        def replace_ids(obj):
            if isinstance(obj, dict):
                new_obj = {}
                for k, v in obj.items():
                    # Check if the key itself is an ID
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

        new_settings = replace_ids(ref_settings)
        # Drop the guildid so it gets updated properly by update_settings
        new_settings.pop("guildid", None)
        new_settings.pop("_id", None)

        await bot.settings.push_settings(ctx.guild.id, new_settings)

    except Exception as e:
        bot.log_error(
            "clone_server:migrate_settings",
            e,
            guild=ctx.guild,
            channel=ctx.channel,
            user=ctx.author,
        )

    # Find any existing channel to send completion ping, if we deleted all channels there might be none.
    # We should have created new channels. Let's find the first text channel.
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
            f"{ctx.author.mention}, the server clone is complete!"
        )
