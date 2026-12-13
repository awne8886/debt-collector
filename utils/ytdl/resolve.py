"""Turning queries and tracks into playable streams, plus the owner probe.

Owns resolve_tracks, resolve_stream, the one-shot stream-URL cache helpers and
probe (diagnostics: every client group from this host). Depends on routing.
"""

import logging
import time
from typing import Any, Dict, List, Optional, Tuple

from utils.music import (
    ParsedQuery,
    QueryKind,
    Track,
)
from utils.ytdl.models import (
    ExtractionError,
    MAX_PLAYLIST_ITEMS,
    ResolvedQuery,
    StreamInfo,
    _entry_to_track,
)
from utils.ytdl.streams import (
    _check_playable,
    _configure_stream,
    _require_audio,
    _stream_url,
)
from utils.ytdl.routing import (
    Strategy,
    _PROBE_VIDEO,
    _STREAM_TTL_SECONDS,
    _options_for,
    _run_with_rotation,
    _state_lock,
    _stream_cache,
    strategies,
)

log = logging.getLogger("debt-collector.music.ytdl.resolve")


def resolve_tracks(
    query: ParsedQuery, requester_id: int, requester_name: str
) -> ResolvedQuery:
    """Look up metadata for a link or search.

    A single video is fully resolved here, stream URL included, so playing it right
    away doesn't ask YouTube a second time.
    """
    if query.kind is QueryKind.VIDEO:
        info: Dict[str, Any] = _resolve_video(query.value)
        track = _entry_to_track(info, requester_id, requester_name)
        if track is None:
            raise ExtractionError("That video is unavailable.")
        return ResolvedQuery([track])

    target: str = query.value

    def configure(options: Dict[str, Any]) -> None:
        if query.kind is QueryKind.PLAYLIST:
            options.update(
                {"noplaylist": False, "extract_flat": "in_playlist", "playlistend": MAX_PLAYLIST_ITEMS}
            )
        else:
            options.update({"extract_flat": "in_playlist"})

    if query.kind is QueryKind.SEARCH:
        target = f"ytsearch1:{query.value}"

    info = _run_with_rotation(target, configure)

    entries: List[Dict[str, Any]] = [e for e in (info.get("entries") or []) if e]
    tracks: List[Track] = []
    for entry in entries[: MAX_PLAYLIST_ITEMS if query.kind is QueryKind.PLAYLIST else 1]:
        track = _entry_to_track(entry, requester_id, requester_name)
        if track is not None:
            tracks.append(track)

    if not tracks:
        raise ExtractionError(
            "I couldn't find anything for that."
            if query.kind is QueryKind.SEARCH
            else "That playlist is empty or entirely unavailable."
        )
    title: Optional[str] = info.get("title") if query.kind is QueryKind.PLAYLIST else None
    return ResolvedQuery(tracks, playlist_title=title)


def _resolve_video(url: str) -> Dict[str, Any]:
    info: Dict[str, Any] = _run_with_rotation(url, _configure_stream, check=_require_audio)
    _cache_stream(url, info)
    return info


def _cache_stream(url: str, info: Dict[str, Any]) -> None:
    stream: StreamInfo = _to_stream(info)
    now: float = time.monotonic()
    with _state_lock:
        for key in [k for k, (expires, _) in _stream_cache.items() if expires <= now]:
            del _stream_cache[key]
        if len(_stream_cache) >= 64:
            _stream_cache.pop(next(iter(_stream_cache)))
        _stream_cache[url] = (now + _STREAM_TTL_SECONDS, stream)


def _cached_stream(url: str) -> Optional["StreamInfo"]:
    with _state_lock:
        entry = _stream_cache.pop(url, None)
    if entry is None or entry[0] <= time.monotonic():
        return None
    return entry[1]


def _to_stream(info: Dict[str, Any]) -> "StreamInfo":
    url: Optional[str] = _stream_url(info)
    if not url:
        raise ExtractionError("YouTube gave me no playable audio for that video.")
    duration = info.get("duration")
    return StreamInfo(
        url=url,
        headers=dict(info.get("http_headers") or {}),
        duration=int(duration) if duration is not None else None,
        is_live=bool(info.get("is_live")),
        thumbnail=info.get("thumbnail"),
        title=info.get("title"),
    )


def resolve_stream(track: Track) -> StreamInfo:
    """A stream URL for `track`: the one found while queueing it if still fresh, else a new one.

    Cached URLs are used once: a seek or a volume restart asks again, so a URL that
    YouTube has since revoked can't get stuck.
    """
    cached: Optional[StreamInfo] = _cached_stream(track.url)
    if cached is not None:
        return cached
    return _to_stream(_run_with_rotation(track.url, _configure_stream, check=_require_audio))


def probe(url: str = _PROBE_VIDEO, singles: bool = True) -> List[Tuple[str, bool, float, str]]:
    """Try every client group (not stopping at the first success) and log each result.

    Diagnostics for the bot owner: shows which groups work from this host right now.
    """
    import yt_dlp

    results: List[Tuple[str, bool, float, str]] = []
    groups: List[Strategy] = strategies()
    single_clients: List[Strategy] = []
    for group in groups if singles else []:
        for client in group.clients:
            single = Strategy((client,), group.cookies)
            if single not in groups and single not in single_clients:
                single_clients.append(single)
    for strategy in groups + single_clients:
        if strategy in single_clients and not any(ok for _, ok, _, _ in results):
            # A group works when any of its clients does, so none of these will.
            log.info("probe: every client group failed, skipping single clients")
            break
        options: Dict[str, Any] = _options_for(strategy)
        _configure_stream(options)
        started: float = time.monotonic()
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)
            _require_audio(info or {})
            fetched: Optional[str] = _check_playable(info)
            detail: str = f"format {info.get('format_id')} ({info.get('acodec')})"
            ok: bool = fetched is None
            if fetched is not None:
                detail += f" resolved, but ffmpeg couldn't fetch it: {fetched}"
        except yt_dlp.utils.DownloadError as exc:
            detail = str(exc).replace("ERROR: ", "")[:160]
            ok = False
        elapsed: float = time.monotonic() - started
        results.append((strategy.label, ok, elapsed, detail))
        log.info("probe %-4s %5.1fs %s: %s", "OK" if ok else "FAIL", elapsed, strategy.label, detail)
        if not ok:
            for warning in options["logger"].warnings[-6:]:
                log.info("  yt-dlp said: %s", warning[:300])
    return results
