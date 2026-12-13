"""MusicCog: player bookkeeping, voice connection, WARP memory and setup().

Owns the cog's plumbing (players, connect/guard/permission helpers, _play,
now-playing embed, cog_load/cog_unload YouTube warm-up) and the extension's
`setup`. Its commands come from cog_commands.MusicCommands.
"""

import asyncio
import contextlib
import logging
import os
import time
from typing import Any, AsyncIterator, Dict, List, Optional

import discord
from discord.ext import commands

from utils.music import (
    InvalidQuery,
    ParsedQuery,
    QueueFull,
    Track,
    format_duration,
    parse_query,
    progress_bar,
)
from utils.ytdl import (
    LOG_GUILD,
    ExtractionError,
    environment_report,
    ffmpeg_executable,
    resolve_tracks,
    set_route_hooks,
    start_warp_early,
    warm_up,
)
from utils import warp
from cogs.music.helpers import (
    CONNECT_TIMEOUT,
    MAX_TRACK_SECONDS,
    MUSIC_COLOR,
    MusicError,
    RESOLVE_TIMEOUT,
    VoiceChannel,
    WARP_ACCOUNT_KEY,
    WARP_HINT_KEY,
    _check_davey,
    _clean_title,
    _humans,
    _is_superuser,
    _track_link,
    opus_available,
    warp_hint_is_fresh,
)
from cogs.music.player import GuildPlayer
from cogs.music.trace import ExtractionBusy, MusicTrace  # noqa: F401  (ExtractionBusy re-exported)
from cogs.music.cog_commands import MusicCommands

log = logging.getLogger("debt-collector.music.cog")
# Parent of every music logger (player, cog, ytdl.*): the MusicTrace handler sits here.
music_log = logging.getLogger("debt-collector.music")


