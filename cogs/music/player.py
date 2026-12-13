"""GuildPlayer: one guild's queue, voice connection and playback loop.

Owns track resolution and streaming (utils.ytdl), failure/retry handling, idle and
alone timers and the now-playing state. Registers nothing. Depends on helpers.
"""

import asyncio
import contextlib
import logging
import shlex
import sys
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
    memory_snapshot,
    resolve_stream,
    stream_failed,
)
from cogs.music.trace import ExtractionBusy, _FfmpegStderr, _GuildLog, _ProbedSource
from cogs.music.helpers import (
    ALONE_TIMEOUT,
    DAVE_READY_TIMEOUT,
    DEFAULT_VOLUME,
    IDLE_TIMEOUT,
    INSTANT_FAILURE_SECONDS,
    MAX_QUICK_FAILURES,
    MIN_TRACK_FOR_FAILURE_CHECK,
    MusicError,
    RESOLVE_TIMEOUT,
    STALL_CHECK_SECONDS,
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
        self.log: _GuildLog = _GuildLog(log, {"guild_id": getattr(guild, "id", None)})
        self._probe: Optional[_ProbedSource] = None
        self._busy: bool = False  # set when _start gave up only because the extractor was busy
        self._watchers: Set["asyncio.Task[None]"] = set()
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
        shown: str = " ".join(before)  # for the log: the proxy URL can carry a password
        proxy_parts: List[str] = [shlex.quote(part) for part in ffmpeg_input_options()]
        if proxy_parts:
            shown += " <proxy options hidden>"
        before.extend(proxy_parts)
        before_options: str = " ".join(before)
        mode: str = "pcm" if self.cog.pcm else "opus"
        stderr = _FfmpegStderr(self, mode)  # no fileno(): discord.py pipes it through write()

        if self.cog.pcm:
            raw: discord.AudioSource = discord.FFmpegPCMAudio(
                stream.url,
                executable=executable,
                stderr=stderr,
                before_options=before_options,
                options="-vn",
            )
            probe = _ProbedSource(raw, pcm=True)
            source: discord.AudioSource = discord.PCMVolumeTransformer(probe, volume=self.volume / 100)
            volume_note: str = f"PCMVolumeTransformer={self.volume / 100:.2f}"
        else:
            # No libopus on this host: hand ffmpeg's Opus output straight to Discord and
            # apply volume as an ffmpeg filter (takes effect on the next (re)start).
            raw = discord.FFmpegOpusAudio(
                stream.url,
                executable=executable,
                stderr=stderr,
                before_options=before_options,
                options=f"-vn -af volume={self.volume / 100:.2f}",
            )
            probe = _ProbedSource(raw, pcm=False)
            source = probe
            volume_note = f"ffmpeg -af volume={self.volume / 100:.2f}"
        self._probe = probe
        self.log.info(
            "ffmpeg spawned: exe=%s mode=%s volume=%s(%d%%) host=%s position=%ss before_options=%r",
            executable,
            mode,
            volume_note,
            self.volume,
            stream.host,
            int(position),
            shown if not agent else shown.replace(shlex.quote(agent), "<ua>"),
        )
        return source

    async def _start(self, track: Track, position: float = 0.0, *, announce: bool = True) -> bool:
        """Begin playing `track`. Caller holds the lock. False means it couldn't play."""
        self._busy = False  # reflects only this call (seek never clears it otherwise)
        vc = self.voice
        if vc is None:
            self.log.warning("play: voice client isn't connected (still reconnecting?); can't start %s", track.url)
            return False
        self.log.info("play: preparing %s at %ss | %s", track.url, int(position), memory_snapshot())
        try:
            # Resolved right now (never from the queue): YouTube stream URLs expire. One
            # extraction at a time, because yt-dlp's JS runtime is the memory spike on small hosts.
            stream: StreamInfo = await self.cog.extract(self.guild.id, resolve_stream, track)
            await self._check_voice_ready(vc)
            source = self._build_source(stream, position)
        except MusicError as exc:
            self.log.error("play: %s", exc)
            await self.notify(f"❌ {exc}")
            return False
        except ExtractionError as exc:
            self.log.warning("play: skipping %s: %s", track.url, exc)
            await self.notify(f"⚠️ Skipping **{_clean_title(track.title)}** — {exc}")
            return False
        except ExtractionBusy:
            # never ran: another server's extraction held the slot. Keep the track queued.
            self.log.warning("play: extractor busy, keeping %s queued", track.url)
            self._busy = True
            await self.notify("⏳ Another song is still loading — try again in a moment.")
            return False
        except asyncio.TimeoutError:
            self.log.error("play: resolving %s timed out after %.0fs", track.url, RESOLVE_TIMEOUT)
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
            self.log.warning("play: voice connection dropped while preparing %s", track.url)
            source.cleanup()
            return False

        self._gen += 1
        generation: int = self._gen
        if vc.is_playing() or vc.is_paused():
            self.log.info("play: stopping the previous source first")
            vc.stop()
        vc.play(source, after=lambda error, g=generation, p=self._probe: self._after(g, error, p))
        self.log.info("play: vc.play() called, is_playing=%s | %s", vc.is_playing(), memory_snapshot())
        self.clock.start(position)
        log.info(
            "Playing %s (%s) in guild %s from %ss; %s",
            track.url, format_duration(track.duration), self.guild.id, int(position),
            _voice_encryption_state(vc),
        )
        self.refresh_timer()
        self._watch_audio(generation)
        if announce:
            await self.notify(embed=self.cog.now_playing_embed(self, title="▶️ Now playing"))
        return True

    # -- voice health ----------------------------------------------------- #

    def _voice_problems(self, vc: discord.VoiceClient) -> List[str]:
        """Reasons the bot could be connected yet inaudible. Only explicit True/False count."""
        problems: List[str] = []
        me = self.guild.me
        if me is None:
            return problems
        with contextlib.suppress(Exception):
            perms = vc.channel.permissions_for(me)
            if perms.connect is False:
                problems.append("missing the Connect permission")
            if perms.speak is False:
                problems.append("missing the Speak permission")
            state = me.voice
            if state is not None:
                if state.mute is True:
                    problems.append("server-muted")
                if state.suppress is True:
                    problems.append("suppressed (Stage channel: an admin must invite it to speak)")
        return problems

    async def _check_voice_ready(self, vc: discord.VoiceClient) -> None:
        """Log (and tell the channel about) anything that would make playback inaudible, and give
        voice end-to-end encryption (DAVE) a moment to finish its handshake: audio sent before
        it's ready goes out unencrypted and other clients drop it."""
        problems: List[str] = self._voice_problems(vc)
        if problems:
            self.log.warning("voice: I may be inaudible: %s", ", ".join(problems))
            await self.notify(f"🔇 I might not be heard: I'm {', '.join(problems)} in this channel.")

        conn = getattr(vc, "_connection", None)
        version = getattr(conn, "dave_protocol_version", None)
        if not isinstance(version, int):
            return
        if version == 0:
            self.log.info("voice: DAVE end-to-end encryption not active (protocol 0)")
            return
        loop = asyncio.get_running_loop()
        deadline: float = loop.time() + DAVE_READY_TIMEOUT
        # noqa below: polling discord.py's connection state, there is no event to await
        while getattr(conn, "can_encrypt", True) is False and loop.time() < deadline:  # noqa: ASYNC110
            await asyncio.sleep(0.25)
        if getattr(conn, "can_encrypt", True) is False:
            self.log.warning(
                "voice: DAVE session still not ready after %.0fs; audio may be dropped by listeners",
                DAVE_READY_TIMEOUT,
            )
        else:
            self.log.info("voice: DAVE ready (protocol %s)", version)

    def _watch_audio(self, generation: int) -> None:
        task: "asyncio.Task[None]" = asyncio.get_running_loop().create_task(self._audio_watchdog(generation))
        self._watchers.add(task)
        task.add_done_callback(self._watchers.discard)

    async def _audio_watchdog(self, generation: int) -> None:
        """A few seconds after play(), report whether ffmpeg is really delivering audio."""
        probe: Optional[_ProbedSource] = self._probe
        if probe is None:
            return
        await asyncio.sleep(STALL_CHECK_SECONDS)
        if generation != self._gen or probe is not self._probe:
            return
        vc = self.voice
        if vc is None or vc.is_paused():
            return
        if probe.frames == 0:
            self.log.error(
                "audio: ffmpeg delivered NO data %.0fs after play() (blocked, throttled or stalled "
                "stream); %s",
                STALL_CHECK_SECONDS,
                probe.summary(),
            )
            await self.notify(
                "⚠️ YouTube isn't sending any audio right now, so you'll hear nothing. "
                "An admin can check `/errors` (and `/errors music`) for why."
            )
        elif probe.pcm and probe.frames >= 50 and probe.peak == 0:
            self.log.error("audio: ffmpeg is delivering pure silence; %s", probe.summary())
        else:
            self.log.info("audio: flowing; %s | %s", probe.summary(), memory_snapshot())

    def _after(self, generation: int, error: Optional[Exception], probe: Optional[_ProbedSource] = None) -> None:
        """Runs on discord.py's player thread when a source finishes or is stopped.
        `probe` is the finishing source's own stats (self._probe may already be the next one)."""
        stats: str = probe.summary() if probe is not None else "no stats"
        if error is not None:
            # Printed straight to stderr as well, so it shows up in the Render logs whatever
            # the logging configuration is.
            print(f"[music] playback error in guild {self.guild.id}: {error!r} ({stats})", file=sys.stderr, flush=True)
            self.log.error("after(): playback error: %r (%s)", error, stats)
        else:
            self.log.info("after(): source ended without error (gen=%s, current=%s, %s)", generation, self._gen, stats)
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
            if self._busy:  # don't burn through the queue while the extractor is occupied
                self._busy = False
                self._halt()
                return False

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
