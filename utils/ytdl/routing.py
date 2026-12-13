"""Client-group rotation and the direct/WARP route, with their shared state.

Owns Strategy, the client groups, the preferred/demoted strategy and route hooks
(module globals rebound here, so every reader lives here too), _run_with_rotation,
the switch to WARP, stream_failed, route_status and warm_up. Depends on options and
streams.
"""

import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from utils import warp
from utils.ytdl.options import (
    _YtdlLogger,
    _redact,
    _base_options,
    _cookie_file,
    _player_clients,
)
from utils.ytdl.models import ExtractionError, StreamInfo, friendly_error
from utils.ytdl.streams import _check_playable, _configure_stream, _require_audio

log = logging.getLogger("debt-collector.music.ytdl.routing")


# --------------------------------------------------------------------------- #
# Client rotation
#
# YouTube treats its "clients" (web, TV, iOS, Vision Pro, Android VR, ...) differently,
# and which ones work changes with the host's IP, whether cookies are sent and
# YouTube's experiments of the week. Music bots built on Lavalink's youtube-source
# plugin handle this by trying clients in turn until one returns audio; this does the
# same with yt-dlp, and remembers which group worked so the next play starts there.
# --------------------------------------------------------------------------- #

# Clients that accept cookies and still return some audio without a PO token (the TV
# clients all of it; the web ones format 18 or HLS).
_COOKIE_CLIENTS: Tuple[str, ...] = ("tv_samsung", "tv", "web_embedded", "mweb", "web_music")
# Clients that need no JavaScript (fast on a slow CPU) but can't take cookies.
_JSLESS_CLIENTS: Tuple[str, ...] = ("visionos", "ios_producer", "android_vr")
# Cookie-less clients that do need the JavaScript player.
_JS_CLIENTS: Tuple[str, ...] = ("tv_samsung", "web_embedded", "mweb", "tv_simply", "web_music")

# Failures no other client can fix, so the rotation stops early.
_FINAL_ERRORS: Tuple[str, ...] = (
    "private video",
    "members-only",
    "members only",
    "join this channel",
    "copyright",
    "has been removed",
    "account associated with this video has been terminated",
    "live event will begin",
    "premieres in",
    "not available in your country",
    "made this video available in your country",
    "blocked it in your country",
    "is not a valid url",
    "unsupported url",
)

try:
    ATTEMPT_BUDGET_SECONDS: float = max(float(os.getenv("YTDL_ATTEMPT_BUDGET", "75")), 5.0)
except ValueError:
    ATTEMPT_BUDGET_SECONDS = 75.0
_STREAM_TTL_SECONDS: float = 20 * 60
_FAST_ENOUGH_SECONDS: float = 8.0
_PROBE_VIDEO: str = "https://www.youtube.com/watch?v=jNQXAC9IVRw"  # "Me at the zoo"


@dataclass(frozen=True)
class Strategy:
    clients: Tuple[str, ...]  # empty: let yt-dlp choose
    cookies: bool

    @property
    def label(self) -> str:
        names: str = ",".join(self.clients) or "yt-dlp default"
        return f"{names} ({'with' if self.cookies else 'no'} cookies)"


_state_lock = threading.Lock()
_preferred: Optional[Strategy] = None
_demoted: Optional[Strategy] = None  # its last stream died at once; tried last
_stream_cache: Dict[str, Tuple[float, "StreamInfo"]] = {}


def route_status() -> Dict[str, Any]:
    """Diagnostics only: which route YouTube traffic takes and which clients lead."""
    with _state_lock:
        preferred: Optional[Strategy] = _preferred
        demoted: Optional[Strategy] = _demoted
        cached: int = len(_stream_cache)
    if os.getenv("YTDL_PROXY", "").strip():
        route = "YTDL_PROXY"
    elif warp.proxy_url() is not None:
        route = "Cloudflare WARP"
    else:
        route = "direct"
    return {
        "route": route,
        "preferred": preferred.label if preferred else None,
        "demoted": demoted.label if demoted else None,
        "cached_streams": cached,
    }


def _rotation_enabled() -> bool:
    return os.getenv("YTDL_CLIENT_ROTATION", "1").strip().lower() not in ("0", "false", "off", "no")


