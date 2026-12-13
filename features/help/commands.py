"""/help (overview or one command's details) and /commands (the full list).
Registers both commands. Depends on catalog and describe.
"""

from typing import Dict, List, Literal, Optional

import discord
from discord import app_commands
from discord.ext import commands

from utils.pagination import build_pages, send_pages
from core.config import COMMAND_PREFIX
from core.permissions import _can_run
from core.bot import bot
from features.reactions import REACTIONS
from features.help.catalog import CATEGORY_LABELS
from features.help.describe import (
    _category_for,
    _command_name_autocomplete,
    _parameter_lines,
    _permission_note,
    _summary_for,
    _uncategorised_roots,
    _usage_for,
    _visible_commands,
)


@bot.hybrid_command(
    name="help",
    description="Show help, or full usage for one command",
)
@app_commands.describe(command="A command name, e.g. ban, purge user, ai persona")
@app_commands.autocomplete(command=_command_name_autocomplete)
async def help_cmd(ctx: commands.Context, *, command: Optional[str] = None) -> None:
    prefix: str = ctx.clean_prefix or COMMAND_PREFIX

    if command:
        query: str = command.strip().lstrip("/").strip()
        target: Optional[commands.Command] = bot.get_command(query)
        if target is not None and not _can_run(ctx.author, target):
            target = None  # gated commands stay invisible, not merely refused
        if target is None:
            suggestions: List[str] = [
                c.qualified_name
                for c in _visible_commands(ctx.author)
                if query.casefold() in c.qualified_name.casefold()
            ][:6]
            hint: str = (
                "\nDid you mean: " + ", ".join(f"`/{s}`" for s in suggestions)
                if suggestions
                else f"\nRun `{prefix}commands all` to see everything."
            )
            return await ctx.send(
                f"\u274c No command called `{query}`.{hint}", ephemeral=True
            )

        category: str = _category_for(target)
        embed: discord.Embed = discord.Embed(
            title=f"/{target.qualified_name}",
            description=_summary_for(target),
            color=discord.Color.blurple(),
        )
        embed.add_field(
            name="Usage",
            value=f"`{_usage_for(target)}`\n`{prefix}{target.qualified_name} ...`",
            inline=False,
        )

        parameters: List[str] = _parameter_lines(target)
        if parameters:
            embed.add_field(
                name="Options", value="\n".join(parameters)[:1024], inline=False
            )

        if isinstance(target, commands.Group) and target.commands:
            children: List[str] = sorted(
                f"`/{child.qualified_name}` - {_summary_for(child)}"
                for child in target.commands
                if not child.hidden
            )
            embed.add_field(
                name=f"Subcommands ({len(children)})",
                value="\n".join(children)[:1024],
                inline=False,
            )

        if target.aliases:
            embed.add_field(
                name="Aliases",
                value=", ".join(f"`{alias}`" for alias in target.aliases),
                inline=True,
            )
        embed.add_field(name="Permissions", value=_permission_note(target), inline=True)
        embed.add_field(
            name="Category",
            value=CATEGORY_LABELS.get(category, "\U0001f9ea Uncategorised"),
            inline=True,
        )
        embed.set_footer(
            text=f"Works as a slash command and as {prefix}{target.qualified_name}"
        )
        return await ctx.send(embed=embed, ephemeral=True)

    counts: Dict[str, int] = {}
    for entry in _visible_commands(ctx.author):
        key: str = _category_for(entry)
        counts[key] = counts.get(key, 0) + 1

    overview: List[str] = [
        f"{CATEGORY_LABELS[key]} - **{counts.get(key, 0)}** commands"
        for key in CATEGORY_LABELS
        if counts.get(key)
    ]
    stray: int = counts.get("uncategorised", 0)
    if stray:
        overview.append(f"\U0001f9ea Uncategorised - **{stray}** commands")

    embed = discord.Embed(
        title="Help",
        description=(
            "\n".join(overview)
            + f"\n\nEvery command works two ways: as a slash command (`/ban`) "
            f"and as a chat command (`{prefix}ban`).\n"
            f"\u2022 `{prefix}help <command>` - full usage, options and permissions\n"
            f"\u2022 `{prefix}commands <category>` - browse one category\n"
            f"\u2022 `{prefix}commands all` - every command at once"
        ),
        color=discord.Color.blurple(),
    )
    embed.add_field(
        name="Getting started",
        value=(
            f"`{prefix}help ban` - how one command works\n"
            f"`{prefix}set prefix` - change the chat prefix\n"
            f"`{prefix}set modlog` - log moderation to a channel\n"
            f"`{prefix}diagnose` - check the bot is healthy"
        ),
        inline=False,
    )
    embed.set_footer(text=f"{sum(counts.values())} commands available")
    await ctx.send(embed=embed, ephemeral=True)


