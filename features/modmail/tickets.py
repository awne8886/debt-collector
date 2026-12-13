"""Opening and closing tickets, and the persistent buttons that do it.

Owns TicketCloseView, ModmailPanelView, _modmail_open and _modmail_close (the views
and the flows call each other, so they live together) and registers both views in
PERSISTENT_VIEWS. Depends on config and transcript.
"""

import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import discord

from core.permissions import member_has_perms
from core.registry import PERSISTENT_VIEWS
from core.bot import bot
from core.modlog import send_modlog
from features.modmail.config import (
    MODMAIL_CLOSE_ID,
    MODMAIL_COOLDOWN_SECONDS,
    MODMAIL_DEFAULT_WELCOME,
    MODMAIL_OPEN_ID,
    _MODMAIL_LAST_OPEN,
    _modmail_config,
    _modmail_next_number,
    _modmail_staff_roles,
    _modmail_ticket_for,
)
from features.modmail.transcript import _ticket_delete_later, _ticket_transcript_text, _transcript_file

log: logging.Logger = logging.getLogger("debt-collector.modmail.tickets")


class TicketCloseView(discord.ui.View):
    """Persistent close button pinned at the top of every ticket channel."""

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Close ticket",
        style=discord.ButtonStyle.danger,
        emoji="\U0001f512",
        custom_id=MODMAIL_CLOSE_ID,
    )
    async def close_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if interaction.guild is None:
            return
        config: Dict[str, Any] = _modmail_config(interaction.guild.id)
        tickets: Dict[str, Any] = dict(config.get("tickets") or {})
        record: Optional[Dict[str, Any]] = tickets.get(str(interaction.channel_id))
        if record is None:
            return await interaction.response.send_message(
                "\u274c This doesn't look like an open ticket.", ephemeral=True
            )

        opener_id: int = int(record.get("user_id") or 0)
        is_staff: bool = isinstance(
            interaction.user, discord.Member
        ) and member_has_perms(interaction.user, manage_messages=True)
        if interaction.user.id != opener_id and not is_staff:
            return await interaction.response.send_message(
                "\u274c Only the person who opened this ticket or a staff member can close it.",
                ephemeral=True,
            )

        await interaction.response.defer()
        await _modmail_close(
            interaction.guild,
            interaction.channel,
            closed_by=interaction.user,
            reason="Closed via button",
        )


class ModmailPanelView(discord.ui.View):
    """Persistent panel button members press to open a ticket."""

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Open a ticket",
        style=discord.ButtonStyle.primary,
        emoji="\U0001f4e8",
        custom_id=MODMAIL_OPEN_ID,
    )
    async def open_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if interaction.guild is None or not isinstance(
            interaction.user, discord.Member
        ):
            return
        await interaction.response.defer(ephemeral=True)
        channel, problem = await _modmail_open(interaction.guild, interaction.user)
        if channel is None:
            return await interaction.followup.send(f"\u274c {problem}", ephemeral=True)
        await interaction.followup.send(
            f"\u2705 Your ticket is open: {channel.mention}", ephemeral=True
        )


