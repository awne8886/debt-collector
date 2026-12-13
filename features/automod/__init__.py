"""Automod: message filters (invites, links, spam, caps, mentions) with actions
and escalation.

Modules, in import order: filters (_handle_automod, called from the on_message
pipeline) -> commands (the /automod group).
"""

from features.automod.filters import (
    _handle_automod,
)
import features.automod.commands  # noqa: F401

__all__ = [
    "_handle_automod",
]
