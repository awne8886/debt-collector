"""The /autoreact group: list, add, remove and clear auto-reaction triggers.
Registers the group. Depends on autoreact_rules.
"""

import logging
from typing import Any, Dict, List, Literal, Optional

import discord
from discord import app_commands
from discord.ext import commands

from utils.pagination import build_pages, send_pages
from core.permissions import custom_has_permissions, member_has_perms
from core.bot import bot
from features.automations.autoreact_rules import (
    AUTOREACT_MAX_EMOJIS,
    AUTOREACT_MAX_TRIGGERS,
    _AUTOREACT_PATTERN_CACHE,
    _autoreact_trigger_autocomplete,
    _autoreact_triggers,
    _emoji_is_usable,
    _parse_emoji_tokens,
)

log: logging.Logger = logging.getLogger("debt-collector.automations.autoreact")


@bot.hybrid_group(
    name="autoreact",
    description="React with chosen emojis when a message contains a trigger",
    fallback="list",
)
@app_commands.default_permissions(manage_guild=True)
@commands.guild_only()
async def autoreact_group(ctx: commands.Context) -> None:
    triggers: Dict[str, Dict[str, Any]] = _autoreact_triggers(ctx.guild.id)
    if not triggers:
        return await ctx.send(
            "\U0001f4ed No autoreact triggers yet.\n"
            f"Add one with `{ctx.clean_prefix}autoreact add <trigger> <emojis> [mode]`.",
            ephemeral=True,
        )

    lines: List[str] = []
    for trigger in sorted(triggers):
        spec: Dict[str, Any] = triggers[trigger]
        note: str = (
            "whole word only"
            if spec["mode"] == "word"
            else "anywhere, even inside words"
        )
        lines.append(
            f"**{discord.utils.escape_markdown(trigger)}** \u2192 {' '.join(spec['emojis'])}\n"
            f"\u2003matches: {note}"
        )

    pages = build_pages(
        f"Autoreact \u00b7 {len(triggers)} trigger(s)",
        lines,
        discord.Color.blurple(),
        per_page=10,
        footer=f"{ctx.clean_prefix}autoreact add / remove / clear",
    )
    await send_pages(ctx, pages, ephemeral=True)


@autoreact_group.command(
    name="add",
    description="Add a trigger and the emojis to react with",
)
@custom_has_permissions(manage_guild=True)
@app_commands.describe(
    trigger="Text to watch for. Wrap in quotes for more than one word.",
    emojis="One or more emojis, run together or space separated (max 5)",
    mode="word = only as a standalone word · anywhere = also inside longer words",
)
async def autoreact_add(
    ctx: commands.Context,
    trigger: str,
    emojis: str,
    mode: Literal["word", "anywhere"] = "word",
) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission for this.", ephemeral=True
        )

    clean_trigger: str = trigger.strip()[:100]
    if not clean_trigger:
        return await ctx.send("\u274c Give me a trigger to watch for.", ephemeral=True)

    parsed: List[str] = _parse_emoji_tokens(emojis)
    if not parsed:
        return await ctx.send(
            "\u274c I couldn't find any emojis in that. Pass them like "
            "`\U0001f44b\U0001f389` or `\U0001f44b \U0001f389`.",
            ephemeral=True,
        )

    usable: List[str] = [token for token in parsed if _emoji_is_usable(token)]
    rejected: List[str] = [token for token in parsed if token not in usable]
    if not usable:
        return await ctx.send(
            "\u274c I can't use those emojis \u2014 custom ones must be from a server I'm in.",
            ephemeral=True,
        )

    triggers: Dict[str, Dict[str, Any]] = _autoreact_triggers(ctx.guild.id)
    existing: Optional[Dict[str, Any]] = triggers.get(clean_trigger)
    if existing is None and len(triggers) >= AUTOREACT_MAX_TRIGGERS:
        return await ctx.send(
            f"\u274c This server already has {AUTOREACT_MAX_TRIGGERS} triggers. "
            f"Remove one first with `{ctx.clean_prefix}autoreact remove`.",
            ephemeral=True,
        )

    merged: List[str] = list((existing or {}).get("emojis") or [])
    added: List[str] = []
    for token in usable:
        if token in merged:
            continue
        if len(merged) >= AUTOREACT_MAX_EMOJIS:
            break
        merged.append(token)
        added.append(token)

    triggers[clean_trigger] = {"emojis": merged, "mode": mode}
    saved: bool = await bot.settings.push_fields(
        ctx.guild.id, {"autoreact.triggers": triggers}
    )
    _AUTOREACT_PATTERN_CACHE.pop((clean_trigger, "word"), None)
    _AUTOREACT_PATTERN_CACHE.pop((clean_trigger, "anywhere"), None)

    log.info(
        "Autoreact trigger %r set in guild %s by %s (mode=%s, %d emoji).",
        clean_trigger,
        ctx.guild.id,
        ctx.author,
        mode,
        len(merged),
    )

    note: str = (
        "will fire only as a standalone word"
        if mode == "word"
        else "will fire anywhere, even inside longer words"
    )
    detail: str = ""
    if not added and existing is not None:
        detail = (
            "\nThose emojis were already on this trigger; the match mode was updated."
        )
    elif len(added) < len(usable):
        detail = f"\nStopped at the {AUTOREACT_MAX_EMOJIS}-emoji limit for one trigger."
    if rejected:
        detail += f"\n\u26a0\ufe0f Skipped {len(rejected)} emoji I can't access."
    if not saved:
        detail += (
            "\n\u26a0\ufe0f Saved in memory only \u2014 the database write failed."
        )

    await ctx.send(
        f"\u2705 **{discord.utils.escape_markdown(clean_trigger)}** \u2192 "
        f"{' '.join(merged)}\nIt {note}.{detail}",
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )


