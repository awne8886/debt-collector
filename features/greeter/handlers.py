"""The implementation shared by /welcomer and /leaver: status, set, message,
style, test and off, each taking which greeter ("welcome" or "goodbye") to edit.
Registers nothing. Depends on render.
"""

import logging
from typing import Any, Dict, Optional

import discord
from discord.ext import commands

from core.bot import bot
from features.greeter.render import (
    GREETER_KEYS,
    _format_member_message,
    _greeter_config,
    _render_greeter,
)

log: logging.Logger = logging.getLogger("debt-collector.greeter.handlers")


async def _greeter_status(ctx: commands.Context, key: str) -> None:
    meta: Dict[str, str] = GREETER_KEYS[key]
    config: Dict[str, Any] = _greeter_config(ctx.guild.id, key)
    channel: Any = (
        ctx.guild.get_channel(int(config["channel_id"]))
        if config.get("channel_id")
        else None
    )

    embed: discord.Embed = discord.Embed(
        title=f"{meta['icon']} {meta['label']}",
        colour=(
            discord.Colour.green()
            if config.get("enabled")
            else discord.Colour.greyple()
        ),
    )
    embed.add_field(
        name="State",
        value=(
            f"\U0001f7e2 posting in {channel.mention}"
            if config.get("enabled") and channel is not None
            else "\u26aa off"
        ),
        inline=False,
    )
    embed.add_field(
        name="Style",
        value=(
            f"embed: {'on' if config.get('embed') else 'off'}\n"
            f"thumbnail: {'on' if config.get('thumbnail') else 'off'}\n"
            + (
                f"ping on join: {'on' if config.get('ping') else 'off'}"
                if key == "welcome"
                else ""
            )
        ).strip(),
        inline=True,
    )
    embed.add_field(
        name="Message",
        value=f"```{str(config.get('message') or meta['default'])[:400]}```",
        inline=False,
    )
    if key == "welcome" and config.get("dm_message"):
        embed.add_field(
            name="Also DMs them",
            value=f"```{str(config['dm_message'])[:300]}```",
            inline=False,
        )
    embed.set_footer(
        text=f"{ctx.clean_prefix}{meta['command']} test to preview it on yourself"
    )
    await ctx.send(embed=embed, ephemeral=True)


async def _greeter_set(
    ctx: commands.Context,
    key: str,
    channel: discord.TextChannel,
    message: Optional[str],
) -> None:
    meta: Dict[str, str] = GREETER_KEYS[key]
    permissions: discord.Permissions = channel.permissions_for(ctx.guild.me)
    if not permissions.send_messages:
        return await ctx.send(
            f"\u274c I can't send messages in {channel.mention}.", ephemeral=True
        )

    fields: Dict[str, Any] = {
        f"{key}.channel_id": str(channel.id),
        f"{key}.enabled": True,
    }
    if message:
        fields[f"{key}.message"] = message[:1000]
    saved: bool = await bot.settings.push_fields(ctx.guild.id, fields)
    log.info(
        "%s channel set in guild %s by %s.", meta["label"], ctx.guild.id, ctx.author
    )

    await ctx.send(
        f"\u2705 {meta['label']} is on \u2014 messages post in {channel.mention} "
        f"when someone {meta['event']}."
        + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        ephemeral=True,
    )


async def _greeter_message(
    ctx: commands.Context, key: str, message: Optional[str]
) -> None:
    meta: Dict[str, str] = GREETER_KEYS[key]
    text: str = (message or meta["default"])[:1000]
    saved: bool = await bot.settings.push_fields(ctx.guild.id, {f"{key}.message": text})
    preview: str = _format_member_message(text, ctx.author)
    await ctx.send(
        f"\u2705 {meta['label']} message updated.\n**Preview:** {preview[:500]}"
        + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )


async def _greeter_style(
    ctx: commands.Context,
    key: str,
    embed_mode: Optional[bool],
    title: Optional[str],
    colour: Optional[str],
    image: Optional[str],
    thumbnail: Optional[bool],
    ping: Optional[bool],
) -> None:
    fields: Dict[str, Any] = {}
    if embed_mode is not None:
        fields[f"{key}.embed"] = bool(embed_mode)
    if title is not None:
        fields[f"{key}.title"] = title[:200]
    if thumbnail is not None:
        fields[f"{key}.thumbnail"] = bool(thumbnail)
    if ping is not None and key == "welcome":
        fields[f"{key}.ping"] = bool(ping)
    if image is not None:
        if image and not image.startswith("http"):
            return await ctx.send(
                "\u274c The image must be a direct URL.", ephemeral=True
            )
        fields[f"{key}.image"] = image[:400]
    if colour is not None:
        cleaned: str = colour.strip().lstrip("#")
        try:
            int(cleaned, 16)
        except ValueError:
            return await ctx.send(
                "\u274c Give me a hex colour like `5865F2`.", ephemeral=True
            )
        fields[f"{key}.color"] = cleaned[:6]

    if not fields:
        return await ctx.send(
            "\u274c Give me at least one thing to change.", ephemeral=True
        )
    saved: bool = await bot.settings.push_fields(ctx.guild.id, fields)
    await ctx.send(
        f"\u2705 Updated **{len(fields)}** style setting(s)."
        + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        ephemeral=True,
    )


async def _greeter_test(ctx: commands.Context, key: str) -> None:
    meta: Dict[str, str] = GREETER_KEYS[key]
    config: Dict[str, Any] = _greeter_config(ctx.guild.id, key)
    content, embed = _render_greeter(config, ctx.author, key)
    await ctx.send(
        content=f"**Preview \u2014 {meta['label']}**\n{content}".strip(),
        embed=embed,
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )


async def _greeter_off(ctx: commands.Context, key: str) -> None:
    meta: Dict[str, str] = GREETER_KEYS[key]
    saved: bool = await bot.settings.push_fields(
        ctx.guild.id, {f"{key}.enabled": False}
    )
    await ctx.send(
        f"\u2705 {meta['label']} turned off. Your message and styling are kept."
        + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        ephemeral=True,
    )
