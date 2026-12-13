"""YouTube / YouTube Music voice playback (the Music cog).

Slash and prefix commands share one implementation (hybrid commands). Playback
runs per guild through a `GuildPlayer`; blocking yt-dlp work is pushed to threads.
core/bot.py loads this package as an extension; `setup` adds the cog.
Modules, in import order: helpers -> player -> cog_commands -> cog.
"""

from cogs.music.helpers import (
    _is_superuser,
    warp_hint_is_fresh,
)
from cogs.music.player import (
    GuildPlayer,
)
import cogs.music.cog_commands  # noqa: F401
from cogs.music.cog import (
    MusicCog,
    setup,
)

__all__ = [
    "_is_superuser",
    "warp_hint_is_fresh",
    "GuildPlayer",
    "MusicCog",
    "setup",
]
