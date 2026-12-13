"""Result types and error text for YouTube extraction.

Owns MAX_PLAYLIST_ITEMS, ExtractionError, StreamInfo, ResolvedQuery, friendly_error
(yt-dlp message -> user text) and _entry_to_track. Registers nothing. Depends on
utils.music and options (the cookie hint in friendly_error).
"""

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from utils.music import (
    Track,
    is_valid_video_id,
    video_url,
)
from utils.ytdl.options import _cookie_file


MAX_PLAYLIST_ITEMS: int = int(os.getenv("MUSIC_MAX_PLAYLIST", "50"))

_UNAVAILABLE_TITLES = ("[private video]", "[deleted video]")


class ExtractionError(Exception):
    """A problem the user can be told about verbatim."""


@dataclass
class StreamInfo:
    url: str
    headers: Dict[str, str] = field(default_factory=dict)
    duration: Optional[int] = None
    is_live: bool = False
    thumbnail: Optional[str] = None
    title: Optional[str] = None
    host: Optional[str] = None  # for logs only; the full URL carries signed tokens


@dataclass
class ResolvedQuery:
    tracks: List[Track]
    playlist_title: Optional[str] = None


def friendly_error(message: str) -> str:
    """Turn yt-dlp's raw error text into something a Discord user can act on."""
    text: str = (message or "").lower()
    if "confirm your age" in text or "age-restricted" in text or "age restricted" in text:
        return "That video is age-restricted and can't be played without a logged-in account."
    if "not a bot" in text or "sign in to confirm" in text:
        configured: str = os.getenv("YTDL_COOKIES_FILE", "").strip()
        if configured and _cookie_file() is None:
            return (
                "YouTube is blocking this server's IP with a bot check, and the cookies file "
                f"in `YTDL_COOKIES_FILE` (`{configured}`) doesn't exist. Check the path "
                "(on Render it's `/etc/secrets/<file name>`, starting with `/`)."
            )
        if configured:
            return (
                "YouTube is blocking this server's IP with a bot check and didn't accept "
                "the cookies. Export fresh cookies, or route YouTube through a proxy (`YTDL_PROXY`)."
            )
        return (
            "YouTube is blocking this server's IP with a bot check. "
            "The bot owner can route YouTube through a proxy (`YTDL_PROXY`) "
            "or supply cookies (`YTDL_COOKIES_FILE`)."
        )
    if "private video" in text:
        return "That video is private."
    if "members-only" in text or "members only" in text or "join this channel" in text:
        return "That video is for channel members only."
    if (
        "not available in your country" in text
        or "available in your country" in text
        or "blocked it in your country" in text
    ):
        return "That video is region-locked and isn't available where the bot connects from."
    if "copyright" in text:
        return "That video was blocked for copyright reasons."
    if "video unavailable" in text or "this video is not available" in text:
        return "That video is unavailable."
    if "live event will begin" in text or "premieres in" in text:
        return "That live stream or premiere hasn't started yet."
    if "requested format is not available" in text or "only images are available" in text:
        return (
            "YouTube gave me no playable audio for that from any of the clients I tried. "
            "If this happens for every video, the bot owner should check the logs."
        )
    if "http error 403" in text:
        return "YouTube refused the request (HTTP 403). Try again in a moment."
    if "unable to download" in text or "timed out" in text or "connection" in text:
        return "I couldn't reach YouTube just now. Try again in a moment."
    return "I couldn't load that from YouTube."


def _entry_to_track(
    entry: Dict[str, Any], requester_id: int, requester_name: str
) -> Optional[Track]:
    video_id: Optional[str] = entry.get("id")
    if not video_id or not is_valid_video_id(str(video_id)):
        return None
    title: str = str(entry.get("title") or "Unknown title")
    if title.lower() in _UNAVAILABLE_TITLES:
        return None
    duration = entry.get("duration")
    is_live: bool = bool(entry.get("is_live")) or entry.get("live_status") == "is_live"
    thumbnail: Optional[str] = entry.get("thumbnail")
    if not thumbnail and entry.get("thumbnails"):
        thumbnail = entry["thumbnails"][-1].get("url")
    return Track(
        title=title,
        url=video_url(str(video_id)),
        duration=None if is_live or duration is None else int(duration),
        requester_id=requester_id,
        requester_name=requester_name,
        thumbnail=thumbnail,
        uploader=entry.get("uploader") or entry.get("channel"),
        is_live=is_live,
    )
