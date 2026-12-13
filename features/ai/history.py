"""Per-channel AI conversation memory and its persistence.

Owns the in-memory buffers' helpers (_ai_touch LRU, _ai_remember, _get_ai_history,
_clear_ai_history) and ai_flush_loop, which it registers in STARTUP_LOOPS. Depends on
config, abuse and core.bot.ai_flush (the actual Mongo write).
"""

import asyncio
import time
from typing import Any, Dict, List

from discord.ext import tasks

from core.registry import STARTUP_LOOPS
from core.bot import ai_flush, bot
from features.ai.config import AI_CHANNEL_LRU, AI_HISTORY_CAP
from features.ai.abuse import _ai_normalize


@tasks.loop(seconds=60.0)
async def ai_flush_loop() -> None:
    await ai_flush()


@ai_flush_loop.before_loop
async def before_ai_flush_loop() -> None:
    await bot.wait_until_ready()


def _ai_touch(channel_id: int) -> None:
    bot.ai_lru[channel_id] = time.time()
    if len(bot.ai_lru) > AI_CHANNEL_LRU:
        oldest = sorted(bot.ai_lru.items(), key=lambda kv: kv[1])[
            : len(bot.ai_lru) - AI_CHANNEL_LRU
        ]
        for channel_id_old, _ in oldest:
            if channel_id_old in bot.ai_pending and bot.ai_pending[channel_id_old]:
                continue  # never evict unflushed work
            bot.ai_lru.pop(channel_id_old, None)
            bot.ai_history_buffer.pop(channel_id_old, None)
            bot.ai_active_conversations.pop(channel_id_old, None)
            bot.ai_next_fire.pop(channel_id_old, None)
            bot.ai_locks.pop(channel_id_old, None)


def _ai_remember(channel_id: int, entry: Dict[str, Any]) -> None:
    history = bot.ai_history_buffer.setdefault(channel_id, [])
    if history:
        last: Dict[str, Any] = history[-1]
        same_role: bool = last.get("role") == entry.get("role")
        # Only the same person repeating themselves is a duplicate. When someone else
        # sends the same text (a combo), it's a new turn from a different speaker, and
        # dropping it would leave the previous person as the last one who spoke.
        same_author: bool = str(last.get("author_id") or "") == str(
            entry.get("author_id") or ""
        )
        same_text: bool = _ai_normalize(
            str(last.get("content") or "")
        ) == _ai_normalize(str(entry.get("content") or ""))
        if same_role and same_author and same_text:
            return  # never stack duplicate turns into the context window
    history.append(entry)
    del history[:-AI_HISTORY_CAP]
    bot.ai_pending.setdefault(channel_id, []).append(entry)
    bot.ai_history_dirty.add(channel_id)
    _ai_touch(channel_id)


async def _get_ai_history(channel_id: int) -> List[Dict[str, Any]]:
    if channel_id in bot.ai_history_buffer:
        _ai_touch(channel_id)
        return bot.ai_history_buffer[channel_id]

    try:
        doc = await asyncio.to_thread(
            bot.settings.ai_history.find_one, {"channel_id": str(channel_id)}
        )
        history = doc.get("history", []) if doc else []
    except Exception as exc:
        bot.log_error("ai:history_fetch", exc)
        history = []

    bot.ai_history_buffer[channel_id] = history[-AI_HISTORY_CAP:]
    _ai_touch(channel_id)
    return bot.ai_history_buffer[channel_id]


async def _clear_ai_history(channel_id: int) -> None:
    bot.ai_history_buffer.pop(channel_id, None)
    bot.ai_pending.pop(channel_id, None)
    bot.ai_history_dirty.discard(channel_id)
    bot.ai_active_conversations.pop(channel_id, None)
    try:
        await asyncio.to_thread(
            bot.settings.ai_history.delete_one, {"channel_id": str(channel_id)}
        )
    except Exception as exc:
        bot.log_error("ai:history_clear", exc)


# Started / added by DebtCollectorBot.setup_hook (see core/registry.py).
STARTUP_LOOPS.append(ai_flush_loop)
