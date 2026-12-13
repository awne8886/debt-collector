"""The /ticket command group: status, setup, panel, message, config, close,
add and block. Registers the group on the bot. Depends on config and tickets.
"""

import logging
from typing import Any, Dict, List, Literal, Optional, Tuple

import discord
from discord import app_commands
from discord.ext import commands

from core.permissions import custom_has_permissions, member_has_perms
from core.bot import bot
from features.modmail.config import (
    MODMAIL_DEFAULT_PANEL,
    MODMAIL_DEFAULT_WELCOME,
    _modmail_config,
    _modmail_staff_roles,
    _modmail_ticket_for,
)
from features.modmail.tickets import ModmailPanelView, _modmail_close

log: logging.Logger = logging.getLogger("debt-collector.modmail.commands")


@bot.hybrid_group(
    name="ticket",
    description="Private staff tickets members open from a button panel",
    fallback="status",
)
@commands.guild_only()
async def ticket_group(ctx: commands.Context) -> None:
    config: Dict[str, Any] = _modmail_config(ctx.guild.id)
    is_staff: bool = member_has_perms(ctx.author, manage_messages=True)

    if not is_staff:
        existing: Optional[str] = _modmail_ticket_for(config, ctx.author.id)
        if existing:
            return await ctx.send(
                f"\U0001f4e8 Your open ticket: <#{existing}>", ephemeral=True
            )
        state: str = (
            "Press the **Open a ticket** button on the ticket panel to reach staff."
            if config.get("enabled")
            else "Tickets aren't set up in this server yet."
        )
        return await ctx.send(state, ephemeral=True)

    tickets: Dict[str, Any] = config.get("tickets") or {}
    open_tickets: List[Tuple[str, Dict[str, Any]]] = [
        (cid, rec) for cid, rec in tickets.items() if not rec.get("closed")
    ]
    staff_roles: List[discord.Role] = _modmail_staff_roles(ctx.guild, config)

    embed: discord.Embed = discord.Embed(
        title="\U0001f4e8 Tickets",
        color=(
            discord.Color.blurple()
            if config.get("enabled")
            else discord.Color.greyple()
        ),
    )
    embed.add_field(
        name="State",
        value="\U0001f7e2 enabled" if config.get("enabled") else "\u26aa not set up",
        inline=True,
    )
    embed.add_field(name="Open tickets", value=str(len(open_tickets)), inline=True)
    embed.add_field(
        name="Staff roles",
        value=", ".join(role.mention for role in staff_roles) or "*none set*",
        inline=False,
    )
    if config.get("category_id"):
        embed.add_field(
            name="Category", value=f"<#{config['category_id']}>", inline=True
        )
    if open_tickets:
        listing: List[str] = [
            f"#{rec.get('number')} \u00b7 <#{cid}> \u00b7 <@{rec.get('user_id')}>"
            for cid, rec in sorted(
                open_tickets, key=lambda kv: int(kv[1].get("number") or 0), reverse=True
            )[:10]
        ]
        embed.add_field(
            name="Currently open", value="\n".join(listing)[:1024], inline=False
        )
    embed.set_footer(
        text=f"{ctx.clean_prefix}ticket setup \u00b7 {ctx.clean_prefix}ticket panel"
    )
    await ctx.send(embed=embed, ephemeral=True)


@ticket_group.command(
    name="setup", description="Configure the ticket staff role and category"
)
@app_commands.default_permissions(administrator=True)
@custom_has_permissions(administrator=True)
@app_commands.describe(
    staff_role="Role that can see and answer every ticket",
    category="Category new ticket channels are created in",
    log_channel="Where closing summaries and transcripts are posted",
    ping_staff="Ping the staff role when a ticket opens",
    transcripts="Attach a text transcript when a ticket closes",
)
async def ticket_setup(
    ctx: commands.Context,
    staff_role: discord.Role,
    category: Optional[discord.CategoryChannel] = None,
    log_channel: Optional[discord.TextChannel] = None,
    ping_staff: bool = True,
    transcripts: bool = True,
) -> None:
    if not member_has_perms(ctx.author, administrator=True):
        return await ctx.send(
            "\u274c You need Administrator permission.", ephemeral=True
        )
    if not ctx.guild.me.guild_permissions.manage_channels:
        return await ctx.send(
            "\u274c I need the **Manage Channels** permission before tickets will work.",
            ephemeral=True,
        )

    fields: Dict[str, Any] = {
        "modmail.enabled": True,
        "modmail.staff_roles": [str(staff_role.id)],
        "modmail.category_id": str(category.id) if category else None,
        "modmail.log_channel_id": str(log_channel.id) if log_channel else None,
        "modmail.ping_staff": bool(ping_staff),
        "modmail.transcripts": bool(transcripts),
    }
    saved: bool = await bot.settings.push_fields(ctx.guild.id, fields)
    log.info("Tickets configured in guild %s by %s.", ctx.guild.id, ctx.author)

    detail: str = f"Staff role {staff_role.mention}"
    if category:
        detail += f", tickets in **{category.name}**"
    if log_channel:
        detail += f", logs to {log_channel.mention}"
    await ctx.send(
        f"\u2705 Tickets are set up. {detail}.\n"
        f"Post the panel with `{ctx.clean_prefix}ticket panel`."
        + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )


