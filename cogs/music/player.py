"""GuildPlayer: one guild's queue, voice connection and playback loop.

Owns track resolution and streaming (utils.ytdl), failure/retry handling, idle and
alone timers and the now-playing state. Registers nothing. Depends on helpers.
"""

import asyncio
import logging
import shlex
import time
from typing import TYPE_CHECKING, Any, List, Optional, Set

import discord

from utils.music import (
    MusicQueue,
    PlaybackClock,
    Track,
    format_duration,
)
from utils.ytdl import (
    ExtractionError,
    StreamInfo,
    ffmpeg_executable,
    ffmpeg_input_options,
    resolve_stream,
    stream_failed,
)
from cogs.music.helpers import (
    ALONE_TIMEOUT,
    DEFAULT_VOLUME,
    IDLE_TIMEOUT,
    INSTANT_FAILURE_SECONDS,
    MAX_QUICK_FAILURES,
    MIN_TRACK_FOR_FAILURE_CHECK,
    MusicError,
    RESOLVE_TIMEOUT,
    _clean_title,
    _humans,
    _voice_encryption_state,
)

if TYPE_CHECKING:  # the cog imports this module; annotations only
    from cogs.music.cog import MusicCog

log = logging.getLogger("debt-collector.music.player")


class GuildPlayer:
    """Queue, voice state and the playback loop for one guild."""

    def __init__(self, cog: "MusicCog", guild: discord.Guild) -> None:
        self.cog: "MusicCog" = cog
        self.guild: discord.Guild = guild
        self.queue: MusicQueue = MusicQueue()
        self.clock: PlaybackClock = PlaybackClock()
        self.volume: int = DEFAULT_VOLUME
        self.text_channel: Optional[discord.abc.Messageable] = None
        self.skip_votes: Set[int] = set()
        self._gen: int = 0  # bumps on every (re)start/stop so stale callbacks are ignored
        self._quick_failures: int = 0  # consecutive tracks that died almost instantly
        self._lock: asyncio.Lock = asyncio.Lock()
        self._timer: Optional[asyncio.Task] = None
        self.last_used: float = time.monotonic()  # for the bot's idle-state janitor

    # -- state ------------------------------------------------------------ #

    @property
    def voice(self) -> Optional[discord.VoiceClient]:
        vc = self.guild.voice_client
        return vc if isinstance(vc, discord.VoiceClient) and vc.is_connected() else None

    @property
    def active(self) -> bool:
        vc = self.voice
        return bool(vc and (vc.is_playing() or vc.is_paused()))

    def listeners(self) -> List[discord.Member]:
        vc = self.voice
        return _humans(vc.channel) if vc else []

    # -- announcements ---------------------------------------------------- #

    async def notify(self, text: Optional[str] = None, embed: Optional[discord.Embed] = None) -> None:
        channel = self.text_channel
        if channel is None:
            return
        try:
            await channel.send(text, embed=embed, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as exc:
            log.debug("Couldn't announce in %s: %s", getattr(channel, "id", "?"), exc)

    # -- playback --------------------------------------------------------- #

    def _build_source(self, stream: StreamInfo, position: float) -> discord.AudioSource:
        executable: Optional[str] = ffmpeg_executable()
        if executable is None:
            raise MusicError("ffmpeg isn't installed on the host, so I can't play audio.")
        before: List[str] = [
            "-reconnect 1",
            "-reconnect_streamed 1",
            "-reconnect_delay_max 5",
        ]
        agent: Optional[str] = stream.headers.get("User-Agent")
        if agent:
            before.append(f"-user_agent {shlex.quote(agent)}")
        if position >= 1:
            before.append(f"-ss {int(position)}")
        before.extend(shlex.quote(part) for part in ffmpeg_input_options())
        before_options: str = " ".join(before)

        if self.cog.pcm:
            raw = discord.FFmpegPCMAudio(
                stream.url, executable=executable, before_options=before_options, options="-vn"
            )
            return discord.PCMVolumeTransformer(raw, volume=self.volume / 100)
        # No libopus on this host: hand ffmpeg's Opus output straight to Discord and
        # apply volume as an ffmpeg filter (takes effect on the next (re)start).
        return discord.FFmpegOpusAudio(
            stream.url,
            executable=executable,
            before_options=before_options,
            options=f"-vn -af volume={self.volume / 100:.2f}",
        )

    async def _start(self, track: Track, position: float = 0.0, *, announce: bool = True) -> bool:
        """Begin playing `track`. Caller holds the lock. False means it couldn't play."""
        vc = self.voice
        if vc is None:
            return False
        try:
            stream: StreamInfo = await asyncio.wait_for(
                asyncio.to_thread(resolve_stream, track), RESOLVE_TIMEOUT
            )
            source = self._build_source(stream, position)
        except MusicError as exc:
            await self.notify(f"❌ {exc}")
            return False
        except ExtractionError as exc:
            await self.notify(f"⚠️ Skipping **{_clean_title(track.title)}** — {exc}")
            return False
        except asyncio.TimeoutError:
            await self.notify(f"⚠️ Skipping **{_clean_title(track.title)}** — YouTube took too long to respond.")
            return False
        except Exception as exc:
            log.exception("Unexpected failure preparing %s", track.url)
            self.cog.record_error("music:prepare", exc, self.guild)
            await self.notify(f"⚠️ Skipping **{_clean_title(track.title)}** — something went wrong loading it.")
            return False

        if stream.duration and not track.duration and not stream.is_live:
            track.duration = stream.duration
        if stream.thumbnail and not track.thumbnail:
            track.thumbnail = stream.thumbnail

        vc = self.voice  # may have dropped while we were resolving
        if vc is None:
            return False

        self._gen += 1
        generation: int = self._gen
        if vc.is_playing() or vc.is_paused():
            vc.stop()
        vc.play(source, after=lambda error, g=generation: self._after(g, error))
        self.clock.start(position)
        log.info(
            "Playing %s (%s) in guild %s from %ss; %s",
            track.url, format_duration(track.duration), self.guild.id, int(position),
            _voice_encryption_state(vc),
        )
        self.refresh_timer()
        if announce:
            await self.notify(embed=self.cog.now_playing_embed(self, title="▶️ Now playing"))
        return True

    def _after(self, generation: int, error: Optional[Exception]) -> None:
        """Runs on discord.py's player thread when a source finishes or is stopped."""
        future = asyncio.run_coroutine_threadsafe(self._on_end(generation, error), self.cog.bot.loop)
        future.add_done_callback(self._log_future)

    @staticmethod
    def _log_future(future: Any) -> None:
        if not future.cancelled() and future.exception() is not None:
            log.error("Music end-of-track handler failed: %r", future.exception())

    async def _on_end(self, generation: int, error: Optional[Exception]) -> None:
        if generation != self._gen:
            return  # we stopped or replaced this source ourselves
        track: Optional[Track] = self.queue.current
        if track is not None:
            played: float = self.clock.position()
            log.info(
                "Stream ended for %s after %s of %s%s",
                track.url, format_duration(played), format_duration(track.duration),
                f" (error: {error})" if error else "",
            )
        if error is not None:
            log.warning("Playback error in guild %s: %s", self.guild.id, error)
            self.cog.record_error("music:playback", error, self.guild)
        async with self._lock:
            if generation != self._gen:
                return
            if await self._died_instantly():
                return
            await self._advance(skipped=False, announce=True)

    async def _died_instantly(self) -> bool:
        """Detect a broken ffmpeg/stream: a long track that ends within seconds.

        Without this, a host problem would silently chew through the whole queue.
        The first time a track dies like this, it's restarted once through other YouTube
        clients, since YouTube sometimes refuses a stream it has just handed out.
        Returns True when it dealt with the end itself (restarted the track or halted
        the queue). Caller holds the lock.
        """
        track: Optional[Track] = self.queue.current
        if (
            track is None
            or track.is_live
            or not track.duration
            or track.duration < MIN_TRACK_FOR_FAILURE_CHECK
            or self.clock.position() >= INSTANT_FAILURE_SECONDS
        ):
            self._quick_failures = 0
            return False
        if track.stream_retries < 1:
            track.stream_retries += 1
            stream_failed()
            log.warning("Retrying %s after its stream died at once", track.url)
            if await self._start(track, announce=False):
                return True
            self._quick_failures += 1  # _start has already said why it couldn't play
        else:
            self._quick_failures += 1
            await self.notify(
                f"⚠️ **{_clean_title(track.title)}** stopped right after it started "
                "(a stream or ffmpeg problem on my end)."
            )
        if self._quick_failures < MAX_QUICK_FAILURES:
            return False
        self._quick_failures = 0
        self.queue.stop()
        self._halt()
        await self.notify("⏹️ Three tracks in a row failed to play, so I stopped the queue.")
        return True

    async def _advance(self, *, skipped: bool, announce: bool) -> bool:
        """Move to the next playable track. Caller holds the lock."""
        while True:
            track: Optional[Track] = self.queue.advance(skipped=skipped)
            skipped = True  # after a failure never loop the broken track
            if track is None:
                self._halt()
                if announce:
                    await self.notify("⏹️ Queue finished.")
                return False
            self.skip_votes.clear()
            if await self._start(track, announce=announce):
                return True

    def _halt(self) -> None:
        self._gen += 1
        vc = self.voice
        if vc is not None and (vc.is_playing() or vc.is_paused()):
            vc.stop()
        self.clock.reset()
        self.refresh_timer()

    async def ensure_playing(self, *, announce: bool = False) -> bool:
        """Start the queue if nothing is playing. True when this call started it."""
        async with self._lock:
            if self.active:
                return False
            return await self._advance(skipped=False, announce=announce)

    async def skip(self) -> None:
        async with self._lock:
            await self._advance(skipped=True, announce=True)

    async def skip_to(self, position: int) -> Track:
        async with self._lock:
            track: Track = self.queue.jump(position)
            await self._advance(skipped=True, announce=True)
            return track

    async def stop(self) -> None:
        async with self._lock:
            self.queue.stop()
            self._halt()

    async def seek(self, seconds: float) -> bool:
        async with self._lock:
            current: Optional[Track] = self.queue.current
            if current is None:
                return False
            was_paused: bool = self.clock.paused
            started: bool = await self._start(current, seconds, announce=False)
            if started and was_paused and self.voice is not None:
                self.voice.pause()
                self.clock.pause()
            return started

    def pause(self) -> None:
        vc = self.voice
        if vc is not None:
            vc.pause()
            self.clock.pause()

    def resume(self) -> None:
        vc = self.voice
        if vc is not None:
            vc.resume()
            self.clock.resume()

    async def set_volume(self, percent: int) -> None:
        self.volume = percent
        vc = self.voice
        if vc is None or vc.source is None:
            return
        if isinstance(vc.source, discord.PCMVolumeTransformer):
            vc.source.volume = percent / 100
        elif self.queue.current is not None:
            await self.seek(self.clock.position())  # re-apply the ffmpeg filter

    # -- idle / alone timers ---------------------------------------------- #

    def refresh_timer(self) -> None:
        """Arm or cancel the auto-leave timer based on what's happening right now."""
        self._cancel_timer()
        vc = self.voice
        if vc is None:
            return
        if not _humans(vc.channel):
            self._arm(ALONE_TIMEOUT, "alone")
        elif not self.active:
            self._arm(IDLE_TIMEOUT, "idle")

    def _arm(self, delay: float, reason: str) -> None:
        self._timer = asyncio.get_running_loop().create_task(self._leave_after(delay, reason))

    def _cancel_timer(self) -> None:
        timer, self._timer = self._timer, None
        if timer is None:
            return
        try:
            running = asyncio.current_task()
        except RuntimeError:  # no running loop: nothing can be waiting on it
            running = None
        if timer is not running:
            timer.cancel()

    async def _leave_after(self, delay: float, reason: str) -> None:
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            return
        vc = self.voice
        if vc is None:
            return
        still_alone: bool = not _humans(vc.channel)
        still_idle: bool = not self.active
        if (reason == "alone" and still_alone) or (reason == "idle" and still_idle):
            message = (
                "👋 Everyone left, so I did too."
                if reason == "alone"
                else "👋 Nothing left to play — leaving the voice channel."
            )
            await self.notify(message)
            await self.cog.destroy_player(self.guild, disconnect=True)

    def shutdown(self) -> None:
        """Stop everything synchronously (used when the voice connection is gone)."""
        self._cancel_timer()
        self._gen += 1
        self.queue.stop()
        self.clock.reset()
        vc = self.guild.voice_client
        if vc is not None and (vc.is_playing() or vc.is_paused()):  # type: ignore[union-attr]
            vc.stop()  # type: ignore[union-attr]
