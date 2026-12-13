"""Per-guild automations: auto-responses and auto-reactions.

Modules, in import order: autoreact_rules (trigger patterns, emoji parsing, stored
triggers) -> autorespond (_apply_guild_automations, called from the on_message
pipeline, and /autorespond) -> autoreact (the /autoreact group).
"""

from features.automations.autoreact_rules import (
    _parse_emoji_tokens,
)
from features.automations.autorespond import (
    _apply_guild_automations,
)
import features.automations.autoreact  # noqa: F401

__all__ = [
    "_parse_emoji_tokens",
    "_apply_guild_automations",
]