@ticket_group.command(name="panel", description="Post the ticket panel with its button")
@app_commands.default_permissions(manage_guild=True)
@custom_has_permissions(manage_guild=True)
@app_commands.describe(channel="Where to post the panel (defaults to here)")
async def ticket_panel(
    ctx: commands.Context, channel: Optional[discord.TextChannel] = None
) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    config: Dict[str, Any] = _modmail_config(ctx.guild.id)
    if not config.get("enabled"):
        return await ctx.send(
            f"\u274c Run `{ctx.clean_prefix}ticket setup` first.", ephemeral=True
        )

    target: discord.TextChannel = channel or ctx.channel
    embed: discord.Embed = discord.Embed(
        title=str(config.get("panel_title") or "Contact staff"),
        description=str(config.get("panel_message") or MODMAIL_DEFAULT_PANEL)[:4000],
        color=discord.Color.blurple(),
    )
    try:
        await target.send(embed=embed, view=ModmailPanelView())
    except discord.Forbidden:
        return await ctx.send(
            f"\u274c I can't post in {target.mention}.", ephemeral=True
        )
    except discord.HTTPException as exc:
        bot.log_error("ticket:panel", exc, guild=ctx.guild)
        return await ctx.send(
            "\u26a0\ufe0f Discord rejected the panel message.", ephemeral=True
        )

    await ctx.send(f"\u2705 Panel posted in {target.mention}.", ephemeral=True)


@ticket_group.command(
    name="message", description="Set the panel text or the ticket welcome embed"
)
@app_commands.default_permissions(manage_guild=True)
@custom_has_permissions(manage_guild=True)
@app_commands.describe(
    target="Which text to change",
    title="Embed title",
    text="Embed body. Leave empty to restore the default.",
)
async def ticket_message(
    ctx: commands.Context,
    target: Literal["panel", "welcome"],
    title: Optional[str] = None,
    *,
    text: Optional[str] = None,
) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )

    fields: Dict[str, Any] = {}
    if target == "panel":
        fields["modmail.panel_message"] = (text or MODMAIL_DEFAULT_PANEL)[:2000]
        if title is not None:
            fields["modmail.panel_title"] = title[:200]
    else:
        fields["modmail.welcome_message"] = (text or MODMAIL_DEFAULT_WELCOME)[:2000]
        if title is not None:
            fields["modmail.welcome_title"] = title[:200]

    saved: bool = await bot.settings.push_fields(ctx.guild.id, fields)
    preview: discord.Embed = discord.Embed(
        title=(
            fields.get("modmail.panel_title")
            or fields.get("modmail.welcome_title")
            or ("Contact staff" if target == "panel" else "Ticket")
        ),
        description=(
            fields.get("modmail.panel_message") or fields.get("modmail.welcome_message")
        ),
        color=discord.Color.blurple(),
    )
    await ctx.send(
        f"\u2705 Updated the **{target}** text."
        + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        embed=preview,
        ephemeral=True,
    )
    if target == "panel":
        await ctx.send(
            f"Re-post the panel with `{ctx.clean_prefix}ticket panel` to apply it.",
            ephemeral=True,
        )


@ticket_group.command(
    name="config", description="Auto-delete delay, transcript DMs and staff pings"
)
@app_commands.default_permissions(manage_guild=True)
@custom_has_permissions(manage_guild=True)
@app_commands.describe(
    delete_after="Seconds before a closed ticket channel is deleted. 0 keeps it archived.",
    dm_transcript="DM everyone who had access a copy of the transcript on close",
    transcripts="Attach a transcript to the ticket log channel",
    ping_staff="Ping the staff role when a ticket opens",
)
async def ticket_config(
    ctx: commands.Context,
    delete_after: Optional[app_commands.Range[int, 0, 604800]] = None,
    dm_transcript: Optional[bool] = None,
    transcripts: Optional[bool] = None,
    ping_staff: Optional[bool] = None,
) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )

    fields: Dict[str, Any] = {}
    if delete_after is not None:
        fields["modmail.delete_after"] = int(delete_after)
    if dm_transcript is not None:
        fields["modmail.dm_transcript"] = bool(dm_transcript)
    if transcripts is not None:
        fields["modmail.transcripts"] = bool(transcripts)
    if ping_staff is not None:
        fields["modmail.ping_staff"] = bool(ping_staff)

    if not fields:
        config: Dict[str, Any] = _modmail_config(ctx.guild.id)
        delay: int = int(config.get("delete_after") or 0)
        return await ctx.send(
            "\U0001f39f\ufe0f **Ticket settings**\n"
            f"\u2022 Auto-delete on close: "
            f"{f'after **{delay}s**' if delay else '**off** (channel is archived instead)'}\n"
            f"\u2022 DM transcript to participants: "
            f"**{'on' if config.get('dm_transcript') else 'off'}**\n"
            f"\u2022 Transcript in the log channel: "
            f"**{'on' if config.get('transcripts') else 'off'}**\n"
            f"\u2022 Ping staff on open: **{'on' if config.get('ping_staff') else 'off'}**",
            ephemeral=True,
        )

    saved: bool = await bot.settings.push_fields(ctx.guild.id, fields)
    log.info("Ticket config updated in guild %s by %s.", ctx.guild.id, ctx.author)
    notes: List[str] = []
    if delete_after is not None:
        notes.append(
            f"closed tickets are deleted after **{int(delete_after)}s**"
            if int(delete_after) > 0
            else "closed tickets are **archived**, not deleted"
        )
    if dm_transcript is not None:
        notes.append(f"transcript DMs **{'on' if dm_transcript else 'off'}**")
    await ctx.send(
        f"\u2705 Updated **{len(fields)}** setting(s)."
        + (" \u2014 " + "; ".join(notes) if notes else "")
        + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        ephemeral=True,
    )


