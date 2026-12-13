"""The /starboard group: status, set, threshold, block, ignore, options and
off. Registers the group. Depends on render.
"""

import logging
from typing import Any, Dict, List, Optional

import discord
from discord import app_commands
from discord.ext import commands

from core.permissions import custom_has_permissions, member_has_perms
from core.bot import bot
from features.automations import _parse_emoji_tokens
from features.starboard.render import _starboard_config

log: logging.Logger = logging.getLogger("debt-collector.starboard.commands")


@bot.hybrid_group(
    name="starboard",
    description="Relay popular messages to a highlights channel",
    fallback="status",
)
@commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@custom_has_permissions(manage_guild=True)
async def starboard_group(ctx: commands.Context) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )

    config: Dict[str, Any] = _starboard_config(ctx.guild.id)
    channel: Any = (
        ctx.guild.get_channel(int(config["channel_id"]))
        if config.get("channel_id")
        else None
    )
    blocked: List[str] = [str(e) for e in (config.get("blocked_emojis") or [])]
    ignored: List[str] = [str(c) for c in (config.get("ignored_channels") or [])]

    embed: discord.Embed = discord.Embed(
        title="\u2b50 Starboard",
        colour=(
            discord.Colour.gold() if config.get("enabled") else discord.Colour.greyple()
        ),
    )
    embed.add_field(
        name="State",
        value=(
            f"\U0001f7e2 relaying to {channel.mention}"
            if config.get("enabled") and channel is not None
            else "\u26aa off"
        ),
        inline=False,
    )
    embed.add_field(
        name="Trigger",
        value=(
            f"**any** emoji reaching **{config.get('threshold', 3)}** reactions\n"
            f"author's own reaction counts: "
            f"{'yes' if config.get('self_star') else 'no'}\n"
            f"relay bot messages: {'yes' if config.get('allow_bots') else 'no'}"
        ),
        inline=False,
    )
    embed.add_field(
        name=f"Blocked emojis ({len(blocked)})",
        value=" ".join(blocked[:20]) or "*none*",
        inline=False,
    )
    embed.add_field(
        name=f"Ignored channels ({len(ignored)})",
        value=", ".join(f"<#{c}>" for c in ignored[:15]) or "*none*",
        inline=False,
    )
    embed.set_footer(
        text="Messages are reposted through a webhook using the author's name and avatar"
    )
    await ctx.send(embed=embed, ephemeral=True)


@starboard_group.command(
    name="set", description="Choose the highlights channel and threshold"
)
@custom_has_permissions(manage_guild=True)
@app_commands.describe(
    channel="Where highlighted messages are relayed",
    threshold="How many of any one emoji are needed",
)
async def starboard_set(
    ctx: commands.Context,
    channel: discord.TextChannel,
    threshold: app_commands.Range[int, 1, 100] = 3,
) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )

    permissions: discord.Permissions = channel.permissions_for(ctx.guild.me)
    missing: List[str] = [
        name
        for name, ok in (
            ("Send Messages", permissions.send_messages),
            ("Manage Webhooks", permissions.manage_webhooks),
        )
        if not ok
    ]
    if missing:
        return await ctx.send(
            f"\u274c I need {', '.join(f'**{m}**' for m in missing)} in {channel.mention}. "
            "Manage Webhooks is what lets me repost as the original author.",
            ephemeral=True,
        )

    bot.starboard_webhooks.pop(channel.id, None)
    saved: bool = await bot.settings.push_fields(
        ctx.guild.id,
        {
            "starboard.enabled": True,
            "starboard.channel_id": str(channel.id),
            "starboard.threshold": int(threshold),
            "starboard.webhook_id": None,
            "starboard.webhook_token": None,
        },
    )
    log.info("Starboard set in guild %s by %s.", ctx.guild.id, ctx.author)
    await ctx.send(
        f"\u2705 Starboard on \u2014 any emoji reaching **{threshold}** reactions is "
        f"reposted to {channel.mention} as the original author."
        + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        ephemeral=True,
    )


@starboard_group.command(name="threshold", description="How many reactions are needed")
@custom_has_permissions(manage_guild=True)
@app_commands.describe(count="Reactions of any single emoji required")
async def starboard_threshold(
    ctx: commands.Context, count: app_commands.Range[int, 1, 100]
) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    saved: bool = await bot.settings.push_fields(
        ctx.guild.id, {"starboard.threshold": int(count)}
    )
    await ctx.send(
        f"\u2705 Threshold set to **{int(count)}** reactions."
        + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        ephemeral=True,
    )


@starboard_group.command(
    name="block", description="Stop one emoji from ever triggering"
)
@custom_has_permissions(manage_guild=True)
@app_commands.describe(emoji="Emoji to block, or block again to unblock it")
async def starboard_block(ctx: commands.Context, emoji: str) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )

    tokens: List[str] = _parse_emoji_tokens(emoji)
    if not tokens:
        return await ctx.send(
            "\u274c I couldn't read an emoji in that.", ephemeral=True
        )

    config: Dict[str, Any] = _starboard_config(ctx.guild.id)
    blocked: List[str] = [str(e) for e in (config.get("blocked_emojis") or [])]
    added: List[str] = []
    removed: List[str] = []
    for token in tokens[:10]:
        if token in blocked:
            blocked.remove(token)
            removed.append(token)
        elif len(blocked) < 50:
            blocked.append(token)
            added.append(token)

    saved: bool = await bot.settings.push_fields(
        ctx.guild.id, {"starboard.blocked_emojis": blocked}
    )
    lines: List[str] = []
    if added:
        lines.append("\U0001f6ab Blocked " + " ".join(added))
    if removed:
        lines.append("\u2705 Unblocked " + " ".join(removed))
    await ctx.send(
        "\n".join(lines)
        + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        ephemeral=True,
    )


@starboard_group.command(
    name="ignore", description="Stop watching reactions in a channel"
)
@custom_has_permissions(manage_guild=True)
@app_commands.describe(channel="Channel to ignore, or run again to watch it")
async def starboard_ignore(ctx: commands.Context, channel: discord.TextChannel) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )

    config: Dict[str, Any] = _starboard_config(ctx.guild.id)
    ignored: List[str] = [str(c) for c in (config.get("ignored_channels") or [])]
    if str(channel.id) in ignored:
        ignored.remove(str(channel.id))
        outcome: str = f"\u2705 Watching {channel.mention} again."
    else:
        ignored.append(str(channel.id))
        outcome = f"\U0001f507 Reactions in {channel.mention} will be ignored."

    saved: bool = await bot.settings.push_fields(
        ctx.guild.id, {"starboard.ignored_channels": ignored}
    )
    await ctx.send(
        outcome + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        ephemeral=True,
    )


@starboard_group.command(
    name="options", description="Self-reactions, bot messages, count line"
)
@custom_has_permissions(manage_guild=True)
@app_commands.describe(
    self_star="Count the author's own reaction toward the threshold",
    allow_bots="Also relay messages posted by bots",
    show_count="Post a small line naming the emoji and count under each relay",
)
async def starboard_options(
    ctx: commands.Context,
    self_star: Optional[bool] = None,
    allow_bots: Optional[bool] = None,
    show_count: Optional[bool] = None,
) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )

    fields: Dict[str, Any] = {}
    if self_star is not None:
        fields["starboard.self_star"] = bool(self_star)
    if allow_bots is not None:
        fields["starboard.allow_bots"] = bool(allow_bots)
    if show_count is not None:
        fields["starboard.show_count"] = bool(show_count)
    if not fields:
        return await ctx.send(
            "\u274c Give me at least one option to change.", ephemeral=True
        )

    saved: bool = await bot.settings.push_fields(ctx.guild.id, fields)
    await ctx.send(
        f"\u2705 Updated **{len(fields)}** option(s)."
        + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        ephemeral=True,
    )


@starboard_group.command(name="off", description="Turn the starboard off")
@custom_has_permissions(manage_guild=True)
async def starboard_off(ctx: commands.Context) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    saved: bool = await bot.settings.push_fields(
        ctx.guild.id, {"starboard.enabled": False}
    )
    await ctx.send(
        "\u2705 Starboard turned off. Your channel and settings are kept."
        + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        ephemeral=True,
    )
