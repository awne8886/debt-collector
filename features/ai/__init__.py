"""The AI subsystem: config, abuse filters, memory, quota, prompts, providers and
the message handler. Importing this package registers the AI flush loop
(history.py) and nothing else; the pipeline calls handler._handle_ai.
Submodules are imported in dependency order: config -> abuse -> history ->
quota -> prompt -> providers -> handler.
"""

from features.ai.config import (
    AI_PRESETS,
    AI_WORD_LIMIT_MAX,
    DEFAULT_PROVIDER_ORDER,
    MODEL_CATALOG,
    PROVIDER_KEYS,
    _ai_save,
    _ai_unset,
    ai_config,
    resolve_model,
)
import features.ai.abuse  # noqa: F401
from features.ai.history import (
    _ai_remember,
    _clear_ai_history,
    ai_flush_loop,
)
from features.ai.quota import (
    _ai_daily_key,
    _ai_quota_left,
    _ai_quota_spend,
)
from features.ai.prompt import (
    _ai_names,
    _ai_reply_leaks_prompt,
    _ai_word_limit,
    _format_history,
    _strip_thought_blocks,
    build_system_prompt,
    chunk_text,
)
from features.ai.providers import (
    ai_generate_reply,
)
from features.ai.handler import (
    _ai_is_ignored,
    _handle_ai,
)

__all__ = [
    "AI_PRESETS",
    "AI_WORD_LIMIT_MAX",
    "DEFAULT_PROVIDER_ORDER",
    "MODEL_CATALOG",
    "PROVIDER_KEYS",
    "_ai_save",
    "_ai_unset",
    "ai_config",
    "resolve_model",
    "_ai_remember",
    "_clear_ai_history",
    "ai_flush_loop",
    "_ai_daily_key",
    "_ai_quota_left",
    "_ai_quota_spend",
    "_ai_names",
    "_ai_reply_leaks_prompt",
    "_ai_word_limit",
    "_format_history",
    "_strip_thought_blocks",
    "build_system_prompt",
    "chunk_text",
    "ai_generate_reply",
    "_ai_is_ignored",
    "_handle_ai",
]
