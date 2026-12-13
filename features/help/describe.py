"""How /help sees commands: the ones a member may run, their category,
summary, usage, permission note and parameter lines, the name autocomplete, and
_uncategorised_roots (checked at startup by features.pipeline). Registers nothing.
Depends on catalog.
"""

from typing import Dict, List, Optional

import discord
from discord import app_commands
from discord.ext import commands

from core.permissions import _can_run, _required_permissions
from core.bot import bot
from features.reactions import REACTIONS
from features.help.catalog import COMMAND_CATEGORY, COMMAND_SUMMARY


def _visible_commands(
    user: Optional[discord.abc.User] = None,
) -> List[commands.Command]:
    """Registered commands, deduplicated and sorted.

    When a user is supplied, commands gated behind permissions they lack are
    omitted entirely - they never appear in help, listings or autocomplete.
    """
    seen: Dict[str, commands.Command] = {}
    for command in bot.walk_commands():
        if command.hidden:
            continue
        if user is not None and not _can_run(user, command):
            continue
        seen[command.qualified_name] = command
    return sorted(seen.values(), key=lambda c: c.qualified_name)


def _category_for(command: commands.Command) -> str:
    root: str = command.qualified_name.split(" ")[0]
    if root in REACTIONS:
        return "fun"
    return COMMAND_CATEGORY.get(root, "uncategorised")


def _uncategorised_roots() -> List[str]:
    """Root commands with no category. Empty is the healthy state."""
    return sorted(
        {
            command.qualified_name
            for command in _visible_commands()
            if command.parent is None and _category_for(command) == "uncategorised"
        }
    )


def _summary_for(command: commands.Command) -> str:
    return (
        COMMAND_SUMMARY.get(command.qualified_name)
        or command.description
        or command.short_doc
        or "No description."
    )


def _usage_for(command: commands.Command) -> str:
    parts: List[str] = [f"/{command.qualified_name}"]
    for name, parameter in command.clean_params.items():
        parts.append(f"<{name}>" if parameter.required else f"[{name}]")
    return " ".join(parts)


def _permission_note(command: commands.Command) -> str:
    """Human-readable form of the command's permission gate."""
    perms: Optional[discord.Permissions] = _required_permissions(command)
    if perms is None:
        return "Anyone can use this"
    names: List[str] = [
        name.replace("_", " ").title() for name, value in perms if value
    ]
    return "Requires " + ", ".join(f"**{name}**" for name in names)


def _parameter_lines(command: commands.Command) -> List[str]:
    described: Dict[str, str] = {}
    choices: Dict[str, List[str]] = {}
    app_command = getattr(command, "app_command", None)
    for parameter in getattr(app_command, "parameters", None) or []:
        described[parameter.name] = parameter.description or ""
        if parameter.choices:
            choices[parameter.name] = [
                str(choice.value) for choice in parameter.choices
            ]

    lines: List[str] = []
    for name, parameter in command.clean_params.items():
        flag: str = "required" if parameter.required else "optional"
        text: str = described.get(name, "")
        detail: str = f"`{name}` ({flag})"
        if text:
            detail += f" - {text}"
        options: List[str] = choices.get(name, [])
        if options:
            detail += "\n\u2003choices: " + ", ".join(f"`{o}`" for o in options[:12])
        default = getattr(parameter, "displayed_default", None)
        if not parameter.required and default not in (None, "", "None"):
            detail += f"\n\u2003default: `{default}`"
        lines.append(detail)
    return lines


async def _command_name_autocomplete(
    interaction: discord.Interaction, current: str
) -> List[app_commands.Choice[str]]:
    needle: str = (current or "").casefold().lstrip("/")
    matches: List[str] = [
        command.qualified_name
        for command in _visible_commands(interaction.user)
        if needle in command.qualified_name.casefold()
    ]
    matches.sort(key=lambda n: (not n.casefold().startswith(needle), len(n), n))
    return [app_commands.Choice(name=f"/{name}", value=name) for name in matches[:25]]
