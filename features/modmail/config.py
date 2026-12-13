"""Modmail settings, constants and ticket bookkeeping helpers.

Owns the custom ids, defaults, the per-user open cooldown map (_MODMAIL_LAST_OPEN,
swept by features.maintenance), _modmail_config, staff-role and ticket lookup, and
the ticket counter. Registers nothing. Depends on core.
"""

import asyncio
import copy
import time
from typing import Any, Dict, List, Optional, Tuple

import discord
from pymongo.errors import PyMongoError

from core.config import DEFAULT_SETTINGS
from core.bot import bot


# --------------------------------------------------------------------------- #
# Modmail - button-opened private ticket channels
# --------------------------------------------------------------------------- #

MODMAIL_OPEN_ID: str = "modmail:open"
MODMAIL_CLOSE_ID: str = "modmail:close"
MODMAIL_COOLDOWN_SECONDS: float = 600.0
MODMAIL_DEFAULT_PANEL: str = (
    "Need help from the staff team? Press the button below and I'll open a private "
    "channel for you. Only you and the staff can see it."
)
MODMAIL_DEFAULT_WELCOME: str = (
    "Thanks for reaching out. A staff member will be with you shortly.\n\n"
    "Please describe your issue here, with any screenshots or links that help. "
    "Press **Close ticket** below when you're done."
)
_MODMAIL_LAST_OPEN: Dict[Tuple[int, int], float] = {}


def _modmail_config(guild_id: int) -> Dict[str, Any]:
    stored: Dict[str, Any] = bot.settings.peek_settings(guild_id).get("modmail") or {}
    config: Dict[str, Any] = copy.deepcopy(DEFAULT_SETTINGS["modmail"])
    for key, value in stored.items():
        if key in config:
            config[key] = value
    return config


def _modmail_staff_roles(
    guild: discord.Guild, config: Dict[str, Any]
) -> List[discord.Role]:
    roles: List[discord.Role] = []
    for raw_id in config.get("staff_roles") or []:
        role: Optional[discord.Role] = guild.get_role(int(raw_id))
        if role is not None:
            roles.append(role)
    return roles


def _modmail_ticket_for(config: Dict[str, Any], user_id: int) -> Optional[str]:
    """Channel id of this member's open ticket, if any."""
    for channel_id, record in (config.get("tickets") or {}).items():
        if str(record.get("user_id")) == str(user_id) and not record.get("closed"):
            return str(channel_id)
    return None


async def _modmail_next_number(guild_id: int) -> int:
    try:
        counter = await asyncio.to_thread(
            bot.settings.meta.find_one_and_update,
            {"key": f"modmail:{guild_id}"},
            {"$inc": {"value": 1}},
            upsert=True,
            return_document=True,
        )
        return int((counter or {}).get("value", 1))
    except PyMongoError as exc:
        bot.log_error("ticket:counter", exc)
        return int(time.time()) % 100000
