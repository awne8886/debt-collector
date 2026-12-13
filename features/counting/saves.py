"""The "use a save" button shown when a run breaks: CountingSaveButton (a
DynamicItem, registered in DYNAMIC_ITEMS so it survives restarts), its view, the
saved embed and _counting_use_save. Depends on state.
"""

import re
from typing import Any, Dict, Optional

import discord

from core.registry import DYNAMIC_ITEMS
from core.bot import bot
from features.counting.state import (
    COUNTING_SAVE_ID_PREFIX,
    _counting_load,
    _counting_lock,
    _counting_max_saves,
    _counting_saves_used,
    _counting_spend_save,
    _counting_store,
    _counting_today,
)


class CountingSaveButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"counting:save:(?P<guild_id>[0-9]{1,20})",
):
    """The "Save Streak" button. Persistent: it works after a restart because the
    guild is in its custom_id and the state is read from the database on click."""

    def __init__(self, guild_id: int) -> None:
        super().__init__(
            discord.ui.Button(
                label="Save Streak (-1 Save)",
                style=discord.ButtonStyle.success,
                emoji="\U0001f691",
                custom_id=f"{COUNTING_SAVE_ID_PREFIX}{guild_id}",
            )
        )
        self.guild_id: int = guild_id

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: "re.Match[str]",
    ) -> "CountingSaveButton":
        return cls(int(match["guild_id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await _counting_use_save(interaction, self.guild_id)


class CountingSaveView(discord.ui.View):
    def __init__(self, guild_id: int) -> None:
        super().__init__(timeout=None)
        self.add_item(CountingSaveButton(guild_id))


def _counting_saved_embed(
    original: Optional[discord.Embed], user: discord.abc.User, state: Dict[str, Any]
) -> discord.Embed:
    embed = original.copy() if original is not None else discord.Embed()
    embed.color = discord.Color.green()
    embed.title = "Streak Saved!"
    embed.description = (
        f"{user.mention} used a save! The streak continues at "
        f"**{state['streak']}**. Next number is **{state['current'] + 1}**."
    )
    return embed


async def _counting_use_save(interaction: discord.Interaction, guild_id: int) -> None:
    if interaction.guild_id != guild_id:
        await interaction.response.send_message(
            "This button belongs to another server.", ephemeral=True
        )
        return
    user_id: int = interaction.user.id
    today: str = _counting_today()
    async with _counting_lock(guild_id):
        settings = await bot.settings.fetch_settings(guild_id)
        max_saves: int = _counting_max_saves(settings)
        used_saves: int = await _counting_saves_used(guild_id, user_id, today)
        if used_saves >= max_saves:
            await interaction.response.send_message(
                f"You have already used all {max_saves} of your saves today!",
                ephemeral=True,
            )
            return

        state = await _counting_load(guild_id)
        if not state or not state.get("broken"):
            await interaction.response.send_message(
                "The streak is no longer broken!", ephemeral=True
            )
            return

        await _counting_spend_save(guild_id, user_id, today)
        state["broken"] = False
        state["broken_time"] = None
        await _counting_store(guild_id, state)

    message = interaction.message
    original = message.embeds[0] if message is not None and message.embeds else None
    disabled = CountingSaveView(guild_id)
    for child in disabled.children:
        child.disabled = True
    # Answer the interaction itself (not message.edit + defer), within Discord's 3 s.
    await interaction.response.edit_message(
        embed=_counting_saved_embed(original, interaction.user, state), view=disabled
    )


# Started / added by DebtCollectorBot.setup_hook (see core/registry.py).
DYNAMIC_ITEMS.append(CountingSaveButton)
