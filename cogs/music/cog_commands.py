"""The Music cog's hybrid commands and voice-state listener.

Owns /play, /playnext, /leave, /pause, /resume, /skip, /stop, /nowplaying, /volume,
/loop, /seek, the /queue group and on_voice_state_update, as the MusicCommands mixin
of MusicCog. Depends on helpers and player.
"""

from typing import List, Literal, Optional, Set

import discord
from discord import app_commands
from discord.ext import commands

from utils.music import (
    LoopMode,
    Track,
    format_duration,
    parse_timestamp,
    required_votes,
)
from utils.pagination import build_pages, send_pages
from cogs.music.helpers import (
    MAX_VOLUME,
    MUSIC_COLOR,
    MusicError,
    _clean_title,
    _track_link,
)


class MusicCommands:
    """The Music cog's commands and voice listener (a mixin of MusicCog).

    discord.py collects cog commands along the MRO, so keeping every command in
    this one class preserves their registration order.
    """

    @commands.hybrid_command(
        name="play",
        aliases=["p"],
        description="Play a YouTube or YouTube Music link (or a search) in your voice channel",
    )
    @app_commands.describe(query="YouTube / YouTube Music link, or words to search for")
    @commands.guild_only()
    async def play(self, ctx: commands.Context, *, query: str) -> None:
        async with self._guard(ctx):
            await self._play(ctx, query, front=False)

    @commands.hybrid_command(
        name="playnext",
        aliases=["pn"],
        description="Queue a YouTube link (or search) to play right after the current track",
    )
    @app_commands.describe(query="YouTube / YouTube Music link, or words to search for")
    @commands.guild_only()
    async def playnext(self, ctx: commands.Context, *, query: str) -> None:
        async with self._guard(ctx):
            await self._play(ctx, query, front=True)

    @commands.hybrid_command(
        name="leave",
        aliases=["disconnect", "dc"],
        description="Make the bot leave the voice channel and clear the queue",
    )
    @commands.guild_only()
    async def leave(self, ctx: commands.Context) -> None:
        async with self._guard(ctx):
            player = self._control(ctx)
            self._require_force(ctx, player, "make me leave")
            await self.destroy_player(ctx.guild, disconnect=True)
            await ctx.send("👋 Left the voice channel.")

    # -- transport -------------------------------------------------------- #

    @commands.hybrid_command(name="pause", description="Pause the current track")
    @commands.guild_only()
    async def pause(self, ctx: commands.Context) -> None:
        async with self._guard(ctx):
            player = self._control(ctx, need_track=True)
            if player.voice.is_paused():
                raise MusicError("Already paused — use `/resume`.")
            if not player.active:
                raise MusicError("Nothing is playing right now.")
            player.pause()
            await ctx.send("⏸️ Paused.")

    @commands.hybrid_command(name="resume", aliases=["unpause"], description="Resume the paused track")
    @commands.guild_only()
    async def resume(self, ctx: commands.Context) -> None:
        async with self._guard(ctx):
            player = self._control(ctx, need_track=True)
            if not player.voice.is_paused():
                raise MusicError("Nothing is paused.")
            player.resume()
            await ctx.send("▶️ Resumed.")

    @commands.hybrid_command(
        name="skip", aliases=["s", "next"], description="Skip the current track (vote if others are listening)"
    )
    @commands.guild_only()
    async def skip(self, ctx: commands.Context) -> None:
        async with self._guard(ctx):
            player = self._control(ctx, need_track=True)
            track: Track = player.queue.current  # type: ignore[assignment]
            listeners = player.listeners()
            instant: bool = ctx.author.id == track.requester_id or self._can_force(ctx.author, player)
            if not instant:
                player.skip_votes.add(ctx.author.id)
                present: Set[int] = {m.id for m in listeners}
                player.skip_votes &= present
                needed: int = required_votes(len(listeners))
                if len(player.skip_votes) < needed:
                    await ctx.send(f"🗳️ Skip vote: **{len(player.skip_votes)}/{needed}**")
                    return
            await ctx.send(f"⏭️ Skipped **{_clean_title(track.title)}**.")
            await player.skip()

    @commands.hybrid_command(name="stop", description="Stop playing and clear the queue (I stay in the channel)")
    @commands.guild_only()
    async def stop(self, ctx: commands.Context) -> None:
        async with self._guard(ctx):
            player = self._control(ctx)
            self._require_force(ctx, player, "stop the music")
            await player.stop()
            await ctx.send("⏹️ Stopped and cleared the queue.")

    @commands.hybrid_command(
        name="nowplaying", aliases=["np", "current"], description="Show what's playing right now"
    )
    @commands.guild_only()
    async def nowplaying(self, ctx: commands.Context) -> None:
        player = self.players.get(ctx.guild.id)
        if player is None or player.queue.current is None:
            await ctx.send("❌ Nothing is playing right now.", ephemeral=True)
            return
        await ctx.send(embed=self.now_playing_embed(player))

    @commands.hybrid_command(name="volume", aliases=["vol"], description=f"Show or set the volume (0-{MAX_VOLUME}%)")
    @app_commands.describe(level=f"New volume, 0-{MAX_VOLUME} (leave empty to see the current one)")
    @commands.guild_only()
    async def volume(self, ctx: commands.Context, level: Optional[int] = None) -> None:
        async with self._guard(ctx):
            player = self._control(ctx)
            if level is None:
                await ctx.send(f"🔊 Volume is **{player.volume}%**.")
                return
            if not 0 <= level <= MAX_VOLUME:
                raise MusicError(f"Volume must be between 0 and {MAX_VOLUME}.")
            await player.set_volume(level)
            note = "" if self.pcm else " (applies from the current position onward)"
            await ctx.send(f"🔊 Volume set to **{level}%**{note}.")

    @commands.hybrid_command(name="loop", aliases=["repeat"], description="Loop the track or the whole queue")
    @app_commands.describe(mode="off, track or queue (leave empty to cycle)")
    @commands.guild_only()
    async def loop(self, ctx: commands.Context, mode: Optional[Literal["off", "track", "queue"]] = None) -> None:
        async with self._guard(ctx):
            player = self._control(ctx)
            chosen: LoopMode = LoopMode(mode) if mode else player.queue.loop.next()
            player.queue.loop = chosen
            labels = {
                LoopMode.OFF: "➡️ Loop is **off**.",
                LoopMode.TRACK: "🔂 Looping the **current track**.",
                LoopMode.QUEUE: "🔁 Looping the **whole queue**.",
            }
            await ctx.send(labels[chosen])

    @commands.hybrid_command(name="seek", description="Jump to a time in the current track (e.g. 1:30 or 90)")
    @app_commands.describe(position="Where to jump to, like 1:30, 90 or 1m30s")
    @commands.guild_only()
    async def seek(self, ctx: commands.Context, position: str) -> None:
        async with self._guard(ctx):
            player = self._control(ctx, need_track=True)
            track: Track = player.queue.current  # type: ignore[assignment]
            if track.is_live or track.duration is None:
                raise MusicError("You can't seek in a live stream.")
            try:
                seconds: int = parse_timestamp(position)
            except ValueError as exc:
                raise MusicError(str(exc)) from None
            if seconds >= track.duration:
                raise MusicError(f"That track is only {format_duration(track.duration)} long.")
            async with ctx.typing():
                ok: bool = await player.seek(seconds)
            if not ok:
                raise MusicError("I couldn't seek there.")
            await ctx.send(f"⏩ Jumped to **{format_duration(seconds)}**.")

    # -- queue ------------------------------------------------------------ #

    @commands.hybrid_group(
        name="queue",
        aliases=["q"],
        fallback="show",
        invoke_without_command=True,
        description="Show the queue, or manage it with shuffle / remove / move / clear / skipto",
    )
    @commands.guild_only()
    async def queue(self, ctx: commands.Context) -> None:
        player = self.players.get(ctx.guild.id)
        if player is None or (player.queue.current is None and len(player.queue) == 0):
            await ctx.send("📭 The queue is empty — add something with `/play`.", ephemeral=True)
            return

        lines: List[str] = []
        current: Optional[Track] = player.queue.current
        if current is not None:
            state: str = "⏸️" if player.clock.paused else "▶️"
            lines.append(
                f"{state} **Now:** {_track_link(current, 55)} `{format_duration(current.duration)}`"
            )
        for index, track in enumerate(player.queue.upcoming, start=1):
            lines.append(
                f"`{index}.` {_track_link(track, 50)} `{format_duration(track.duration)}` · "
                f"{discord.utils.escape_markdown(track.requester_name)}"
            )
        if len(lines) == 1:
            lines.append("*Nothing queued after this — add more with `/play`.*")

        remaining: str = format_duration(player.queue.remaining_seconds())
        footer: str = (
            f"{len(player.queue)} waiting · {remaining} up next · "
            f"Loop: {player.queue.loop.value} · Volume {player.volume}%"
        )
        pages = build_pages("🎵 Queue", lines, MUSIC_COLOR, per_page=10, footer=footer)
        await send_pages(ctx, pages)

    @queue.command(name="shuffle", description="Shuffle the waiting tracks")
    async def queue_shuffle(self, ctx: commands.Context) -> None:
        async with self._guard(ctx):
            player = self._control(ctx)
            if len(player.queue) < 2:
                raise MusicError("Need at least two waiting tracks to shuffle.")
            player.queue.shuffle()
            await ctx.send(f"🔀 Shuffled **{len(player.queue)}** tracks.")

    @queue.command(name="remove", description="Remove a track from the queue by its position")
    @app_commands.describe(position="Position shown in /queue")
    async def queue_remove(self, ctx: commands.Context, position: int) -> None:
        async with self._guard(ctx):
            player = self._control(ctx)
            try:
                target: Track = player.queue.peek(position)
            except IndexError as exc:
                raise MusicError(str(exc)) from None
            if target.requester_id != ctx.author.id:
                self._require_force(ctx, player, "remove other people's tracks")
            player.queue.remove(position)
            await ctx.send(f"🗑️ Removed **{_clean_title(target.title)}**.")

    @queue.command(name="move", description="Move a queued track to a new position")
    @app_commands.describe(source="Current position", destination="New position")
    async def queue_move(self, ctx: commands.Context, source: int, destination: int) -> None:
        async with self._guard(ctx):
            player = self._control(ctx)
            try:
                track: Track = player.queue.move(source, destination)
            except IndexError as exc:
                raise MusicError(str(exc)) from None
            await ctx.send(f"↕️ Moved **{_clean_title(track.title)}** to #{destination}.")

    @queue.command(name="clear", description="Remove every waiting track (keeps the current one playing)")
    async def queue_clear(self, ctx: commands.Context) -> None:
        async with self._guard(ctx):
            player = self._control(ctx)
            self._require_force(ctx, player, "clear the queue")
            removed: int = player.queue.clear()
            await ctx.send(f"🧹 Cleared **{removed}** tracks.")

    @queue.command(name="skipto", description="Skip ahead to a position in the queue")
    @app_commands.describe(position="Position shown in /queue")
    async def queue_skipto(self, ctx: commands.Context, position: int) -> None:
        async with self._guard(ctx):
            player = self._control(ctx)
            self._require_force(ctx, player, "skip ahead")
            try:
                player.queue.peek(position)
            except IndexError as exc:
                raise MusicError(str(exc)) from None
            async with ctx.typing():
                target: Track = await player.skip_to(position)
            await ctx.send(f"⏭️ Skipped to **{_clean_title(target.title)}**.")

    # -- listeners -------------------------------------------------------- #

    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        player = self.players.get(member.guild.id)
        if player is None:
            return
        if self.bot.user is not None and member.id == self.bot.user.id:
            if after.channel is None:  # kicked, disconnected, or channel deleted
                self.players.pop(member.guild.id, None)
                player.shutdown()
            else:
                player.refresh_timer()
            return
        vc = player.voice
        if vc is not None and vc.channel in (before.channel, after.channel):
            player.refresh_timer()
