"""/snipe (last deleted message here), /echoset (turn /echo on or off for the
server) and /echo (make the bot say something). Registers these commands.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Literal, Optional

import discord
from discord import app_commands
from discord.ext import commands

from core.permissions import is_superuser, member_has_perms
from core.bot import bot
from core.helpers import humanize_seconds, sanitize_mass_pings

log: logging.Logger = logging.getLogger("debt-collector.utility.messages")


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #


@bot.hybrid_command(
    name="snipe", description="Show the last deleted message in this channel."
)
@app_commands.default_permissions(manage_messages=True)
@commands.guild_only()
async def snipe(ctx: commands.Context) -> None:
    sniped = bot.snipes.get(ctx.channel.id)
    if sniped is None:
        await ctx.send("❌ Nothing to snipe here.", ephemeral=True)
        return
    embed = discord.Embed(
        description=sniped.content,
        color=discord.Color.orange(),
        timestamp=sniped.created_at,
    )
    embed.set_author(name=sniped.author, icon_url=sniped.author_avatar)
    deleted_ago: str = humanize_seconds(
        (datetime.now(timezone.utc) - sniped.created_at).total_seconds()
    )
    embed.set_footer(text=f"Sent {deleted_ago} ago")
    await ctx.send(embed=embed)


# --------------------------------------------------------------------------- #
@bot.hybrid_command(
    name="echoset", description="Enable or disable the echo feature guild-wide."
)
@app_commands.default_permissions(manage_guild=True)
@commands.guild_only()
@app_commands.describe(state="Turn echo on or off for this server.")
async def echoset(ctx: commands.Context, state: Literal["on", "off"]) -> None:
    if not isinstance(ctx.author, discord.Member) or not member_has_perms(
        ctx.author, manage_guild=True
    ):
        await ctx.send(
            "❌ You need the **Manage Server** permission to change echo settings.",
            ephemeral=True,
        )
        return
    enabled: bool = state == "on"
    saved: bool = await bot.settings.push_settings(ctx.guild.id, {"echoset": enabled})  # type: ignore[union-attr]
    if saved:
        await ctx.send(
            f"📢 Echo is now **{'enabled' if enabled else 'disabled'}** for this server."
        )
    else:
        await ctx.send(
            "⚠️ Echo setting could not be persisted to the database — please try again.",
            ephemeral=True,
        )


@bot.hybrid_command(
    name="echo",
    description="Make the bot say something, optionally in another channel.",
)
@commands.guild_only()
@app_commands.describe(
    channel="Target channel (defaults to the current channel).",
    message="What the bot should say.",
)
async def echo(
    ctx: commands.Context,
    channel: Optional[discord.TextChannel] = None,
    *,
    message: Optional[str] = None,
) -> None:
    guild: Optional[discord.Guild] = ctx.guild
    if guild is None or not isinstance(ctx.author, discord.Member):
        await ctx.send("❌ This command only works inside a server.", ephemeral=True)
        return
    if not message or not message.strip():
        await ctx.send("❌ You must provide a message to echo.", ephemeral=True)
        return

    settings: Dict[str, Any] = await bot.settings.fetch_settings(guild.id)
    if not settings.get("echoset", False):
        await ctx.send(
            "❌ Echo is disabled on this server. An admin can enable it with `/echoset on`.",
            ephemeral=True,
        )
        return

    actor: discord.Member = ctx.author
    target: discord.TextChannel = channel or ctx.channel  # type: ignore[assignment]
    if not isinstance(target, discord.TextChannel):
        await ctx.send("❌ Echo only works in text channels.", ephemeral=True)
        return

    if not is_superuser(actor) and not target.permissions_for(actor).send_messages:
        await ctx.send(
            f"❌ You can't send messages in {target.mention}, so you can't echo there.",
            ephemeral=True,
        )
        return

    # Anti-ping logic: strip @everyone/@here unless the invoker is privileged.
    privileged: bool = (
        is_superuser(actor)
        or actor.guild_permissions.administrator
        or actor.guild_permissions.mention_everyone
    )
    payload: str = message if privileged else sanitize_mass_pings(message)
    allowed: discord.AllowedMentions = discord.AllowedMentions(
        everyone=privileged, roles=privileged, users=True
    )

    try:
        await target.send(payload[:2000], allowed_mentions=allowed)
    except discord.Forbidden:
        await ctx.send(
            f"❌ I don't have permission to send messages in {target.mention}.",
            ephemeral=True,
        )
        return
    except discord.HTTPException as exc:
        log.error("Echo send failed: %s", exc)
        await ctx.send("⚠️ Echo failed due to a Discord API error.", ephemeral=True)
        return

    if ctx.interaction is not None:
        await ctx.send(f"✅ Echoed to {target.mention}.", ephemeral=True)
    else:
        # Prefix invocation: delete the triggering message after execution.
        try:
            await ctx.message.delete()
        except (discord.Forbidden, discord.NotFound):
            pass
