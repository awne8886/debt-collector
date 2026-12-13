"""Music constants and small helpers shared by the player and the cog.

Owns the timeouts/limits, MUSIC_COLOR, the WARP hint keys and freshness check,
MusicError, the libopus / DAVE voice checks and title/link/member helpers.
Registers nothing. Depends on utils.music and core.permissions.
"""

import contextlib
import logging
import os
from typing import Any, List, Optional, Union

import discord

from core.permissions import is_superuser
from utils.music import (
    Track,
)
from utils.ytdl import (
    ATTEMPT_BUDGET_SECONDS,
)

log = logging.getLogger("debt-collector.music.helpers")


IDLE_TIMEOUT: float = 180.0  # leave this long after the queue runs dry
ALONE_TIMEOUT: float = 120.0  # leave this long after everyone else has left
# The client rotation stops starting new attempts after its budget; leave room for the last one.
RESOLVE_TIMEOUT: float = ATTEMPT_BUDGET_SECONDS + 45.0
STALL_CHECK_SECONDS: float = 6.0  # no audio from ffmpeg this long after play() = stalled stream
DAVE_READY_TIMEOUT: float = 5.0  # wait this long for voice end-to-end encryption to be ready
INSTANT_FAILURE_SECONDS: float = 3.0  # a track that ends sooner than this "died"
MIN_TRACK_FOR_FAILURE_CHECK: int = 10  # ...but only judge tracks at least this long
MAX_QUICK_FAILURES: int = 3
CONNECT_TIMEOUT: float = 20.0
MAX_VOLUME: int = 150
MUSIC_COLOR: int = 0x1DB954

try:
    DEFAULT_VOLUME: int = min(max(int(os.getenv("MUSIC_DEFAULT_VOLUME", "50")), 0), MAX_VOLUME)
except ValueError:
    DEFAULT_VOLUME = 50
try:
    MAX_TRACK_SECONDS: int = int(os.getenv("MUSIC_MAX_DURATION", str(3 * 3600)))
except ValueError:
    MAX_TRACK_SECONDS = 3 * 3600

VoiceChannel = Union[discord.VoiceChannel, discord.StageChannel]

# Bot-meta keys (MultiTenantSettingsManager.get_meta / set_meta).
WARP_HINT_KEY: str = "music:warp_needed"  # {"since": unix ts}: YouTube refused this host
WARP_ACCOUNT_KEY: str = "music:warp_account"  # the WARP registration, private key included
WARP_HINT_MAX_AGE: float = 7 * 86400.0


def warp_hint_is_fresh(record: Any, now: float, max_age: float = WARP_HINT_MAX_AGE) -> bool:
    """Whether a music:warp_needed record says this host needed WARP recently."""
    if not isinstance(record, dict):
        return False
    since = record.get("since")
    if isinstance(since, bool) or not isinstance(since, (int, float)):
        return False
    return 0 <= now - since < max_age


class MusicError(Exception):
    """A problem to show the user (never a bug)."""


def _check_davey() -> None:
    """Warn when davey is too new for this discord.py: voice then plays but nobody hears it."""
    try:
        from importlib.metadata import version

        davey_version: str = version("davey")
    except Exception:
        return
    parts = davey_version.split(".")
    too_new: bool = len(parts) >= 2 and parts[0] == "0" and parts[1].isdigit() and int(parts[1]) >= 2
    if too_new and discord.__version__ in ("2.7.0", "2.7.1"):
        log.warning(
            "davey %s with discord.py %s: listeners won't hear the bot (DAVE voice encryption "
            "mismatch). Install davey<0.2 (requirements.txt pins it).",
            davey_version, discord.__version__,
        )
    else:
        log.info("Voice encryption: davey %s, discord.py %s", davey_version, discord.__version__)


def _voice_encryption_state(vc: Any) -> str:
    """DAVE (Discord's end-to-end voice encryption) status, for the logs.

    When a channel uses DAVE and the bot's session isn't ready, Discord shows the bot
    speaking but listeners hear silence, so this is the first thing to check.
    """
    connection = getattr(vc, "_connection", None)
    version = getattr(connection, "dave_protocol_version", None)
    if version is None:
        return "DAVE status unknown"
    if not version:
        return "DAVE not in use"
    return f"DAVE v{version}, ready={bool(getattr(connection, 'can_encrypt', False))}"


def opus_available() -> bool:
    """True when libopus can be loaded (needed for live volume control)."""
    import discord.opus as opus

    if opus.is_loaded():
        return True
    with contextlib.suppress(Exception):
        opus._load_default()
    if opus.is_loaded():
        return True
    for name in ("libopus.so.0", "libopus.so", "libopus.0.dylib", "opus"):
        with contextlib.suppress(Exception):
            opus.load_opus(name)
            if opus.is_loaded():
                return True
    return False


def _clean_title(title: str, limit: int = 60) -> str:
    cleaned: str = title.replace("[", "(").replace("]", ")").replace("\n", " ")
    if len(cleaned) > limit:
        cleaned = cleaned[: limit - 1].rstrip() + "…"
    return discord.utils.escape_markdown(cleaned)


def _track_link(track: Track, limit: int = 60) -> str:
    return f"[{_clean_title(track.title, limit)}]({track.url})"


def _is_superuser(user: discord.abc.User) -> bool:
    """The bot's superuser check (core.permissions)."""
    return is_superuser(user)


def _humans(channel: Optional[VoiceChannel]) -> List[discord.Member]:
    if channel is None:
        return []
    return [m for m in channel.members if not m.bot]