def strategies() -> List[Strategy]:
    """Every client group to try, in order. The first is what the owner configured."""
    configured: Tuple[str, ...] = tuple(_player_clients())
    has_cookies: bool = _cookie_file() is not None
    if not _rotation_enabled():
        return [Strategy(configured, has_cookies)]
    order: List[Strategy] = []
    if configured:
        order.append(Strategy(configured, has_cookies))
    # Clients that need no JavaScript come first unless the owner chose clients: they
    # are the fastest, and the others make yt-dlp start deno, which on a 512 MB host
    # (Render's free plan) can use enough memory to get the whole bot killed.
    order.append(Strategy(_JSLESS_CLIENTS, False))
    order.append(Strategy((), has_cookies))
    if has_cookies:
        order.append(Strategy(_COOKIE_CLIENTS, True))
    order.append(Strategy(_JS_CLIENTS, False))
    unique: List[Strategy] = []
    for strategy in order:
        if strategy not in unique:
            unique.append(strategy)
    return unique


def _ordered_strategies() -> List[Strategy]:
    """strategies(), with the group that last worked moved to the front."""
    order: List[Strategy] = strategies()
    with _state_lock:
        preferred: Optional[Strategy] = _preferred
        demoted: Optional[Strategy] = _demoted
    if demoted is not None and demoted in order and len(order) > 1:
        order.remove(demoted)
        order.append(demoted)
    if preferred is not None and preferred in order:
        order.remove(preferred)
        order.insert(0, preferred)
    return order


def stream_failed() -> None:
    """The last stream died as soon as it started (YouTube refused it): try other clients first.

    Stream URLs can resolve fine and still be refused when fetched, e.g. when a client
    needs a PO token for the download itself. Lavalink's YouTube source reacts to that
    by switching clients; so does this.
    """
    global _preferred, _demoted
    with _state_lock:
        if _preferred is None:
            return
        _demoted, _preferred = _preferred, None
        label: str = _demoted.label
    log.warning("A stream from %s died at once; trying other YouTube clients first", label)


def _remember(strategy: Strategy) -> None:
    global _preferred
    with _state_lock:
        changed: bool = _preferred != strategy
        _preferred = strategy
    if changed:
        log.info("YouTube is answering through %s; trying that first from now on", strategy.label)


def _options_for(strategy: Strategy) -> Dict[str, Any]:
    options: Dict[str, Any] = _base_options()
    if not strategy.cookies:
        options.pop("cookiefile", None)
    options.pop("extractor_args", None)
    if strategy.clients:
        options["extractor_args"] = {"youtube": {"player_client": list(strategy.clients)}}
    return options


def _is_final(message: str) -> bool:
    text: str = (message or "").lower()
    return any(marker in text for marker in _FINAL_ERRORS)


