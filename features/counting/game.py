"""Playing the game: parsing a number (digits or words), handle_counting and
handle_counting_retraction (called from features.pipeline), breaking a run and
announcing it, milestone reactions. Registers nothing. Depends on state and saves.
"""

import time
from typing import Any, Dict, Optional

import discord
from word2number import w2n

from utils.safe_math import safe_eval_int
from core.bot import bot
from features.counting.state import (
    _counting_fresh_state,
    _counting_load,
    _counting_lock,
    _counting_max_saves,
    _counting_store,
)
from features.counting.saves import CountingSaveView


def _parse_counting_number(text: str):
    """Parse a counting message: a plain number, a restricted calculator expression
    (see utils.safe_math - no eval), or a spelled-out number. Never raises."""
    if not text or len(text) > 100:
        return None
    text = text.lower().strip()
    if text.isdigit():
        return int(text)
    value = safe_eval_int(text)
    if value is not None:
        return value
    try:
        val = w2n.word_to_num(text)
        if isinstance(val, (int, float)) and float(val).is_integer():
            return int(val)
    except Exception:
        pass
    return None


COUNTING_MAX_WORDS = 12


def _extract_and_parse_number(content: str):
    # Only the first few words are tried, longest prefix first, so a long message
    # costs a bounded amount of parsing.
    words = (content or "").split()[:COUNTING_MAX_WORDS]
    for i in range(len(words), 0, -1):
        prefix = " ".join(words[:i]).rstrip(",.!?")
        parsed = _parse_counting_number(prefix)
        if parsed is not None:
            return parsed
    return None


def _counting_mark_broken(state: Dict[str, Any]) -> None:
    state["broken"] = True
    state["broken_time"] = time.time()


def _counting_broken_embed(
    author: discord.abc.User, state: Dict[str, Any], reason: str, saves: int
) -> discord.Embed:
    per_day: str = f"{saves} save{'s' if saves != 1 else ''} per day"
    return discord.Embed(
        title="Streak Broken!",
        description=(
            f"{author.mention} ruined the streak at **{state['streak']}**.\n\n"
            f"{reason}\n\n"
            f"You have {per_day} to restore the streak. Click below to use one!"
        ),
        color=discord.Color.red(),
    )


async def _announce_counting_break(
    message: discord.Message, state: Dict[str, Any], reason: str
) -> None:
    """Ruiner role, reaction and the "Streak Broken" message. Runs outside the lock."""
    settings = await bot.settings.fetch_settings(message.guild.id)
    counting_settings = settings.get("counting") or {}
    ruiner_role_id = counting_settings.get("ruiner_role_id")
    if ruiner_role_id:
        role = message.guild.get_role(int(ruiner_role_id))
        if role:
            # Remove role from anyone who currently has it
            for member in role.members:
                try:
                    if member.id != message.author.id:
                        await member.remove_roles(
                            role, reason="Someone else ruined the counting streak"
                        )
                except discord.HTTPException:
                    pass
            # Add role to the new ruiner
            try:
                if isinstance(message.author, discord.Member):
                    await message.author.add_roles(
                        role, reason="Ruined the counting streak"
                    )
            except discord.HTTPException:
                pass

    embed = _counting_broken_embed(
        message.author, state, reason, _counting_max_saves(settings)
    )
    try:
        await message.add_reaction("\u274c")
    except discord.HTTPException:
        pass
    await message.channel.send(embed=embed, view=CountingSaveView(message.guild.id))


def _is_counting_channel(guild_id: int, channel_id: int) -> bool:
    counting_settings = bot.settings.peek_settings(guild_id).get("counting") or {}
    configured = counting_settings.get("channel_id")
    try:
        return bool(configured) and int(configured) == channel_id
    except (TypeError, ValueError):
        return False


COUNTING_MILESTONES: Dict[int, str] = {
    69: "\U0001f60f",
    77: "\U0001f3b0",
    100: "\U0001f4af",
    420: "\U0001f33f",
    666: "\U0001f608",
}


def _counting_reaction(number: int) -> str:
    if number in COUNTING_MILESTONES:
        return COUNTING_MILESTONES[number]
    if number % 1000 == 0:
        return "\U0001f389"
    if number % 100 == 0:
        return "\U0001f31f"
    return "\u2705"


async def handle_counting(message: discord.Message) -> None:
    if message.author.bot or not message.guild:
        return
    if not _is_counting_channel(message.guild.id, message.channel.id):
        return

    parsed = _extract_and_parse_number(message.content)
    if parsed is None:
        return

    guild_id: int = message.guild.id
    broke_reason: Optional[str] = None
    async with _counting_lock(guild_id):
        state = await _counting_load(guild_id) or _counting_fresh_state(guild_id)

        if state.get("broken"):
            if state.get("broken_time") and time.time() - state["broken_time"] > 86400:
                state.update(_counting_fresh_state(guild_id))
                await _counting_store(guild_id, state)
            else:
                return

        expected = state["current"] + 1
        if parsed != expected:
            broke_reason = f"Expected {expected}, but got {parsed}."
        elif state["last_user"] == message.author.id:
            broke_reason = f"{message.author.mention} tried to count twice in a row!"

        if broke_reason is not None:
            _counting_mark_broken(state)
        else:
            state["current"] = expected
            state["last_user"] = message.author.id
            state["streak"] += 1
        await _counting_store(guild_id, state)

    if broke_reason is not None:
        await _announce_counting_break(message, state, broke_reason)
        return
    try:
        await message.add_reaction(_counting_reaction(expected))
    except discord.HTTPException:
        pass


async def handle_counting_retraction(
    message: discord.Message, announce_on: discord.Message, verb: str
) -> bool:
    """A valid count was edited or deleted: break the streak. Returns True if it did."""
    if message.guild is None or message.author.bot:
        return False
    if not _is_counting_channel(message.guild.id, message.channel.id):
        return False
    parsed = _extract_and_parse_number(message.content)
    if parsed is None:
        return False
    guild_id: int = message.guild.id
    async with _counting_lock(guild_id):
        state = await _counting_load(guild_id)
        if not state or state.get("broken") or parsed != state.get("current"):
            return False
        _counting_mark_broken(state)
        await _counting_store(guild_id, state)
    await _announce_counting_break(
        announce_on, state, f"{message.author.mention} {verb} their valid count!"
    )
    return True
