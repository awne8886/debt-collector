"""The /ai command group, its info fallback, /ai setup and /ai status.

Also owns the shared checks used by every AI command: _load_ai_settings (loads the
guild off the event loop; raises PyMongoError if it can't) and _require_ai_admin,
plus the saved/failed message helpers. Depends on features.ai.
"""

import os
from typing import Any, Dict, Literal, Optional

import discord
from discord import app_commands
from discord.ext import commands

from core.permissions import member_has_perms
from core.bot import bot
from features.ai import (
    PROVIDER_KEYS,
    _ai_daily_key,
    _ai_save,
    _ai_word_limit,
    ai_config,
)


# --------------------------------------------------------------------------- #
# /ai command group (admin)
# --------------------------------------------------------------------------- #


async def _load_ai_settings(ctx: commands.Context) -> None:
    """Load the guild off the event loop so ai_config() is a cache hit.

    Raises PyMongoError if the settings can't be read; the global command error
    handler then tells the user to retry, and nothing is written from defaults.
    """
    await bot.settings.fetch_settings(ctx.guild.id, strict=True)


async def _require_ai_admin(ctx: commands.Context) -> bool:
    if not isinstance(ctx.author, discord.Member) or not member_has_perms(
        ctx.author, manage_guild=True
    ):
        await ctx.send("❌ You need the **Manage Server** permission.", ephemeral=True)
        return False
    await _load_ai_settings(ctx)
    return True


def _saved_mark(saved: bool) -> str:
    return "✅" if saved else "⚠️"


def _saved_suffix(saved: bool) -> str:
    return "" if saved else " (database write failed — change is live but not stored)"


@bot.hybrid_group(
    name="ai",
    description="Manage the AI assistant for this server",
    fallback="info",
)
@app_commands.default_permissions(manage_guild=True)
@commands.guild_only()
async def ai_group(ctx: commands.Context):
    if ctx.invoked_subcommand is not None:
        return
    await _load_ai_settings(ctx)
    config = ai_config(ctx.guild.id)
    channels = " ".join(f"<#{c}>" for c in config.get("channels", [])[:10]) or "none"
    await ctx.send(
        f"🤖 AI is **{'enabled' if config['enabled'] else 'disabled'}** in {channels}\n"
        f"Base reply chance **{config['probability']}%** · cooldown **{config['cooldown']:.0f}s**\n"
        f"Use `/ai status` for the full configuration, `/ai setup` to turn it on.",
        ephemeral=True,
    )


@ai_group.command(name="setup", description="Enable or disable the AI in a channel")
@app_commands.describe(
    action="Enable or disable the AI",
    channel="Channel to add/remove (default: this channel)",
    probability="Base percentage chance (0-100) of replying to random messages",
)
async def ai_setup(
    ctx: commands.Context,
    action: Literal["enable", "disable"],
    channel: Optional[discord.TextChannel] = None,
    probability: Optional[app_commands.Range[float, 0.0, 100.0]] = None,
):
    if not await _require_ai_admin(ctx):
        return

    target = channel or ctx.channel
    config = ai_config(ctx.guild.id)
    channels = set(config.get("channels") or [])
    fields: Dict[str, Any] = {}

    if action == "enable":
        channels.add(str(target.id))
        fields["enabled"] = True
        if probability is not None:
            fields["probability"] = float(probability)
    else:
        channels.discard(str(target.id))
        if not channels:
            fields["enabled"] = False

    fields["channels"] = list(channels)
    saved = await _ai_save(ctx.guild.id, **fields)

    detail = ""
    if action == "enable":
        prob = fields.get("probability", config.get("probability"))
        detail = f" Base chance **{prob}%**, cooldown **{config['cooldown']:.0f}s**."
    await ctx.send(
        f"{_saved_mark(saved)} AI {action}d for {target.mention}.{detail}{_saved_suffix(saved)}",
        ephemeral=True,
    )


@ai_group.command(name="status", description="Show the full AI configuration")
async def ai_status(ctx: commands.Context):
    if not await _require_ai_admin(ctx):
        return

    config = ai_config(ctx.guild.id)
    word_limit: int = _ai_word_limit(config)
    word_limit_text: str = f"{word_limit} words" if word_limit else "off"
    embed = discord.Embed(
        title="🤖 AI configuration",
        color=(
            discord.Color.blurple() if config["enabled"] else discord.Color.dark_grey()
        ),
    )
    embed.add_field(
        name="State",
        value=(
            f"{'🟢 enabled' if config['enabled'] else '🔴 disabled'}\n"
            f"Chance **{config['probability']}%** · cooldown **{config['cooldown']:.0f}s**\n"
            f"Max tokens **{config['max_tokens']}** · temperature **{config['temperature']}**\n"
            f"Reply word limit **{word_limit_text}**"
        ),
        inline=False,
    )
    embed.add_field(
        name="Channels",
        value=" ".join(f"<#{c}>" for c in config.get("channels", [])[:20]) or "none",
        inline=False,
    )
    available = [p for p in config["provider_order"] if os.getenv(PROVIDER_KEYS[p])]
    order_text = " → ".join(
        f"**{p}**" if p in available else f"~~{p}~~" for p in config["provider_order"]
    )
    embed.add_field(
        name="Providers",
        value=(
            f"{order_text}\n"
            + "\n".join(
                f"`{p}`: {config['models'].get(p)}" for p in config["provider_order"]
            )
        ),
        inline=False,
    )
    persona = str(config.get("persona") or "")
    embed.add_field(
        name="Persona",
        value=f"```{persona[:500] or 'not set'}```",
        inline=False,
    )
    limit = int(config.get("daily_limit") or 0)
    embed.add_field(
        name="Limits & exclusions",
        value=(
            f"Daily cap: {'unlimited' if limit <= 0 else f'{limit} replies'}"
            f" (used today: {bot.ai_daily.get(_ai_daily_key(ctx.guild.id), 0)})\n"
            f"User personas: {len(config.get('personas') or {})} · "
            f"Channel personas: {len(config.get('channel_personas') or {})}\n"
            f"Opted out: {len(config.get('optout') or [])} · "
            f"Ignored users: {len(config.get('ignored_users') or [])} · "
            f"Ignored roles: {len(config.get('ignored_roles') or [])}"
        ),
        inline=False,
    )
    await ctx.send(embed=embed, ephemeral=True)
