"""Music diagnostics plumbing: the in-memory log behind `/errors music`, per-guild log
tagging, the ffmpeg stderr sink and the audio probe.

Owns _GuildLog, MusicTrace, _FfmpegStderr, ExtractionBusy and _ProbedSource. Registers
nothing. Depends on utils.ytdl (LOG_GUILD) only; player/cog types are annotations.
"""

import asyncio
import contextlib
import logging
import sys
import time
from collections import deque
from typing import TYPE_CHECKING, Any, Deque, Dict, List, Optional, Tuple

import discord

from utils.ytdl import LOG_GUILD

if TYPE_CHECKING:  # annotations only
    from cogs.music.cog import MusicCog
    from cogs.music.player import GuildPlayer


class _GuildLog(logging.LoggerAdapter):
    """Tags every line with the guild id (shown in /errors music, filtered per server)."""

    def process(self, msg: Any, kwargs: Any) -> Tuple[Any, Any]:
        extra: Dict[str, Any] = dict(self.extra or {})
        extra.update(kwargs.get("extra") or {})
        kwargs["extra"] = extra
        return f"[g:{extra.get('guild_id')}] {msg}", kwargs


class MusicTrace(logging.Handler):
    """Keeps the recent music log in memory for `/errors music`. Warnings are also mirrored into
    the regular /errors list (errors already get there through the bot-wide log handler)."""

    def __init__(self, cog: "MusicCog") -> None:
        super().__init__(level=logging.INFO)
        self.cog: "MusicCog" = cog
        self.lines: Deque[Tuple[float, str, Optional[int], str]] = deque(maxlen=250)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message: str = record.getMessage()
            guild_id: Optional[int] = getattr(record, "guild_id", None)
            if guild_id is None:
                guild_id = LOG_GUILD.get()  # resolver/yt-dlp lines: the guild the lookup ran for
            self.lines.append((record.created, record.levelname, guild_id, message))
            if record.levelno == logging.WARNING and not getattr(record, "no_feed", False):
                self.cog.record_threadsafe("music:warning", message, guild_id)
        except Exception:  # a logging handler must never raise
            pass

    def tail(self, limit: int, guild_id: Optional[int] = None, everything: bool = False) -> List[str]:
        """Newest-last lines. Without `everything`, other servers' lines are left out."""
        # emit() runs on other threads (ffmpeg, yt-dlp); iterating a deque that is being appended
        # to raises RuntimeError, so take a snapshot under the handler lock first.
        self.acquire()
        try:
            snapshot = list(self.lines)
        finally:
            self.release()
        picked: List[str] = []
        for created, level, line_guild, message in snapshot:
            if not everything and line_guild is not None and line_guild != guild_id:
                continue
            stamp: str = time.strftime("%H:%M:%S", time.gmtime(created))
            picked.append(f"{stamp} {level[:4]} {message}")
        return picked[-limit:]


class _FfmpegStderr:
    """Sink for ffmpeg's stderr. It has no fileno(), so discord.py pipes ffmpeg's stderr into
    write(); every line then goes to the real stderr (Render logs), the music log and /errors."""

    MAX_RECORDED: int = 8  # per track, so a noisy ffmpeg can't flood /errors

    def __init__(self, player: "GuildPlayer", label: str) -> None:
        self._player: "GuildPlayer" = player
        self._label: str = label
        self._partial: str = ""
        self._recorded: int = 0

    def write(self, data: bytes) -> int:
        if not data:
            time.sleep(0.05)  # discord.py's reader keeps calling this at EOF; don't spin the CPU
            return 0
        text: str = self._partial + data.decode("utf-8", errors="replace")
        chunks: List[str] = text.replace("\r", "\n").split("\n")
        self._partial = chunks.pop()
        for line in chunks:
            self._emit(line.strip())
        return len(data)

    def _emit(self, line: str) -> None:
        if not line:
            return
        with contextlib.suppress(Exception):
            sys.stderr.write(f"[ffmpeg {self._label}] {line}\n")
            sys.stderr.flush()
        self._player.log.warning("ffmpeg: %s", line[:300], extra={"no_feed": True})
        if self._recorded < self.MAX_RECORDED:
            self._recorded += 1
            self._player.cog.record_threadsafe("music:ffmpeg", line[:300], self._player.guild.id)

    def flush(self) -> None:
        pass


class ExtractionBusy(asyncio.TimeoutError):
    """The extraction slot never freed up, so nothing was attempted (the track isn't broken)."""


class _ProbedSource(discord.AudioSource):
    """Wraps an audio source and counts what ffmpeg really delivers: frames, time to the first
    frame and (PCM only) peak amplitude. That tells "ffmpeg is silent" from "stalled stream"
    from "audio is fine but nobody can hear it"."""

    PEAK_FRAMES: int = 250  # measure the first ~5 s of 20 ms frames

    def __init__(self, inner: discord.AudioSource, *, pcm: bool) -> None:
        self.inner: discord.AudioSource = inner
        self.pcm: bool = pcm
        self.created: float = time.monotonic()
        self.first_frame_at: Optional[float] = None
        self.frames: int = 0
        self.peak: int = 0

    def read(self) -> bytes:
        data: bytes = self.inner.read()
        if not data:
            # discord.py's player looks for the ffmpeg failure on the source it was given
            error = getattr(self.inner, "_current_error", None)
            if error is not None:
                self._current_error = error
        if data:
            self.frames += 1
            if self.first_frame_at is None:
                self.first_frame_at = time.monotonic()
            if self.pcm and self.frames <= self.PEAK_FRAMES:
                samples = memoryview(data[: len(data) // 2 * 2]).cast("h")
                if len(samples):
                    self.peak = max(self.peak, max(samples), -min(samples))
        return data

    def is_opus(self) -> bool:
        return self.inner.is_opus()

    def cleanup(self) -> None:
        self.inner.cleanup()

    def summary(self) -> str:
        first = "never" if self.first_frame_at is None else f"{self.first_frame_at - self.created:.1f}s"
        peak = f" peak={self.peak}" if self.pcm else ""
        return f"frames={self.frames} first_frame={first}{peak}"