@ticket_group.command(name="close", description="Close the ticket in this channel")
@commands.guild_only()
@app_commands.describe(reason="Why the ticket is being closed")
async def ticket_close_cmd(
    ctx: commands.Context, *, reason: Optional[str] = "No reason given"
) -> None:
    config: Dict[str, Any] = _modmail_config(ctx.guild.id)
    record: Optional[Dict[str, Any]] = (config.get("tickets") or {}).get(
        str(ctx.channel.id)
    )
    if record is None or record.get("closed"):
        return await ctx.send(
            "\u274c This channel isn't an open ticket.", ephemeral=True
        )
    if str(ctx.author.id) != str(record.get("user_id")) and not member_has_perms(
        ctx.author, manage_messages=True
    ):
        return await ctx.send(
            "\u274c Only the ticket opener or a staff member can close it.",
            ephemeral=True,
        )

    await ctx.defer(ephemeral=True)
    closed: bool = await _modmail_close(
        ctx.guild,
        ctx.channel,
        closed_by=ctx.author,
        reason=str(reason or "No reason given"),
    )
    if closed:
        await ctx.send("\u2705 Ticket closed.", ephemeral=True)
    else:
        await ctx.send("\u26a0\ufe0f I couldn't close that ticket.", ephemeral=True)


@ticket_group.command(
    name="add", description="Give another member access to this ticket"
)
@app_commands.default_permissions(manage_messages=True)
@custom_has_permissions(manage_messages=True)
@app_commands.describe(user="Who to add to this ticket")
async def ticket_add(ctx: commands.Context, user: discord.Member) -> None:
    if not member_has_perms(ctx.author, manage_messages=True):
        return await ctx.send(
            "\u274c You need the **Manage Messages** permission.", ephemeral=True
        )
    config: Dict[str, Any] = _modmail_config(ctx.guild.id)
    if str(ctx.channel.id) not in (config.get("tickets") or {}):
        return await ctx.send(
            "\u274c This channel isn't a ticket channel.", ephemeral=True
        )
    try:
        await ctx.channel.set_permissions(
            user,
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            attach_files=True,
            reason=f"Added to ticket by {ctx.author}",
        )
    except discord.Forbidden:
        return await ctx.send("\u274c I can't change permissions here.", ephemeral=True)

    tickets: Dict[str, Any] = dict(config.get("tickets") or {})
    record: Dict[str, Any] = dict(tickets.get(str(ctx.channel.id)) or {})
    people: List[str] = [str(p) for p in (record.get("participants") or []) if p]
    if str(user.id) not in people:
        people.append(str(user.id))
        record["participants"] = people
        tickets[str(ctx.channel.id)] = record
        await bot.settings.push_fields(ctx.guild.id, {"modmail.tickets": tickets})

    await ctx.send(f"\u2705 {user.mention} can now see this ticket.", ephemeral=True)


@ticket_group.command(name="block", description="Stop a member from opening tickets")
@app_commands.default_permissions(manage_guild=True)
@custom_has_permissions(manage_guild=True)
@app_commands.describe(user="Who to block or unblock")
async def ticket_block(ctx: commands.Context, user: discord.Member) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    config: Dict[str, Any] = _modmail_config(ctx.guild.id)
    blocked: List[str] = [str(u) for u in (config.get("blocked") or [])]

    if str(user.id) in blocked:
        blocked.remove(str(user.id))
        outcome: str = f"\u2705 {user.mention} can open tickets again."
    else:
        blocked.append(str(user.id))
        outcome = f"\U0001f6ab {user.mention} can no longer open tickets."

    saved: bool = await bot.settings.push_fields(
        ctx.guild.id, {"modmail.blocked": blocked}
    )
    log.info("Ticket block toggled for %s in guild %s.", user.id, ctx.guild.id)
    await ctx.send(
        outcome + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )
