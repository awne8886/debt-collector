"""Blocking yt-dlp / ffmpeg helpers. Call these through asyncio.to_thread.

Modules, in import order: options (yt-dlp/ffmpeg options, cookies, JS runtimes) ->
models (result types, errors) -> streams (stateless stream checks) -> routing
(client-group rotation, the direct/WARP route, warm-up; owns the mutable route
state) -> resolve (resolve_tracks / resolve_stream, the stream cache, probe).
"""

from utils.ytdl.options import (
    LOG_GUILD,
    _base_options,
    _cookie_file,
    _find_cookie_file,
    _warn_socks_once,
    _writable_cookie_file,
    ffmpeg_executable,
    ffmpeg_input_options,
)
from utils.ytdl.diagnostics import (
    environment_report,
    memory_snapshot,
)
from utils.ytdl.models import (
    ExtractionError,
    ResolvedQuery,
    StreamInfo,
    _entry_to_track,
    friendly_error,
)
from utils.ytdl.streams import (
    _check_playable,
)
from utils.ytdl.routing import (
    ATTEMPT_BUDGET_SECONDS,
    Strategy,
    _COOKIE_CLIENTS,
    _JSLESS_CLIENTS,
    _JS_CLIENTS,
    _is_final,
    _stream_cache,
    route_status,
    set_route_hooks,
    start_warp_early,
    strategies,
    stream_failed,
    warm_up,
)
from utils.ytdl.resolve import (
    probe,
    resolve_stream,
    resolve_tracks,
)

__all__ = [
    "LOG_GUILD",
    "environment_report",
    "memory_snapshot",
    "_base_options",
    "_cookie_file",
    "_find_cookie_file",
    "_warn_socks_once",
    "_writable_cookie_file",
    "ffmpeg_executable",
    "ffmpeg_input_options",
    "ExtractionError",
    "ResolvedQuery",
    "StreamInfo",
    "_entry_to_track",
    "friendly_error",
    "_check_playable",
    "ATTEMPT_BUDGET_SECONDS",
    "Strategy",
    "_COOKIE_CLIENTS",
    "_JSLESS_CLIENTS",
    "_JS_CLIENTS",
    "_is_final",
    "_stream_cache",
    "route_status",
    "set_route_hooks",
    "start_warp_early",
    "strategies",
    "stream_failed",
    "warm_up",
    "probe",
    "resolve_stream",
    "resolve_tracks",
]
