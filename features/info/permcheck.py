"""/permcheck: a member's effective permissions in a channel (PERMCHECK_KEYS
are the ones it shows). Registers the command. Depends on core.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple, Union

import discord
from discord import app_commands
from discord.ext import commands

from core.permissions import member_has_perms
from core.bot import bot


# --------------------------------------------------------------------------- #
# Effective permission resolution
# --------------------------------------------------------------------------- #

PERMCHECK_KEYS: Tuple[str, ...] = (
    "view_channel",
    "send_messages",
    "send_messages_in_threads",
    "embed_links",
    "attach_files",
    "add_reactions",
    "read_message_history",
    "manage_messages",
    "mention_everyone",
    "use_application_commands",
    "connect",
    "speak",
)


@bot.hybrid_command(
    name="permcheck",
    description="Show a member's effective permissions in a channel",
)
@commands.guild_only()
@app_commands.describe(
    member="Whose permissions to resolve (defaults to you)",
    channel="Which channel to resolve against (defaults to here)",
)
async def permcheck_cmd(
    ctx: commands.Context,
    member: Optional[discord.Member] = None,
    channel: Optional[Union[discord.TextChannel, discord.VoiceChannel]] = None,
) -> None:
    target: discord.Member = member or ctx.author
    scope: Any = channel or ctx.channel

    if target.id != ctx.author.id and not member_has_perms(
        ctx.author, manage_roles=True
    ):
        return await ctx.send(
            "\u274c You need **Manage Roles** to inspect another member.",
            ephemeral=True,
        )
    if not isinstance(
        scope, (discord.TextChannel, discord.VoiceChannel, discord.Thread)
    ):
        return await ctx.send("\u274c Pick a text or voice channel.", ephemeral=True)

    resolved: discord.Permissions = scope.permissions_for(target)
    granted: List[str] = []
    denied: List[str] = []
    for key in PERMCHECK_KEYS:
        (granted if getattr(resolved, key, False) else denied).append(
            key.replace("_", " ")
        )

    overwrite_notes: List[str] = []
    overwrites: Dict[Any, discord.PermissionOverwrite] = (
        getattr(scope, "overwrites", {}) or {}
    )
    for holder, overwrite in overwrites.items():
        applies: bool = holder == target or (
            isinstance(holder, discord.Role) and holder in target.roles
        )
        if not applies:
            continue
        allow, deny = overwrite.pair()
        pieces: List[str] = []
        if allow.value:
            pieces.append("+" + ", ".join(name for name, value in allow if value)[:120])
        if deny.value:
            pieces.append("-" + ", ".join(name for name, value in deny if value)[:120])
        if pieces:
            label: str = (
                holder.mention
                if isinstance(holder, discord.Role)
                else "member override"
            )
            overwrite_notes.append(f"{label} {' '.join(pieces)}")

    embed: discord.Embed = discord.Embed(
        title=f"Permissions - {target.display_name}",
        description=f"Resolved in {scope.mention}",
        color=discord.Color.green() if resolved.send_messages else discord.Color.red(),
        timestamp=datetime.now(timezone.utc),
    )
    embed.set_thumbnail(url=target.display_avatar.url)
    embed.add_field(
        name="\u2705 Granted",
        value=", ".join(f"`{name}`" for name in granted) or "none",
        inline=False,
    )
    embed.add_field(
        name="\u274c Denied",
        value=", ".join(f"`{name}`" for name in denied) or "none",
        inline=False,
    )
    embed.add_field(
        name="Top role",
        value=f"{target.top_role.mention} (position {target.top_role.position})",
        inline=True,
    )
    embed.add_field(
        name="Administrator",
        value="yes - overrides everything" if resolved.administrator else "no",
        inline=True,
    )
    if overwrite_notes:
        embed.add_field(
            name="Applicable overwrites",
            value="\n".join(overwrite_notes[:6])[:1024],
            inline=False,
        )
    await ctx.send(
        embed=embed, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
    )
