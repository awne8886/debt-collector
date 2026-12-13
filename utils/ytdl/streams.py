"""Stateless checks on a resolved video: its stream URL, audio, format and
whether ffmpeg can actually play it (_check_playable). Registers nothing.
Depends on options.
"""

from typing import Any, Dict, List, Optional

from utils.ytdl.options import ffmpeg_executable, ffmpeg_input_options


def _stream_url(info: Dict[str, Any]) -> Optional[str]:
    url: Optional[str] = info.get("url")
    if url:
        return url
    formats = [f for f in (info.get("requested_formats") or []) if f.get("url")]
    return formats[0]["url"] if formats else None


def _require_audio(info: Dict[str, Any]) -> None:
    if not _stream_url(info):
        import yt_dlp

        raise yt_dlp.utils.DownloadError("ERROR: Requested format is not available")


def _configure_stream(options: Dict[str, Any]) -> None:
    # Audio-only first; failing that, the smallest file that has audio (format 18 and
    # HLS streams are what PO-token-less clients often still return).
    options["format"] = "bestaudio/best[acodec!=none]/best"


def _check_playable(info: Dict[str, Any], seconds: int = 3) -> Optional[str]:
    """Decode the first seconds of a resolved stream the way playback does. None means it played."""
    import subprocess

    executable: Optional[str] = ffmpeg_executable()
    if executable is None:
        return "ffmpeg not found"
    command: List[str] = [
        executable, "-v", "error", "-nostdin",
        "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5",
    ]
    agent: Optional[str] = (info.get("http_headers") or {}).get("User-Agent")
    if agent:
        command += ["-user_agent", agent]
    command += ffmpeg_input_options()
    command += ["-i", _stream_url(info) or "", "-t", str(seconds), "-vn",
                "-f", "s16le", "-ar", "48000", "-ac", "2", "-"]
    try:
        done = subprocess.run(command, capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        return "timed out"
    needed: int = 48000 * 2 * 2 * seconds // 2  # at least half of the requested audio
    if len(done.stdout) >= needed:
        return None
    error: str = done.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["no audio"]
    return error[0][-160:]