class MusicCog(MusicCommands, commands.Cog, name="Music"):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot: commands.Bot = bot
        self.players: Dict[int, GuildPlayer] = {}
        # One yt-dlp extraction at a time: each spins up a JS runtime (Deno), which together with
        # ffmpeg is what could push a 512 MB Render instance over its memory limit.
        self.extract_lock: asyncio.Lock = asyncio.Lock()
        self.trace: MusicTrace = MusicTrace(self)
        music_log.addHandler(self.trace)  # feeds `/errors music`
        if music_log.level == logging.NOTSET or music_log.level > logging.INFO:
            music_log.setLevel(logging.INFO)  # the play path logs at INFO; make sure it isn't filtered out
        self.pcm: bool = opus_available()
        if not self.pcm:
            log.warning(
                "libopus not found - using ffmpeg's Opus output; volume changes will "
                "restart the current track."
            )
        if ffmpeg_executable() is None:
            log.warning("ffmpeg not found - music commands will report that they can't play.")
        _check_davey()
        self._warm_up_task: Optional["asyncio.Task[Any]"] = None
        self._warp_hint_saved: bool = False
        # The bot's settings manager, for remembering WARP across restarts. utils/
        # never imports main, so it gets plain callbacks instead.
        meta: Any = getattr(bot, "settings", None)
        self._meta: Any = (
            meta if callable(getattr(meta, "get_meta", None)) and callable(getattr(meta, "set_meta", None)) else None
        )
        if self._meta is not None:
            warp.set_account_store(self._load_warp_account, self._save_warp_account)
            set_route_hooks(
                warp_needed=self._remember_warp_needed,
                direct_success=self._forget_warp_needed,
            )

    # -- WARP memory (all called from worker threads) ----------------------- #

    def _load_warp_account(self) -> Optional[Dict[str, Any]]:
        return self._meta.get_meta(WARP_ACCOUNT_KEY)

    def _save_warp_account(self, account: Optional[Dict[str, Any]]) -> None:
        self._meta.set_meta(WARP_ACCOUNT_KEY, account)

    def _remember_warp_needed(self) -> None:
        self._meta.set_meta(WARP_HINT_KEY, {"since": int(time.time())})
        self._warp_hint_saved = True

    def _forget_warp_needed(self) -> None:
        if not self._warp_hint_saved:
            return
        self._meta.set_meta(WARP_HINT_KEY, None)
        self._warp_hint_saved = False
        log.info("YouTube answered this host directly; forgot that it needed WARP")

    def boot_youtube(self, warm: bool) -> None:
        """Before the first YouTube attempt: start WARP if this host needed it in the
        last week (skips ~30 s of refused direct attempts), then warm up."""
        if self._meta is not None and warp.mode() == "auto" and warp.available():
            record: Any = self._meta.get_meta(WARP_HINT_KEY)
            if record:
                self._warp_hint_saved = True  # a direct success will clear it
            if warp_hint_is_fresh(record, time.time()):
                log.info("YouTube refused this host in the last 7 days; starting Cloudflare WARP first")
                if not start_warp_early():
                    log.warning("WARP didn't start early; trying YouTube directly as usual")
        if warm:
            warm_up()

    async def cog_load(self) -> None:
        """Log the facts that decide whether audio can work (shows in Render logs and /errors music)."""
        log.info("music: libopus loaded=%s -> %s path", self.pcm, "PCM" if self.pcm else "Opus passthrough")
        for level, line in await asyncio.to_thread(environment_report):
            log.log(level, "music env: %s", line)
        # Find a YouTube client group that works from this host before anyone asks,
        # so the first /play doesn't wait through the failing ones.
        warm: bool = os.getenv("MUSIC_WARMUP", "1").strip().lower() not in ("0", "false", "off", "no")
        if warm or self._meta is not None:
            self._warm_up_task = asyncio.create_task(asyncio.to_thread(self.boot_youtube, warm))

    async def cog_unload(self) -> None:
        music_log.removeHandler(self.trace)
        if self._warm_up_task is not None:
            self._warm_up_task.cancel()
        if self._meta is not None:
            set_route_hooks()
            warp.set_account_store(None, None)
        for guild_id in list(self.players):
            guild = self.bot.get_guild(guild_id)
            if guild is not None:
                await self.destroy_player(guild, disconnect=True)

    # -- plumbing --------------------------------------------------------- #

    def record_error(self, where: str, error: Any, guild: Optional[discord.Guild]) -> None:
        recorder = getattr(self.bot, "log_error", None)
        if recorder is None:
            return
        with contextlib.suppress(Exception):
            recorder(where, error, guild=guild)

    async def extract(self, guild_id: Optional[int], func: Any, *args: Any) -> Any:
        """Run a blocking yt-dlp call in a worker thread, one at a time.

        The lock is released when the *worker* finishes, not when the caller gives up: a timeout
        abandons the wait (asyncio.TimeoutError) but the thread keeps running, and letting the
        next extraction start meanwhile would break the one-at-a-time memory guarantee.

        One RESOLVE_TIMEOUT deadline covers waiting for the lock *and* the extraction itself, so a
        stuck worker can't leave other servers (or this server's skip/stop) waiting forever."""
        LOG_GUILD.set(guild_id)  # tags the worker's log lines with this server
        loop = asyncio.get_running_loop()
        deadline: float = loop.time() + RESOLVE_TIMEOUT
        if self.extract_lock.locked():
            log.info("extract: waiting for another extraction to finish")
        try:
            await asyncio.wait_for(self.extract_lock.acquire(), RESOLVE_TIMEOUT)
        except asyncio.TimeoutError:
            log.warning("extract: gave up waiting %.0fs for another extraction to finish", RESOLVE_TIMEOUT)
            raise ExtractionBusy() from None
        remaining: float = deadline - loop.time()
        if remaining <= 0:  # the wait used the whole budget; don't start work nobody is waiting for
            self.extract_lock.release()
            raise ExtractionBusy()
        try:
            worker: "asyncio.Future[Any]" = asyncio.ensure_future(asyncio.to_thread(func, *args))
        except BaseException:
            self.extract_lock.release()
            raise

        def _finished(done: "asyncio.Future[Any]") -> None:
            self.extract_lock.release()
            if not done.cancelled():
                done.exception()  # mark retrieved: a caller that timed out never awaits it

        worker.add_done_callback(_finished)
        return await asyncio.wait_for(asyncio.shield(worker), remaining)

    def record_threadsafe(self, where: str, message: str, guild_id: Optional[int]) -> None:
        """Feed /errors from any thread (ffmpeg's stderr reader, yt-dlp worker, logging)."""

        def _record() -> None:
            guild = self.bot.get_guild(guild_id) if guild_id else None
            self.record_error(where, message, guild)

        try:
            self.bot.loop.call_soon_threadsafe(_record)
        except Exception:  # loop closed or not running (shutdown): nothing useful left to do
            pass

    def get_player(self, guild: discord.Guild) -> GuildPlayer:
        player = self.players.get(guild.id)
        if player is None:
            player = GuildPlayer(self, guild)
            self.players[guild.id] = player
        player.last_used = time.monotonic()
        return player

    async def prune_idle_players(self, idle_seconds: float) -> int:
        """Drop players with no voice connection that nobody has used for a while.

        A player normally goes away when the bot leaves voice; this catches ones left
        behind by a connect that failed half-way. Players whose lock is held are kept.
        """
        now = time.monotonic()
        stale = [
            guild_id
            for guild_id, player in self.players.items()
            if player.voice is None
            and not player._lock.locked()
            and now - player.last_used > idle_seconds
        ]
        for guild_id in stale:
            player = self.players.pop(guild_id, None)
            if player is not None:
                player.shutdown()
        return len(stale)

    async def destroy_player(self, guild: discord.Guild, *, disconnect: bool) -> None:
        player = self.players.pop(guild.id, None)
        if player is not None:
            player.shutdown()
        vc = guild.voice_client
        if disconnect and vc is not None:
            with contextlib.suppress(Exception):
                await vc.disconnect(force=True)

    @contextlib.asynccontextmanager
    async def _guard(self, ctx: commands.Context) -> AsyncIterator[None]:
        """Show MusicError messages privately instead of treating them as crashes."""
        try:
            yield
        except MusicError as exc:
            await ctx.send(f"❌ {exc}", ephemeral=True)

    @staticmethod
    def _can_force(member: discord.Member, player: GuildPlayer) -> bool:
        """Bypass votes: staff, or the only person listening."""
        if _is_superuser(member):
            return True
        perms = member.guild_permissions
        if perms.administrator or perms.manage_channels or perms.move_members:
            return True
        humans = player.listeners()
        return len(humans) <= 1 and member in humans

    # -- voice requirements ----------------------------------------------- #

    @staticmethod
    def _user_channel(ctx: commands.Context) -> VoiceChannel:
        voice = getattr(ctx.author, "voice", None)
        if voice is None or voice.channel is None:
            raise MusicError("Join a voice channel first.")
        return voice.channel

    async def _connect(self, ctx: commands.Context) -> GuildPlayer:
        """Make sure the bot is in the caller's voice channel and return its player."""
        if not discord.voice_client.has_nacl:
            raise MusicError("Voice support (PyNaCl) isn't installed on the host.")
        if ffmpeg_executable() is None:
            raise MusicError("ffmpeg isn't installed on the host, so I can't play audio.")

        channel: VoiceChannel = self._user_channel(ctx)
        guild: discord.Guild = ctx.guild
        player: GuildPlayer = self.get_player(guild)
        vc = player.voice

        if vc is not None:
            if vc.channel.id != channel.id:
                if player.active and _humans(vc.channel):
                    raise MusicError(
                        f"I'm already playing in {vc.channel.mention}. Join it to queue songs."
                    )
                await vc.move_to(channel)
        else:
            perms = channel.permissions_for(guild.me)
            if not perms.connect or not perms.speak:
                raise MusicError(f"I need **Connect** and **Speak** in {channel.mention}.")
            limit = getattr(channel, "user_limit", 0)
            if limit and len(channel.members) >= limit and not perms.move_members:
                raise MusicError(f"{channel.mention} is full.")
            stale = guild.voice_client
            if stale is not None:  # half-dead connection left behind
                with contextlib.suppress(Exception):
                    await stale.disconnect(force=True)
            try:
                await channel.connect(self_deaf=True, timeout=CONNECT_TIMEOUT)
            except asyncio.TimeoutError:
                raise MusicError("I couldn't connect to that voice channel in time.") from None
            except discord.ClientException as exc:
                raise MusicError(f"I couldn't join voice: {exc}") from None
            if isinstance(channel, discord.StageChannel):
                with contextlib.suppress(discord.HTTPException):
                    await guild.me.edit(suppress=False)

        player.text_channel = ctx.channel
        player.refresh_timer()
        return player

    def _control(self, ctx: commands.Context, *, need_track: bool = False) -> GuildPlayer:
        """The player for a user who must be in the bot's voice channel."""
        player = self.players.get(ctx.guild.id)
        vc = player.voice if player else None
        if player is None or vc is None:
            raise MusicError("I'm not in a voice channel — start with `/play`.")
        channel: VoiceChannel = self._user_channel(ctx)
        if channel.id != vc.channel.id:
            raise MusicError(f"Join {vc.channel.mention} to control the music.")
        if need_track and player.queue.current is None:
            raise MusicError("Nothing is playing right now.")
        player.text_channel = ctx.channel
        return player

    def _require_force(self, ctx: commands.Context, player: GuildPlayer, what: str) -> None:
        if not self._can_force(ctx.author, player):
            raise MusicError(
                f"Only staff (Manage Channels) or the only listener can {what}. "
                "Try `/skip` to vote instead."
            )

    # -- embeds ----------------------------------------------------------- #

    def now_playing_embed(self, player: GuildPlayer, *, title: str = "🎶 Now playing") -> discord.Embed:
        track: Optional[Track] = player.queue.current
        embed = discord.Embed(title=title, color=MUSIC_COLOR)
        if track is None:
            embed.description = "Nothing is playing."
            return embed
        position: float = player.clock.position()
        if track.duration:
            position = min(position, track.duration)
        embed.description = (
            f"**{_track_link(track, 80)}**\n"
            f"{progress_bar(position, track.duration)}\n"
            f"`{format_duration(position)} / {format_duration(track.duration)}`"
            if not track.is_live
            else f"**{_track_link(track, 80)}**\n🔴 LIVE"
        )
        embed.add_field(name="Requested by", value=discord.utils.escape_markdown(track.requester_name))
        embed.add_field(name="Volume", value=f"{player.volume}%")
        embed.add_field(name="Loop", value=player.queue.loop.value.title())
        if track.thumbnail:
            embed.set_thumbnail(url=track.thumbnail)
        waiting: int = len(player.queue)
        if waiting:
            embed.set_footer(text=f"{waiting} more in the queue")
        return embed

    # -- play / join / leave ---------------------------------------------- #

    async def _play(self, ctx: commands.Context, query: str, *, front: bool) -> None:
        try:
            parsed: ParsedQuery = parse_query(query)
        except InvalidQuery as exc:
            raise MusicError(str(exc)) from None
        player: GuildPlayer = await self._connect(ctx)
        if len(player.queue) >= player.queue.max_size and not front:
            raise MusicError(f"The queue is full ({player.queue.max_size} tracks).")

        player.log.info("command: play query=%.80r front=%s user=%s", query, front, ctx.author.id)
        async with ctx.typing():
            try:
                resolved = await self.extract(
                    ctx.guild.id, resolve_tracks, parsed, ctx.author.id, ctx.author.display_name
                )
            except ExtractionError as exc:
                player.log.warning("command: lookup failed: %s", exc)
                raise MusicError(str(exc)) from None
            except asyncio.TimeoutError:
                player.log.error("command: lookup timed out after %.0fs", RESOLVE_TIMEOUT)
                raise MusicError("YouTube took too long to respond. Try again in a moment.") from None
            except Exception as exc:
                log.exception("resolve_tracks failed for %r", query)
                self.record_error("music:resolve", exc, ctx.guild)
                raise MusicError("Something went wrong looking that up.") from None

        tracks: List[Track] = [
            t for t in resolved.tracks if t.duration is None or t.duration <= MAX_TRACK_SECONDS
        ]
        too_long: int = len(resolved.tracks) - len(tracks)
        if not tracks:
            raise MusicError(
                f"That's longer than the {format_duration(MAX_TRACK_SECONDS)} limit."
            )

        before: int = len(player.queue)
        try:
            added: int = player.queue.add_many(tracks, front=front)
        except QueueFull:
            added = 0
        if added == 0:
            raise MusicError(f"The queue is full ({player.queue.max_size} tracks).")

        started: bool = await player.ensure_playing(announce=False)
        notes: List[str] = []
        if too_long:
            notes.append(f"{too_long} skipped for length")
        if added < len(tracks):
            notes.append(f"{len(tracks) - added} didn't fit in the queue")
        footer: str = " · ".join(notes)

        if started:
            embed = self.now_playing_embed(player, title="▶️ Now playing")
            if added > 1:
                embed.add_field(
                    name="Playlist",
                    value=f"Queued **{added - 1}** more from {_clean_title(resolved.playlist_title or 'the playlist', 80)}.",
                    inline=False,
                )
        elif player.queue.current is None and not player.active:
            raise MusicError("I couldn't play that — see the message above for why.")
        else:
            first: Track = tracks[0]
            position: int = 1 if front else before + 1
            if added == 1:
                embed = discord.Embed(
                    title="➕ Added to the queue",
                    description=f"**{_track_link(first, 80)}**",
                    color=MUSIC_COLOR,
                )
                embed.add_field(name="Position", value=f"#{position}")
                embed.add_field(name="Length", value=format_duration(first.duration))
                if first.thumbnail:
                    embed.set_thumbnail(url=first.thumbnail)
            else:
                embed = discord.Embed(
                    title="➕ Playlist added",
                    description=(
                        f"**{added}** tracks from "
                        f"**{_clean_title(resolved.playlist_title or 'the playlist', 80)}**"
                    ),
                    color=MUSIC_COLOR,
                )
        if footer:
            embed.set_footer(text=footer)
        await ctx.send(embed=embed)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(MusicCog(bot))
