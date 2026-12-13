"""Utility commands: snipe, echo, AFK, emojis, tags and polls.

Modules, in import order: messages (/snipe, /echoset, /echo) -> afk (/afk and the
AFK hooks the on_message pipeline calls) -> emojis (/emojis, /steal) -> tags (the
/tag group) -> poll (/poll).
"""

import features.utility.messages  # noqa: F401
from features.utility.afk import (
    _handle_afk_mentions,
    _handle_afk_return,
)
import features.utility.emojis  # noqa: F401
import features.utility.tags  # noqa: F401
import features.utility.poll  # noqa: F401

__all__ = [
    "_handle_afk_mentions",
    "_handle_afk_return",
]
