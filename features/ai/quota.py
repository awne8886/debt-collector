"""Daily reply quota and per-provider stats (in memory, reset on restart).

Owns _ai_daily_key, _ai_quota_left, _ai_quota_spend and _ai_stat. Kept apart from
providers.py so quota problems point here. Registers nothing. Depends on core.bot.
"""

from datetime import datetime, timezone


from core.bot import bot


def _ai_stat(provider: str, outcome: str, detail: str = "") -> None:
    entry = bot.ai_stats.setdefault(
        provider, {"ok": 0, "fail": 0, "blocked": 0, "last_error": ""}
    )
    entry[outcome] = entry.get(outcome, 0) + 1
    if detail:
        entry["last_error"] = detail[:200]


def _ai_daily_key(guild_id: int) -> str:
    return f"{guild_id}:{datetime.now(timezone.utc).strftime('%Y-%m-%d')}"


def _ai_quota_left(guild_id: int, limit: int) -> int:
    if limit <= 0:
        return 999_999
    return max(0, limit - bot.ai_daily.get(_ai_daily_key(guild_id), 0))


def _ai_quota_spend(guild_id: int) -> None:
    key = _ai_daily_key(guild_id)
    bot.ai_daily[key] = bot.ai_daily.get(key, 0) + 1
    if len(bot.ai_daily) > 500:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        for stale in [k for k in bot.ai_daily if not k.endswith(today)]:
            bot.ai_daily.pop(stale, None)
