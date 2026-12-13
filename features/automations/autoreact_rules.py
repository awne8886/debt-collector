"""Auto-react rules: limits and modes, trigger -> regex compilation (cached),
emoji token parsing/validation, the stored triggers of a guild and the trigger
autocomplete. Registers nothing. Depends on core.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

import discord
from discord import app_commands

from core.bot import bot


AUTOREACT_MAX_TRIGGERS: int = 50
AUTOREACT_MAX_EMOJIS: int = 5
AUTOREACT_REACTION_CAP: int = 6
AUTOREACT_MODES: Tuple[str, ...] = ("word", "anywhere")

_AUTOREACT_CUSTOM_EMOJI_RE: re.Pattern = re.compile(r"<a?:\w{2,32}:(\d{15,25})>")
_AUTOREACT_UNICODE_EMOJI_RE: re.Pattern = re.compile(
    "(?:[\U0001f1e6-\U0001f1ff]{2})"
    "|(?:[0-9#*]\ufe0f?\u20e3)"
    "|(?:[\U0001f000-\U0001faff\u2600-\u27bf\u2b00-\u2bff\u2190-\u21ff\u2300-\u23ff]"
    "[\ufe00-\ufe0f\U0001f3fb-\U0001f3ff]*"
    "(?:\u200d[\U0001f000-\U0001faff\u2600-\u27bf\u2b00-\u2bff\u2300-\u23ff]"
    "[\ufe00-\ufe0f\U0001f3fb-\U0001f3ff]*)*)"
)
_AUTOREACT_ANY_EMOJI_RE: re.Pattern = re.compile(
    "(?:" + _AUTOREACT_CUSTOM_EMOJI_RE.pattern + ")"
    "|(?:" + _AUTOREACT_UNICODE_EMOJI_RE.pattern + ")"
)
_AUTOREACT_PATTERN_CACHE: Dict[Tuple[str, str], re.Pattern] = {}


def _autoreact_pattern(trigger: str, mode: str) -> re.Pattern:
    """Compiled matcher for one trigger, cached across messages.

    "word" requires the trigger to stand alone, so `a` does not fire on `maze`.
    "anywhere" is a plain substring match, so `a` does fire on `maze`.
    """
    key: Tuple[str, str] = (trigger, mode)
    cached: Optional[re.Pattern] = _AUTOREACT_PATTERN_CACHE.get(key)
    if cached is not None:
        return cached

    escaped: str = re.escape(trigger)
    if mode == "word":
        pattern = re.compile(r"(?<!\w)" + escaped + r"(?!\w)", re.IGNORECASE)
    else:
        pattern = re.compile(escaped, re.IGNORECASE)

    if len(_AUTOREACT_PATTERN_CACHE) > 500:
        _AUTOREACT_PATTERN_CACHE.clear()
    _AUTOREACT_PATTERN_CACHE[key] = pattern
    return pattern


def _parse_emoji_tokens(raw: str) -> List[str]:
    """Pull custom and unicode emojis out of free text, left to right.

    One scan over a combined pattern, so the returned order is exactly the
    order they appear in the input - mixing custom and unicode does not
    reshuffle them. Accepts them run together or space separated.
    """
    tokens: List[str] = []
    for match in _AUTOREACT_ANY_EMOJI_RE.finditer(raw or ""):
        token: str = match.group(0).strip()
        if token and token not in tokens:
            tokens.append(token)
    return tokens


def _emoji_is_usable(token: str) -> bool:
    """Custom emojis must be reachable by the bot; unicode is always fine."""
    match: Optional[re.Match] = _AUTOREACT_CUSTOM_EMOJI_RE.fullmatch(token)
    if match is None:
        return True
    return bot.get_emoji(int(match.group(1))) is not None


def _autoreact_triggers(guild_id: int) -> Dict[str, Dict[str, Any]]:
    """Normalized trigger map: {trigger: {"emojis": [...], "mode": "word"}}."""
    stored: Any = (bot.settings.peek_settings(guild_id).get("autoreact") or {}).get(
        "triggers"
    )
    result: Dict[str, Dict[str, Any]] = {}
    if not isinstance(stored, dict):
        return result
    for trigger, spec in stored.items():
        if isinstance(spec, dict):
            emojis: List[str] = [str(e) for e in (spec.get("emojis") or [])]
            mode: str = str(spec.get("mode") or "word")
        elif isinstance(spec, list):  # tolerate an older shape
            emojis = [str(e) for e in spec]
            mode = "word"
        else:
            continue
        if not emojis:
            continue
        result[str(trigger)] = {
            "emojis": emojis[:AUTOREACT_MAX_EMOJIS],
            "mode": mode if mode in AUTOREACT_MODES else "word",
        }
    return result


async def _autoreact_trigger_autocomplete(
    interaction: discord.Interaction, current: str
) -> List[app_commands.Choice[str]]:
    if interaction.guild_id is None:
        return []
    needle: str = (current or "").casefold()
    triggers: Dict[str, Dict[str, Any]] = _autoreact_triggers(interaction.guild_id)
    matches: List[str] = [t for t in triggers if needle in t.casefold()]
    matches.sort()
    return [
        app_commands.Choice(
            name=f"{trigger} ({''.join(triggers[trigger]['emojis'])})"[:100],
            value=trigger,
        )
        for trigger in matches[:25]
    ]
