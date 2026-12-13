"""The /counting slash group: set_channel, set_saves, set_ruiner_role and
reset. Creates the group and adds it to bot.tree. Depends on state.
"""

from typing import Optional

import discord
from discord import app_commands

from core.bot import bot
from features.counting.state import _counting_fresh_state, _counting_lock, _counting_store


# --------------------------------------------------------------------------- #

counting_group = app_commands.Group(
    name="counting",
    description="Configure the server's counting channel and settings.",
    default_permissions=discord.Permissions(administrator=True),
)
bot.tree.add_command(counting_group)


@counting_group.command(name="set_channel", description="Set the counting channel")
@app_commands.describe(channel="The channel for counting (or leave empty to disable)")
async def counting_set_channel(
    interaction: discord.Interaction, channel: Optional[discord.TextChannel] = None
):
    guild_id = interaction.guild_id
    if not guild_id:
        return
    if channel:
        value: Optional[int] = channel.id
        msg = f"Counting channel set to {channel.mention}."
    else:
        value = None
        msg = "Counting disabled."
    await bot.settings.push_fields(guild_id, {"counting.channel_id": value})
    await interaction.response.send_message(msg, ephemeral=True)


@counting_group.command(
    name="set_saves", description="Set the number of saves members get per day"
)
@app_commands.describe(saves="Number of saves (default is 3)")
async def counting_set_saves(
    interaction: discord.Interaction, saves: app_commands.Range[int, 0, 100]
):
    guild_id = interaction.guild_id
    if not guild_id:
        return
    await bot.settings.push_fields(guild_id, {"counting.default_saves": saves})
    await interaction.response.send_message(
        f"Counting default saves per day set to {saves}.", ephemeral=True
    )


@counting_group.command(
    name="set_ruiner_role", description="Set the streak ruiner role"
)
@app_commands.describe(
    role="The role to give to whoever ruins the streak (or leave empty to disable)"
)
async def counting_set_ruiner_role(
    interaction: discord.Interaction, role: Optional[discord.Role] = None
):
    guild_id = interaction.guild_id
    if not guild_id:
        return
    if role:
        value: Optional[int] = role.id
        msg = f"Streak ruiner role set to {role.mention}."
    else:
        value = None
        msg = "Streak ruiner role disabled."
    await bot.settings.push_fields(guild_id, {"counting.ruiner_role_id": value})
    await interaction.response.send_message(msg, ephemeral=True)


@counting_group.command(
    name="reset", description="Reset the counting streak and current number"
)
async def counting_reset(interaction: discord.Interaction):
    guild_id = interaction.guild_id
    if not guild_id:
        return
    async with _counting_lock(guild_id):
        await _counting_store(guild_id, _counting_fresh_state(guild_id))
    await interaction.response.send_message(
        "The counting streak has been reset to 0.", ephemeral=True
    )