@autoreact_group.command(
    name="remove",
    description="Remove one emoji from a trigger, or the whole trigger",
)
@custom_has_permissions(manage_guild=True)
@app_commands.describe(
    trigger="Which trigger to change",
    emoji="Leave empty to delete the trigger entirely",
)
@app_commands.autocomplete(trigger=_autoreact_trigger_autocomplete)
async def autoreact_remove(
    ctx: commands.Context,
    trigger: str,
    emoji: Optional[str] = None,
) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission for this.", ephemeral=True
        )

    triggers: Dict[str, Dict[str, Any]] = _autoreact_triggers(ctx.guild.id)
    key: str = trigger.strip()
    if key not in triggers:
        match: Optional[str] = next(
            (t for t in triggers if t.casefold() == key.casefold()), None
        )
        if match is None:
            return await ctx.send(
                f"\u274c No trigger called **{discord.utils.escape_markdown(key[:60])}**.",
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        key = match

    if emoji is None:
        triggers.pop(key, None)
        outcome: str = (
            f"\U0001f5d1\ufe0f Removed the trigger **{discord.utils.escape_markdown(key)}**."
        )
    else:
        wanted: List[str] = _parse_emoji_tokens(emoji)
        remaining: List[str] = [
            token for token in triggers[key]["emojis"] if token not in wanted
        ]
        if len(remaining) == len(triggers[key]["emojis"]):
            return await ctx.send(
                "\u274c That emoji isn't on this trigger. Current: "
                + " ".join(triggers[key]["emojis"]),
                ephemeral=True,
            )
        if remaining:
            triggers[key]["emojis"] = remaining
            outcome = (
                f"\u2705 **{discord.utils.escape_markdown(key)}** \u2192 "
                + " ".join(remaining)
            )
        else:
            triggers.pop(key, None)
            outcome = (
                f"\U0001f5d1\ufe0f That was the last emoji, so the trigger "
                f"**{discord.utils.escape_markdown(key)}** was removed."
            )

    saved: bool = await bot.settings.push_fields(
        ctx.guild.id, {"autoreact.triggers": triggers}
    )
    _AUTOREACT_PATTERN_CACHE.pop((key, "word"), None)
    _AUTOREACT_PATTERN_CACHE.pop((key, "anywhere"), None)
    log.info(
        "Autoreact trigger %r edited in guild %s by %s.", key, ctx.guild.id, ctx.author
    )

    await ctx.send(
        outcome + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )


@autoreact_group.command(name="clear", description="Delete every autoreact trigger")
@custom_has_permissions(manage_guild=True)
async def autoreact_clear(ctx: commands.Context) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission for this.", ephemeral=True
        )

    count: int = len(_autoreact_triggers(ctx.guild.id))
    if not count:
        return await ctx.send(
            "\u2705 There were no autoreact triggers.", ephemeral=True
        )

    saved: bool = await bot.settings.push_fields(
        ctx.guild.id, {"autoreact.triggers": {}}
    )
    _AUTOREACT_PATTERN_CACHE.clear()
    log.info(
        "Autoreact cleared in guild %s by %s (%d triggers).",
        ctx.guild.id,
        ctx.author,
        count,
    )
    await ctx.send(
        f"\U0001f9f9 Removed **{count}** autoreact trigger(s)."
        + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        ephemeral=True,
    )
