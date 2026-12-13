"""Per-guild AI configuration and the model/provider tables.

Owns the AI tunables, PROVIDER_KEYS / DEFAULT_MODELS / MODEL_CATALOG, the persona
presets, ai_config() (strict: raises PyMongoError if the guild can't be loaded) and
the dotted-path writers _ai_save / _ai_unset. Registers nothing. Depends on core.
"""

import copy
import os
from typing import Any, Dict, List, Optional


from core.config import DEFAULT_SETTINGS
from core.bot import bot


AI_HISTORY_CAP: int = 50
AI_CONTEXT_TURNS: int = 15
AI_CONVO_WINDOW: float = 600.0
AI_ACTIVE_START_CHANCE: float = 80.0
AI_CHANNEL_LRU: int = 200
AI_HISTORY_TTL_DAYS: int = 30
AI_SPAM_REPEAT_LIMIT: int = 3
AI_SPAM_WINDOW: float = 60.0
AI_USER_BURST_LIMIT: int = 5
AI_USER_BURST_WINDOW: float = 30.0
AI_MIN_MEANINGFUL_CHARS: int = 2


AI_REPLY_HARD_LIMIT: int = 1900
AI_REPLY_WORD_LIMIT: int = 120
AI_WORD_LIMIT_MAX: int = 400
AI_LEAK_SHINGLE: int = 6
AI_LEAK_OVERLAP_RATIO: float = 0.18
AI_LEAK_LONGEST_RUN: int = 12

PROVIDER_KEYS: Dict[str, str] = {
    "openrouter": "OPENROUTER_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
}

DEFAULT_PROVIDER_ORDER: List[str] = ["openrouter", "gemini", "groq"]

DEFAULT_MODELS: Dict[str, str] = {
    "openrouter": os.getenv("OPENROUTER_MODEL", "google/gemini-2.5-flash"),
    "gemini": os.getenv("GEMINI_MODEL", "gemini-3.6-flash"),
    "groq": os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
}

# Curated, listable options. A guild may still set any model string manually.
MODEL_CATALOG: Dict[str, List[str]] = {
    "openrouter": [
        "google/gemini-2.5-flash",
        "google/gemini-2.5-flash-lite",
        "openai/gpt-oss-120b",
        "openai/gpt-4o-mini",
        "anthropic/claude-3.5-haiku",
        "meta-llama/llama-3.3-70b-instruct",
        "deepseek/deepseek-chat",
        "mistralai/mistral-small-3.2-24b-instruct",
    ],
    "gemini": [
        "gemini-3.7-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash",
        "gemini-3.5-flash-lite",
        "gemini-flash-latest",
    ],
    "groq": [
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
        "groq/compound-mini",
    ],
}

# Identifiers the providers have retired. A guild that saved one of these before
# the shutdown keeps sending it and gets a hard 404 on every reply, so stored
# names are rewritten to their live successor whenever the config is read.
RETIRED_MODELS: Dict[str, Dict[str, str]] = {
    "gemini": {
        "gemini-2.5-flash": "gemini-3.6-flash",
        "gemini-2.5-flash-lite": "gemini-3.5-flash-lite",
        "gemini-2.5-pro": "gemini-3.7-flash",
        "gemini-2.0-flash": "gemini-3.5-flash",
        "gemini-2.0-flash-lite": "gemini-3.5-flash-lite",
        "gemini-1.5-flash": "gemini-3.5-flash",
        "gemini-1.5-pro": "gemini-3.7-flash",
    },
    "groq": {
        "llama-3.3-70b-versatile": "openai/gpt-oss-120b",
        "llama-3.1-8b-instant": "openai/gpt-oss-20b",
        "llama3-70b-8192": "openai/gpt-oss-120b",
        "llama3-8b-8192": "openai/gpt-oss-20b",
        "mixtral-8x7b-32768": "openai/gpt-oss-20b",
        "qwen/qwen3-32b": "openai/gpt-oss-20b",
        "meta-llama/llama-4-scout-17b-16e-instruct": "openai/gpt-oss-120b",
    },
}


def resolve_model(provider: str, model: Optional[str]) -> str:
    """Map a stored model identifier onto one the provider still serves."""
    name = str(model or "").strip()
    if not name:
        return DEFAULT_MODELS[provider]
    return RETIRED_MODELS.get(provider, {}).get(name, name)


AI_PRESETS: Dict[str, str] = {
    "debt_collector": (
        "You are a deadpan debt collector who never actually collects anything. "
        "You speak in short, clipped, bureaucratic sentences, refer to favours as "
        "'outstanding balances', and threaten wildly disproportionate consequences "
        "for trivial things. You are never actually mean to anyone."
    ),
    "friendly": (
        "You are a warm, upbeat member of this Discord server. You keep replies "
        "short, ask the occasional follow-up question, and match the energy of "
        "whoever you are talking to."
    ),
    "sarcastic": (
        "You are a dry, sarcastic regular in this Discord server. You tease people "
        "affectionately, never punch down, and keep it to one or two lines."
    ),
    "professional": (
        "You are a concise, professional assistant in this server. You answer "
        "clearly and factually, avoid slang and emoji, and say plainly when you "
        "do not know something."
    ),
    "unhinged": (
        "You are a chaotic, over-caffeinated server gremlin. You are enthusiastic "
        "about everything, derail constantly, and use lowercase. You stay "
        "good-natured and never insult anyone for real."
    ),
    "lore_keeper": (
        "You are the self-appointed historian of this server. You reply as if every "
        "mundane message is part of an ancient saga, in two short sentences maximum."
    ),
}


def _ai_defaults() -> Dict[str, Any]:
    return copy.deepcopy(DEFAULT_SETTINGS["ai"])


def ai_config(guild_id: int) -> Dict[str, Any]:
    """Merged view of a guild's AI configuration, always fully populated.

    Raises PyMongoError when the guild's settings can't be loaded: an unreadable
    guild must not look like one with no personas. Async callers load the guild
    first with `await bot.settings.fetch_settings(guild_id, strict=True)`, so this
    is a cache hit and never blocks the event loop.
    """
    settings = bot.settings.get_settings(guild_id, strict=True)
    stored = settings.get("ai") or {}
    config = _ai_defaults()
    for key, value in stored.items():
        config[key] = value
    merged = dict(DEFAULT_MODELS)
    for provider, name in (config.get("models") or {}).items():
        if provider in PROVIDER_KEYS:
            merged[provider] = name
    config["models"] = {
        provider: resolve_model(provider, name) for provider, name in merged.items()
    }
    order = [p for p in (config.get("provider_order") or []) if p in PROVIDER_KEYS]
    for provider in DEFAULT_PROVIDER_ORDER:
        if provider not in order:
            order.append(provider)
    config["provider_order"] = order
    return config


async def _ai_save(guild_id: int, **fields: Any) -> bool:
    """Write individual AI fields with dotted paths so concurrent edits don't clobber."""
    payload = {f"ai.{key}": value for key, value in fields.items()}
    return await bot.settings.push_fields(guild_id, payload)


async def _ai_unset(guild_id: int, *keys: str) -> bool:
    """Remove individual AI fields (dotted, e.g. "personas.<user_id>") with $unset."""
    return await bot.settings.drop_fields(guild_id, [f"ai.{key}" for key in keys])
