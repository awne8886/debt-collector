"""Counting state and daily saves, stored in the `counting` and
`counting_saves` collections (always through asyncio.to_thread).

Owns the per-guild asyncio locks (_COUNTING_LOCKS), load/store of a guild's count,
and save bookkeeping. Registers nothing. Depends on core.
"""

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, Optional


from core.bot import bot


# --------------------------------------------------------------------------- #
# Counting System
# --------------------------------------------------------------------------- #


COUNTING_SAVE_ID_PREFIX: str = "counting:save:"

_COUNTING_LOCKS: Dict[int, asyncio.Lock] = {}


def _counting_lock(guild_id: int) -> asyncio.Lock:
    """One lock per guild around every counting read-modify-write."""
    lock = _COUNTING_LOCKS.get(guild_id)
    if lock is None:
        lock = _COUNTING_LOCKS[guild_id] = asyncio.Lock()
    return lock


def _counting_today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _counting_fresh_state(guild_id: int) -> Dict[str, Any]:
    return {
        "guild_id": guild_id,
        "current": 0,
        "last_user": None,
        "streak": 0,
        "broken": False,
        "broken_time": None,
    }


async def _counting_load(guild_id: int) -> Optional[Dict[str, Any]]:
    state = await asyncio.to_thread(
        bot.settings.counting.find_one, {"guild_id": guild_id}
    )
    if state is not None:
        state.pop("_id", None)
    return state


async def _counting_store(guild_id: int, state: Dict[str, Any]) -> None:
    fields = {k: v for k, v in state.items() if k != "_id"}
    await asyncio.to_thread(
        bot.settings.counting.update_one,
        {"guild_id": guild_id},
        {"$set": fields},
        upsert=True,
    )


def _counting_save_key(guild_id: int, user_id: int, day: str) -> Dict[str, Any]:
    # guild_id is part of the key: a save used in one server is not used up in others.
    return {"guild_id": guild_id, "user_id": user_id, "date": day}


async def _counting_saves_used(guild_id: int, user_id: int, day: str) -> int:
    record = await asyncio.to_thread(
        bot.settings.counting_saves.find_one,
        _counting_save_key(guild_id, user_id, day),
    )
    return int((record or {}).get("used", 0))


async def _counting_spend_save(guild_id: int, user_id: int, day: str) -> None:
    await asyncio.to_thread(
        bot.settings.counting_saves.update_one,
        _counting_save_key(guild_id, user_id, day),
        {
            "$inc": {"used": 1},
            "$setOnInsert": {"created_at": datetime.now(timezone.utc)},
        },
        upsert=True,
    )


def _counting_max_saves(settings: Dict[str, Any]) -> int:
    try:
        return int((settings.get("counting") or {}).get("default_saves", 3))
    except (TypeError, ValueError):
        return 3
