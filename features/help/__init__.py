"""The /help and /commands commands and the command catalogue behind them.

Modules, in import order: catalog (categories, one-line summaries, taunts) ->
describe (which commands a member sees, how each is described) -> commands
(registers /help and /commands). When a new command is missing from /help, add it
to catalog.COMMAND_CATEGORY; on_ready warns about any that are.
"""

from features.help.catalog import (
    COMMAND_CATEGORY,
    PEASANT_TAUNTS,
)
from features.help.describe import (
    _uncategorised_roots,
)
import features.help.commands  # noqa: F401

__all__ = [
    "COMMAND_CATEGORY",
    "PEASANT_TAUNTS",
    "_uncategorised_roots",
]