@bot.hybrid_command(name="commands", description="Browse every command by category")
@app_commands.describe(category="Which category to show (default: overview)")
async def commands_cmd(
    ctx: commands.Context,
    category: Optional[
        Literal[
            "all",
            "moderation",
            "roles",
            "utility",
            "info",
            "config",
            "ai",
            "fun",
            "music",
        ]
    ] = None,
) -> None:
    prefix: str = ctx.clean_prefix or COMMAND_PREFIX
    everything: List[commands.Command] = _visible_commands(ctx.author)

    if category is None:
        counts: Dict[str, int] = {}
        for entry in everything:
            key: str = _category_for(entry)
            counts[key] = counts.get(key, 0) + 1
        lines: List[str] = [
            f"`{prefix}commands {key}` - {CATEGORY_LABELS[key]} ({counts.get(key, 0)})"
            for key in CATEGORY_LABELS
            if counts.get(key)
        ]
        embed: discord.Embed = discord.Embed(
            title="Commands",
            description="\n".join(lines)
            + f"\n\n`{prefix}commands all` - every command\n"
            f"`{prefix}help <command>` - usage for one command",
            color=discord.Color.blurple(),
        )
        embed.set_footer(text=f"{len(everything)} commands available")
        return await ctx.send(embed=embed, ephemeral=True)

    wanted: List[str] = (
        list(CATEGORY_LABELS.keys()) if category == "all" else [str(category)]
    )
    if category == "all":
        stray: List[str] = _uncategorised_roots()
        if stray:
            wanted.append("uncategorised")

    rendered: List[str] = []
    for key in wanted:
        members: List[commands.Command] = [
            entry
            for entry in everything
            if _category_for(entry) == key and entry.parent is None
        ]
        if not members:
            continue

        label: str = CATEGORY_LABELS.get(key, "\U0001f9ea Uncategorised")
        rendered.append(f"__**{label}**__")

        if key == "fun":
            rendered.append(
                "Anime reaction GIFs, each takes an optional member: "
                + ", ".join(f"`/{name}`" for name in sorted(REACTIONS.keys()))
            )
            rendered.append("\u200b")
            continue

        for entry in sorted(members, key=lambda c: c.qualified_name):
            rendered.append(f"`{_usage_for(entry)}`\n\u2003{_summary_for(entry)}")
            if isinstance(entry, commands.Group):
                for child in sorted(entry.commands, key=lambda c: c.qualified_name):
                    if child.hidden:
                        continue
                    rendered.append(
                        f"\u2003\u21b3 `{_usage_for(child)}`\n\u2003\u2003{_summary_for(child)}"
                    )
        rendered.append("\u200b")

    while rendered and rendered[-1] == "\u200b":
        rendered.pop()

    if not rendered:
        return await ctx.send("\u274c Nothing in that category.", ephemeral=True)

    title: str = (
        "All commands"
        if category == "all"
        else CATEGORY_LABELS.get(str(category), "Commands")
    )
    pages = build_pages(
        title,
        rendered,
        discord.Color.blurple(),
        per_page=10,
        footer=f"{prefix}help <command> for full usage and options",
    )
    await send_pages(ctx, pages, ephemeral=True)
