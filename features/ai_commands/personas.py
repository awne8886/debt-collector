"""/ai persona, persona_show, persona_clear, preset, channel_persona,
user_persona, remove_user_persona and user_persona_list. Per-user and per-channel
edits write one dotted path each ($set / $unset), never the whole dict.
Registers these /ai subcommands. Depends on group and features.ai.
"""

from typing import List, Literal, Optional

import discord
from discord import app_commands
from discord.ext import commands

from utils.pagination import build_pages, send_pages
from core.config import DEFAULT_SETTINGS
from features.ai import (
    AI_PRESETS,
    _ai_save,
    _ai_unset,
    ai_config,
)
from features.ai_commands.group import (
    _require_ai_admin,
    _saved_mark,
    _saved_suffix,
    ai_group,
)


@ai_group.command(
    name="persona", description="Set the server-wide personality of the AI"
)
@app_commands.describe(instruction="How the bot should behave (max 2000 characters)")
async def ai_persona(ctx: commands.Context, *, instruction: str):
    if not await _require_ai_admin(ctx):
        return
    saved = await _ai_save(ctx.guild.id, persona=instruction[:2000])
    await ctx.send(
        f"{_saved_mark(saved)} AI persona updated ({len(instruction[:2000])} chars)."
        f"{_saved_suffix(saved)}",
        ephemeral=True,
    )


@ai_group.command(
    name="persona_show", description="Show the current AI persona in full"
)
async def ai_persona_show(ctx: commands.Context):
    if not await _require_ai_admin(ctx):
        return
    config = ai_config(ctx.guild.id)
    persona = str(config.get("persona") or "")
    channel_personas = config.get("channel_personas") or {}
    lines = [f"```{persona[:1800] or 'not set'}```"]
    if channel_personas:
        lines.append("**Channel overrides:**")
        lines.extend(
            f"<#{cid}> — {text[:120]}"
            for cid, text in list(channel_personas.items())[:10]
        )
    await ctx.send("\n".join(lines)[:2000], ephemeral=True)


@ai_group.command(
    name="persona_clear", description="Reset the AI persona to the default"
)
async def ai_persona_clear(ctx: commands.Context):
    if not await _require_ai_admin(ctx):
        return
    saved = await _ai_save(ctx.guild.id, persona=DEFAULT_SETTINGS["ai"]["persona"])
    await ctx.send(
        f"{_saved_mark(saved)} Persona reset to default.{_saved_suffix(saved)}",
        ephemeral=True,
    )


@ai_group.command(name="preset", description="Apply a ready-made persona preset")
@app_commands.describe(name="Which preset to apply")
async def ai_preset(
    ctx: commands.Context,
    name: Literal[
        "debt_collector",
        "friendly",
        "sarcastic",
        "professional",
        "unhinged",
        "lore_keeper",
    ],
):
    if not await _require_ai_admin(ctx):
        return
    saved = await _ai_save(ctx.guild.id, persona=AI_PRESETS[name])
    await ctx.send(
        f"{_saved_mark(saved)} Persona set to **{name}**:\n```{AI_PRESETS[name][:900]}```"
        f"{_saved_suffix(saved)}",
        ephemeral=True,
    )


@ai_group.command(
    name="channel_persona", description="Set an extra instruction for one channel"
)
@app_commands.describe(
    channel="Which channel (default: this one)",
    instruction="Leave empty to clear this channel's override",
)
async def ai_channel_persona(
    ctx: commands.Context,
    channel: Optional[discord.TextChannel] = None,
    *,
    instruction: Optional[str] = None,
):
    if not await _require_ai_admin(ctx):
        return
    target = channel or ctx.channel
    # One dotted path per channel: an edit can never rewrite the other channels.
    if instruction:
        message = f"set for {target.mention}"
        saved = await _ai_save(
            ctx.guild.id, **{f"channel_personas.{target.id}": instruction[:1000]}
        )
    else:
        message = f"cleared for {target.mention}"
        saved = await _ai_unset(ctx.guild.id, f"channel_personas.{target.id}")
    await ctx.send(
        f"{_saved_mark(saved)} Channel persona {message}.{_saved_suffix(saved)}",
        ephemeral=True,
    )


@ai_group.command(
    name="user_persona", description="Set how the AI treats one specific member"
)
@app_commands.describe(user="The member", instruction="How the AI should treat them")
async def ai_user_persona(
    ctx: commands.Context, user: discord.Member, *, instruction: str
):
    if not await _require_ai_admin(ctx):
        return
    config = ai_config(ctx.guild.id)
    personas = dict(config.get("personas") or {})
    if len(personas) >= 300 and str(user.id) not in personas:
        return await ctx.send(
            "❌ This server already has 300 user personas — remove some first.",
            ephemeral=True,
        )
    # One dotted path per member: an edit can never rewrite the other members.
    saved = await _ai_save(ctx.guild.id, **{f"personas.{user.id}": instruction[:1000]})
    await ctx.send(
        f"{_saved_mark(saved)} AI behaviour set for {user.mention}.{_saved_suffix(saved)}",
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )


@ai_group.command(
    name="remove_user_persona", description="Remove a member's custom AI behaviour"
)
async def ai_remove_user_persona(ctx: commands.Context, user: discord.Member):
    if not await _require_ai_admin(ctx):
        return
    config = ai_config(ctx.guild.id)
    personas = dict(config.get("personas") or {})
    if str(user.id) not in personas:
        return await ctx.send(f"ℹ️ Nothing was set for {user.mention}.", ephemeral=True)
    saved = await _ai_unset(ctx.guild.id, f"personas.{user.id}")
    await ctx.send(
        f"{_saved_mark(saved)} Custom behaviour removed for {user.mention}.{_saved_suffix(saved)}",
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )


@ai_group.command(
    name="user_persona_list", description="List every per-user AI instruction"
)
async def ai_user_persona_list(ctx: commands.Context):
    if not await _require_ai_admin(ctx):
        return
    personas = ai_config(ctx.guild.id).get("personas") or {}
    if not personas:
        return await ctx.send("ℹ️ No per-user instructions are set.", ephemeral=True)
    lines: List[str] = []
    for user_id, instruction in personas.items():
        member = ctx.guild.get_member(int(user_id)) if user_id.isdigit() else None
        name = member.display_name if member else f"user {user_id}"
        lines.append(f"**{name}** — {instruction[:150]}")
    pages = build_pages(
        "Per-user AI instructions", lines, discord.Color.blurple(), per_page=8
    )
    await send_pages(ctx, pages, ephemeral=True)