async def _modmail_open(
    guild: discord.Guild, member: discord.Member
) -> Tuple[Optional[discord.TextChannel], str]:
    """Create a private ticket channel. Returns (channel, problem message)."""
    config: Dict[str, Any] = _modmail_config(guild.id)
    if not config.get("enabled"):
        return None, "Tickets aren't set up in this server yet."
    if str(member.id) in [str(u) for u in (config.get("blocked") or [])]:
        return None, "You can't open tickets in this server."

    existing_id: Optional[str] = _modmail_ticket_for(config, member.id)
    if existing_id:
        existing = guild.get_channel(int(existing_id))
        if isinstance(existing, discord.TextChannel):
            return None, f"You already have an open ticket: {existing.mention}"

    key: Tuple[int, int] = (guild.id, member.id)
    now: float = time.time()
    last: float = _MODMAIL_LAST_OPEN.get(key, 0.0)
    if now - last < MODMAIL_COOLDOWN_SECONDS and not member_has_perms(
        member, manage_messages=True
    ):
        wait: int = int(MODMAIL_COOLDOWN_SECONDS - (now - last))
        return (
            None,
            f"Please wait {wait // 60}m {wait % 60}s before opening another ticket.",
        )

    me: discord.Member = guild.me
    if not me.guild_permissions.manage_channels:
        return None, "I need the **Manage Channels** permission to open tickets."

    staff_roles: List[discord.Role] = _modmail_staff_roles(guild, config)
    if not staff_roles:
        return None, "No staff role is configured for tickets."

    category: Optional[discord.CategoryChannel] = None
    if config.get("category_id"):
        candidate = guild.get_channel(int(config["category_id"]))
        if isinstance(candidate, discord.CategoryChannel):
            category = candidate

    overwrites: Dict[Any, discord.PermissionOverwrite] = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        me: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            manage_channels=True,
            manage_messages=True,
            embed_links=True,
            attach_files=True,
        ),
        member: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            attach_files=True,
            embed_links=True,
            add_reactions=True,
        ),
    }
    for role in staff_roles:
        overwrites[role] = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            attach_files=True,
            embed_links=True,
            manage_messages=True,
        )

    number: int = await _modmail_next_number(guild.id)
    name: str = (
        f"ticket-{number:04d}-{re.sub(r'[^a-z0-9]+', '', member.name.casefold())[:20]}"
    )

    try:
        channel: discord.TextChannel = await guild.create_text_channel(
            name=name[:100],
            category=category,
            overwrites=overwrites,
            topic=f"Ticket #{number} for {member} ({member.id})",
            reason=f"Ticket opened by {member}",
        )
    except discord.Forbidden:
        return None, "I'm not allowed to create a channel there."
    except discord.HTTPException as exc:
        bot.log_error("ticket:create", exc, guild=guild, user=member)
        return None, "Discord refused to create the ticket channel."

    _MODMAIL_LAST_OPEN[key] = now

    welcome_text: str = str(config.get("welcome_message") or MODMAIL_DEFAULT_WELCOME)
    embed: discord.Embed = discord.Embed(
        title=str(config.get("welcome_title") or f"Ticket #{number}"),
        description=welcome_text[:4000],
        color=discord.Color.blurple(),
        timestamp=datetime.now(timezone.utc),
    )
    embed.add_field(
        name="Opened by", value=f"{member.mention} (`{member}`)", inline=True
    )
    embed.add_field(
        name="Account created",
        value=f"<t:{int(member.created_at.timestamp())}:R>",
        inline=True,
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.set_footer(text=f"Ticket #{number}")

    mention_line: str = member.mention
    if config.get("ping_staff"):
        mention_line += " " + " ".join(role.mention for role in staff_roles[:3])

    try:
        opener: discord.Message = await channel.send(
            mention_line,
            embed=embed,
            view=TicketCloseView(),
            allowed_mentions=discord.AllowedMentions(users=True, roles=True),
        )
        await opener.pin(reason="Ticket header")
    except discord.DiscordException as exc:
        bot.log_error("ticket:header", exc, guild=guild, user=member)

    tickets: Dict[str, Any] = dict(config.get("tickets") or {})
    tickets[str(channel.id)] = {
        "user_id": str(member.id),
        "number": number,
        "opened_at": int(now),
        "closed": False,
        "participants": [str(member.id)],
    }
    await bot.settings.push_fields(guild.id, {"modmail.tickets": tickets})

    log.info(
        "Ticket #%d opened in guild %s by %s (channel %s).",
        number,
        guild.id,
        member,
        channel.id,
    )
    await send_modlog(
        guild,
        f"\U0001f4e8 Ticket #{number} opened",
        f"{member.mention} opened {channel.mention}.",
        discord.Color.blurple(),
    )
    return channel, ""


async def _modmail_close(
    guild: discord.Guild,
    channel: Any,
    *,
    closed_by: discord.abc.User,
    reason: str,
) -> bool:
    """Close a ticket: strip member access, log a transcript, archive the channel."""
    if not isinstance(channel, discord.TextChannel):
        return False
    config: Dict[str, Any] = _modmail_config(guild.id)
    tickets: Dict[str, Any] = dict(config.get("tickets") or {})
    record: Optional[Dict[str, Any]] = tickets.get(str(channel.id))
    if record is None or record.get("closed"):
        return False

    number: Any = record.get("number", "?")
    opener: Optional[discord.Member] = guild.get_member(int(record.get("user_id") or 0))
    participants: List[str] = [
        str(p) for p in (record.get("participants") or [record.get("user_id")]) if p
    ]

    transcript_text: Optional[str] = None
    if config.get("transcripts") or config.get("dm_transcript"):
        transcript_text = await _ticket_transcript_text(channel)

    closing: discord.Embed = discord.Embed(
        title=f"\U0001f512 Ticket #{number} closed",
        description=discord.utils.escape_mentions(reason)[:2000],
        color=discord.Color.greyple(),
        timestamp=datetime.now(timezone.utc),
    )
    closing.add_field(
        name="Closed by", value=f"{closed_by.mention} (`{closed_by}`)", inline=True
    )

    delete_after: int = int(config.get("delete_after") or 0)
    if delete_after > 0:
        closing.set_footer(
            text=f"This channel will be deleted in {delete_after} seconds."
        )
    try:
        await channel.send(
            embed=closing, allowed_mentions=discord.AllowedMentions.none()
        )
    except discord.DiscordException:
        pass

    # Notify everyone who had access, with the transcript when enabled.
    if config.get("dm_transcript"):
        for raw_id in participants[:15]:
            recipient: Optional[discord.abc.User] = guild.get_member(int(raw_id))
            if recipient is None:
                try:
                    recipient = await bot.fetch_user(int(raw_id))
                except discord.DiscordException:
                    continue
            attachment: Optional[discord.File] = (
                _transcript_file(transcript_text, channel.name)
                if transcript_text
                else None
            )
            try:
                await recipient.send(
                    f"Your ticket **#{number}** in **{guild.name}** has been closed.\n"
                    f"**Reason:** {discord.utils.escape_mentions(reason)[:500]}",
                    file=attachment,
                )
            except (discord.Forbidden, discord.HTTPException):
                continue
    elif opener is not None:
        try:
            await opener.send(
                f"Your ticket **#{number}** in **{guild.name}** has been closed.\n"
                f"**Reason:** {discord.utils.escape_mentions(reason)[:500]}"
            )
        except (discord.Forbidden, discord.HTTPException):
            pass

    if opener is not None:
        try:
            await channel.set_permissions(
                opener, overwrite=None, reason="Ticket closed"
            )
        except discord.DiscordException as exc:
            bot.log_error("ticket:revoke", exc, guild=guild, user=opener)

    record["closed"] = True
    record["closed_at"] = int(time.time())
    record["closed_by"] = str(closed_by)
    tickets[str(channel.id)] = record
    await bot.settings.push_fields(guild.id, {"modmail.tickets": tickets})

    log_channel: Optional[discord.TextChannel] = None
    if config.get("log_channel_id"):
        candidate = guild.get_channel(int(config["log_channel_id"]))
        if isinstance(candidate, discord.TextChannel):
            log_channel = candidate
    if log_channel is not None:
        try:
            await log_channel.send(
                embed=closing,
                file=(
                    _transcript_file(transcript_text, channel.name)
                    if (transcript_text and config.get("transcripts"))
                    else None
                ),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.DiscordException as exc:
            bot.log_error("ticket:log", exc, guild=guild)

    await send_modlog(
        guild,
        f"\U0001f512 Ticket #{number} closed",
        f"`{channel.name}` was closed by {closed_by.mention}.",
        discord.Color.greyple(),
    )
    log.info("Ticket #%s closed in guild %s by %s.", number, guild.id, closed_by)

    if delete_after > 0:
        bot.spawn(
            _ticket_delete_later(channel, delete_after, number),
            name=f"ticketdelete:{channel.id}",
        )
    elif not channel.name.startswith("closed-"):
        try:
            await channel.edit(
                name=f"closed-{channel.name}"[:100], reason="Ticket closed"
            )
        except discord.DiscordException:
            pass
    return True


# Started / added by DebtCollectorBot.setup_hook (see core/registry.py).
PERSISTENT_VIEWS.append(ModmailPanelView)
PERSISTENT_VIEWS.append(TicketCloseView)
