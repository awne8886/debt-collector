"""The counting game: members count up in one channel; a wrong number breaks
the run unless someone spends a daily save.

Modules, in import order: state (per-guild count in the `counting` collection,
locks, daily saves) -> saves (the persistent "use a save" button; registers it in
DYNAMIC_ITEMS) -> game (number parsing, handle_counting / retraction, breaks,
milestones; called from the on_message pipeline) -> commands (the /counting
slash group).
"""

from features.counting.state import (
    _COUNTING_LOCKS,
    _counting_saves_used,
    _counting_today,
)
from features.counting.saves import (
    CountingSaveButton,
    CountingSaveView,
    _counting_use_save,
)
from features.counting.game import (
    _counting_broken_embed,
    _extract_and_parse_number,
    _parse_counting_number,
    handle_counting,
    handle_counting_retraction,
)
import features.counting.commands  # noqa: F401

__all__ = [
    "_COUNTING_LOCKS",
    "_counting_saves_used",
    "_counting_today",
    "CountingSaveButton",
    "CountingSaveView",
    "_counting_use_save",
    "_counting_broken_embed",
    "_extract_and_parse_number",
    "_parse_counting_number",
    "handle_counting",
    "handle_counting_retraction",
]
