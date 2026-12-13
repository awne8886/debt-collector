"""Modmail: button-opened private ticket channels, their persistent panel and
close views, transcripts and the /ticket command group.
Modules, in import order: config -> transcript -> tickets (views + open/close;
registers the two persistent views) -> commands (the /ticket group).
"""

from features.modmail.config import (
    _MODMAIL_LAST_OPEN,
)
import features.modmail.transcript  # noqa: F401
import features.modmail.tickets  # noqa: F401
import features.modmail.commands  # noqa: F401

__all__ = [
    "_MODMAIL_LAST_OPEN",
]