def _run_with_rotation(
    target: str,
    configure: Callable[[Dict[str, Any]], None],
    *,
    process: bool = True,
    check: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Run yt-dlp on `target`, moving through the client groups until one succeeds.

    `check` may raise yt_dlp's DownloadError to reject a result (e.g. no audio URL),
    which moves on to the next group like any other failure.
    """
    if warp.mode() == "on" and warp.available() and warp.proxy_url() is None:
        _switch_to_warp()
    try:
        return _rotate(target, configure, process=process, check=check)
    except _RouteChanged:
        return _rotate(target, configure, process=process, check=check)


# What YouTube says when it refuses the host's IP address outright.
_IP_BLOCK_SIGNS: Tuple[str, ...] = (
    "sign in to confirm you",
    "unable to download api page: http error 403",
)


# Route hooks, set by the music cog so this module needn't know about the database.
# Both are called from worker threads and may block.
_on_warp_needed: Optional[Callable[[], None]] = None
_on_direct_success: Optional[Callable[[], None]] = None


def set_route_hooks(
    *,
    warp_needed: Optional[Callable[[], None]] = None,
    direct_success: Optional[Callable[[], None]] = None,
) -> None:
    """``warp_needed`` runs when YouTube refuses this host's IP and WARP is tried;
    ``direct_success`` runs after a request succeeds without WARP or a proxy."""
    global _on_warp_needed, _on_direct_success
    _on_warp_needed, _on_direct_success = warp_needed, direct_success


def _call_hook(hook: Optional[Callable[[], None]]) -> None:
    if hook is None:
        return
    try:
        hook()
    except Exception as exc:
        log.debug("Route hook failed: %s", exc)


def _on_direct_route() -> bool:
    return not os.getenv("YTDL_PROXY", "").strip() and warp.proxy_url() is None


def start_warp_early() -> bool:
    """Route YouTube through WARP before any direct attempt (the host is known to be
    refused). False if WARP can't be used or didn't start; the caller carries on."""
    if warp.mode() != "auto" or not warp.available() or warp.proxy_url() is not None:
        return False
    return _switch_to_warp()


class _RouteChanged(Exception):
    """YouTube traffic now goes another way (WARP); start the rotation again."""


def _looks_ip_blocked(message: str, warnings: List[str]) -> bool:
    text: str = " ".join([message, *warnings]).lower()
    return any(sign in text for sign in _IP_BLOCK_SIGNS)


def _switch_to_warp() -> bool:
    """Start WARP and route YouTube through it. False if it can't be used or started."""
    global _preferred, _demoted
    if not warp.available():
        return False
    if warp.proxy_url() is not None:
        return False  # already on WARP; a retry through it wouldn't change anything
    if warp.ensure_started() is None:
        return False
    with _state_lock:
        _preferred = None  # which clients work depends on the IP, so start over
        _demoted = None
        _stream_cache.clear()
    return True


def _rotate(
    target: str,
    configure: Callable[[Dict[str, Any]], None],
    *,
    process: bool,
    check: Optional[Callable[[Dict[str, Any]], None]],
) -> Dict[str, Any]:
    import yt_dlp

    started: float = time.monotonic()
    first_error: Optional[str] = None
    tried: List[str] = []
    for strategy in _ordered_strategies():
        if tried and time.monotonic() - started > ATTEMPT_BUDGET_SECONDS:
            log.warning("Gave up on %s after %.0fs (tried %s)", target, time.monotonic() - started, "; ".join(tried))
            break
        options: Dict[str, Any] = _options_for(strategy)
        configure(options)
        logger: _YtdlLogger = options["logger"]
        attempt_started: float = time.monotonic()
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info: Optional[Dict[str, Any]] = ydl.extract_info(target, download=False, process=process)
            if not info:
                raise yt_dlp.utils.DownloadError("ERROR: Video unavailable")
            if check is not None:
                check(info)
        except yt_dlp.utils.DownloadError as exc:
            message: str = str(exc)
            tried.append(strategy.label)
            log.warning(
                "yt-dlp failed for %s via %s in %.1fs: %s",
                target, strategy.label, time.monotonic() - attempt_started,
                _redact(message.splitlines()[0][:400] if message else message),
            )
            for warning in logger.warnings[-5:]:
                log.info("  yt-dlp said: %s", warning)
            # The first error is usually the most telling (the owner's own setup).
            if first_error is None or (_is_final(message) and not _is_final(first_error)):
                first_error = message
            if _is_final(message):
                break
            # YouTube refusing this IP: no other client will do better from here, so
            # hand over to WARP (auto mode) instead of waiting through the rest.
            if (
                warp.mode() == "auto"
                and warp.available()
                and warp.proxy_url() is None
                and _looks_ip_blocked(message, logger.warnings)
            ):
                log.warning("YouTube is refusing this server's IP; trying Cloudflare WARP")
                _call_hook(_on_warp_needed)
                if _switch_to_warp():
                    raise _RouteChanged() from None
            continue
        if tried:
            log.info("Recovered %s via %s after: %s", target, strategy.label, "; ".join(tried))
        _remember(strategy)
        if _on_direct_route():
            _call_hook(_on_direct_success)
        return info
    raise ExtractionError(friendly_error(first_error or "")) from None


def warm_up() -> Optional[Strategy]:
    """Find the route and the fastest working client group before anyone asks.

    The rotation keeps the first group that works, which can be a slow one (on
    Render through WARP, the cookie groups take ~15 s and the JavaScript-free group
    ~3 s), so groups are timed in order until one is fast enough, and the fastest
    becomes the first choice.
    """
    try:
        _run_with_rotation(_PROBE_VIDEO, _configure_stream, check=_require_audio)
    except ExtractionError as exc:
        log.warning("YouTube warm-up failed with every client group: %s", _redact(exc))
        return None
    fastest: Optional[Tuple[float, Strategy]] = None
    for strategy in strategies():
        elapsed: Optional[float] = _time_strategy(strategy)
        if elapsed is not None and (fastest is None or elapsed < fastest[0]):
            fastest = (elapsed, strategy)
        if fastest is not None and fastest[0] <= _FAST_ENOUGH_SECONDS:
            break  # timing the slower (deno-running) groups too would only cost memory
    if fastest is not None:
        log.info("Fastest YouTube client group: %s (%.1fs)", fastest[1].label, fastest[0])
        _remember(fastest[1])
    with _state_lock:
        return _preferred


def _time_strategy(strategy: Strategy) -> Optional[float]:
    """Seconds one group takes to resolve audio that really plays, or None if it doesn't.

    Playback is checked too: some clients (android_vr through WARP, for one) resolve
    fine but YouTube refuses the stream itself.
    """
    import yt_dlp

    options: Dict[str, Any] = _options_for(strategy)
    _configure_stream(options)
    started: float = time.monotonic()
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(_PROBE_VIDEO, download=False)
        _require_audio(info or {})
    except yt_dlp.utils.DownloadError:
        return None
    elapsed: float = time.monotonic() - started
    if _check_playable(info, seconds=2) is not None:
        return None
    return elapsed
