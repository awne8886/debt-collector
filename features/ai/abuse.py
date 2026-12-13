"""Spam and abuse filtering for messages the AI might read or answer.

Owns _ai_normalize, _ai_meaningful_text, _ai_content_key and _ai_abuse_reason (burst,
repeat, sticker-only and empty-text checks). Registers nothing. Depends on config.
"""

import re
import time
from typing import Any, Dict, List, Optional, Tuple

import discord

from core.bot import bot
from features.ai.config import (
    AI_MIN_MEANINGFUL_CHARS,
    AI_SPAM_REPEAT_LIMIT,
    AI_SPAM_WINDOW,
    AI_USER_BURST_LIMIT,
    AI_USER_BURST_WINDOW,
)


_CUSTOM_EMOJI_RE: re.Pattern = re.compile(r"<a?:\w+:\d+>")
_EMOJI_RANGE_RE: re.Pattern = re.compile(
    "[\U0001f000-\U0001faff\u2600-\u27bf\U0001f1e6-\U0001f1ff"
    "\u2b00-\u2bff\ufe0f\u200d\u2190-\u21ff\u2300-\u23ff]"
)
_REPEAT_RUN_RE: re.Pattern = re.compile(r"(.)\1{2,}")


def _ai_normalize(text: str) -> str:
    """Collapse whitespace, case and character runs so 'aaaa!!!' == 'aa!'."""
    collapsed: str = re.sub(r"\s+", " ", text or "").strip().casefold()
    return _REPEAT_RUN_RE.sub(r"\1\1", collapsed)


def _ai_meaningful_text(text: str) -> str:
    """Word characters left once emoji and punctuation are removed."""
    stripped: str = _CUSTOM_EMOJI_RE.sub("", text or "")
    stripped = _EMOJI_RANGE_RE.sub("", stripped)
    return re.sub(r"[^\w]", "", stripped, flags=re.UNICODE)


def _ai_content_key(message: discord.Message) -> str:
    """Normalized identity of a message, covering sticker-only posts."""
    key: str = _ai_normalize(message.content or "")
    if not key and message.stickers:
        key = (
            "sticker:"
            + ",".join(sticker.name for sticker in message.stickers).casefold()
        )
    if not key and message.attachments:
        key = "attachment:" + str(len(message.attachments))
    return key


def _ai_abuse_reason(message: discord.Message, *, addressed: bool) -> Optional[str]:
    """Why the AI should ignore this message, or None when it is legitimate.

    Flagged messages are neither answered nor written to history, so a spam run
    cannot poison the context window the model reasons over.
    """
    now: float = time.time()
    channel_id: int = message.channel.id
    burst_key: Tuple[int, int] = (channel_id, message.author.id)

    hits: List[float] = [
        stamp
        for stamp in bot.ai_user_recent.get(burst_key, [])
        if now - stamp < AI_USER_BURST_WINDOW
    ]
    hits.append(now)
    bot.ai_user_recent[burst_key] = hits[-20:]
    if len(bot.ai_user_recent) > 5000:
        for stale in [
            key
            for key, stamps in bot.ai_user_recent.items()
            if not stamps or now - stamps[-1] > 300
        ]:
            bot.ai_user_recent.pop(stale, None)
    if len(hits) > AI_USER_BURST_LIMIT:
        return "user burst"

    key: str = _ai_content_key(message)
    state: Optional[Dict[str, Any]] = bot.ai_repeat.get(channel_id)
    if (
        state is not None
        and state.get("key") == key
        and now - float(state["at"]) < AI_SPAM_WINDOW
    ):
        state["count"] = int(state["count"]) + 1
        state["at"] = now
    else:
        state = {"key": key, "count": 1, "at": now}
        bot.ai_repeat[channel_id] = state
    if key and int(state["count"]) >= AI_SPAM_REPEAT_LIMIT:
        return "repeated content"

    if not addressed:
        if message.stickers and not (message.content or "").strip():
            return "sticker only"
        if len(_ai_meaningful_text(message.content or "")) < AI_MIN_MEANINGFUL_CHARS:
            return "no meaningful text"
    return None
