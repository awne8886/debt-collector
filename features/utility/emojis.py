"""/emojis (list the server's emojis) and /steal (copy emojis from a message
or link into this server, up to STEAL_MAX). Registers both commands.
"""

import re
from typing import List, Optional, Tuple

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from utils.pagination import build_pages, send_pages
from core.permissions import member_has_perms
from core.bot import bot


# --------------------------------------------------------------------------- #
# Emoji tools
# --------------------------------------------------------------------------- #

CUSTOM_EMOJI_RE = re.compile(r"<(a?):([A-Za-z0-9_]{2,32}):(\d+)>")
STEAL_MAX: int = 5


@bot.hybrid_command(name="emojis", description="List this server's custom emojis")
@commands.guild_only()
async def emojis_cmd(ctx: commands.Context):
    guild_emojis = sorted(
        ctx.guild.emojis, key=lambda e: (e.animated, e.name.casefold())
    )
    if not guild_emojis:
        return await ctx.send("This server has no custom emojis.", ephemeral=True)

    lines: List[str] = []
    group: Optional[bool] = None
    for emoji in guild_emojis:
        if emoji.animated != group:
            group = emoji.animated
            lines.append(f"__**{'Animated' if group else 'Static'}**__")
        lines.append(f"{emoji} `:{emoji.name}:`")

    static_count: int = sum(1 for e in guild_emojis if not e.animated)
    animated_count: int = len(guild_emojis) - static_count
    limit: int = ctx.guild.emoji_limit
    pages = build_pages(
        f"Emojis in {ctx.guild.name}",
        lines,
        discord.Color.blurple(),
        per_page=16,
        footer=f"{static_count}/{limit} static · {animated_count}/{limit} animated",
    )
    await send_pages(ctx, pages)


@bot.hybrid_command(name="steal", description="Copy custom emojis into this server")
@app_commands.default_permissions(manage_emojis=True)
@commands.guild_only()
@app_commands.describe(
    emojis="One or more custom emojis to copy (up to 5)",
    name="Rename — only used when copying a single emoji",
)
async def steal_cmd(ctx: commands.Context, emojis: str, name: Optional[str] = None):
    if not member_has_perms(ctx.author, manage_emojis=True):
        return await ctx.send(
            "❌ You need the **Manage Expressions** permission.", ephemeral=True
        )
    if not ctx.guild.me.guild_permissions.manage_emojis:
        return await ctx.send(
            "❌ I need the **Manage Expressions** permission to add emojis.",
            ephemeral=True,
        )

    found: List[Tuple[str, str, str]] = CUSTOM_EMOJI_RE.findall(emojis)
    if not found:
        return await ctx.send(
            "❌ No custom emoji found there. Paste the emoji itself — standard Unicode "
            "emoji can't be copied.",
            ephemeral=True,
        )
    found = found[:STEAL_MAX]

    limit: int = ctx.guild.emoji_limit
    static_used: int = sum(1 for e in ctx.guild.emojis if not e.animated)
    animated_used: int = sum(1 for e in ctx.guild.emojis if e.animated)

    await ctx.defer(ephemeral=True)
    session: Optional[aiohttp.ClientSession] = bot.http_session
    results: List[str] = []

    for animated_flag, emoji_name, emoji_id in found:
        animated: bool = animated_flag == "a"
        if animated and animated_used >= limit:
            results.append(f"⚠️ `{emoji_name}` — animated slots are full ({limit}).")
            continue
        if not animated and static_used >= limit:
            results.append(f"⚠️ `{emoji_name}` — static slots are full ({limit}).")
            continue

        raw_name: str = name if (name and len(found) == 1) else emoji_name
        target_name: str = re.sub(r"[^A-Za-z0-9_]", "", raw_name)[:32]
        if len(target_name) < 2:
            target_name = "stolen_emoji"

        url: str = (
            f"https://cdn.discordapp.com/emojis/{emoji_id}.{'gif' if animated else 'png'}"
        )
        try:
            if session is None or session.closed:
                results.append(f"❌ `{emoji_name}` — no network session available.")
                continue
            async with session.get(
                url, timeout=aiohttp.ClientTimeout(total=10.0)
            ) as resp:
                if resp.status != 200:
                    results.append(f"❌ `{emoji_name}` — couldn't download it.")
                    continue
                payload: bytes = await resp.read()
            created = await ctx.guild.create_custom_emoji(
                name=target_name, image=payload, reason=f"Stolen by {ctx.author}"
            )
        except discord.HTTPException as exc:
            bot.log_error("steal", exc)
            results.append(f"❌ `{emoji_name}` — Discord rejected it ({exc.status}).")
            continue
        except Exception as exc:
            bot.log_error("steal", exc)
            results.append(f"❌ `{emoji_name}` — {type(exc).__name__}.")
            continue

        if animated:
            animated_used += 1
        else:
            static_used += 1
        results.append(f"✅ {created} added as `:{created.name}:`")

    await ctx.send("\n".join(results)[:2000], ephemeral=True)
