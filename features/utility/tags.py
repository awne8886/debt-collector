"""The /tag group: show (the fallback), add, remove and list saved snippets
anyone can call up. Registers the group.
"""

from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from utils.pagination import build_pages, send_pages
from core.permissions import member_has_perms
from core.bot import bot
from core.helpers import sanitize_mass_pings


# --------------------------------------------------------------------------- #
# Tags (custom saved responses)
# --------------------------------------------------------------------------- #


@bot.hybrid_group(
    name="tag", description="Saved snippets anyone can call up", fallback="show"
)
@commands.guild_only()
@app_commands.describe(name="Tag to show")
async def tag_group(ctx: commands.Context, name: Optional[str] = None):
    if ctx.invoked_subcommand is not None:
        return
    tags = (await bot.settings.fetch_settings(ctx.guild.id)).get("tags") or {}
    if not name:
        return await ctx.send(
            "Available tags: "
            + (", ".join(f"`{t}`" for t in sorted(tags)[:50]) or "none yet"),
            ephemeral=True,
        )
    content = tags.get(name.lower())
    if not content:
        return await ctx.send(f"❌ No tag called `{name}`.", ephemeral=True)
    await ctx.send(
        sanitize_mass_pings(str(content))[:2000],
        allowed_mentions=discord.AllowedMentions.none(),
    )


@tag_group.command(name="add", description="Create or overwrite a tag")
@app_commands.describe(name="Tag name", content="What it should say")
async def tag_add(ctx: commands.Context, name: str, *, content: str):
    if not member_has_perms(ctx.author, manage_messages=True):
        return await ctx.send(
            "❌ You need the **Manage Messages** permission.", ephemeral=True
        )
    tags = dict((await bot.settings.fetch_settings(ctx.guild.id)).get("tags") or {})
    if len(tags) >= 200 and name.lower() not in tags:
        return await ctx.send("❌ This server already has 200 tags.", ephemeral=True)
    tags[name.lower()[:50]] = content[:1800]
    saved = await bot.settings.push_fields(ctx.guild.id, {"tags": tags})
    await ctx.send(
        f"{'✅' if saved else '⚠️'} Tag `{name.lower()[:50]}` saved.", ephemeral=True
    )


@tag_group.command(name="remove", description="Delete a tag")
async def tag_remove(ctx: commands.Context, name: str):
    if not member_has_perms(ctx.author, manage_messages=True):
        return await ctx.send(
            "❌ You need the **Manage Messages** permission.", ephemeral=True
        )
    tags = dict((await bot.settings.fetch_settings(ctx.guild.id)).get("tags") or {})
    if tags.pop(name.lower(), None) is None:
        return await ctx.send(f"❌ No tag called `{name}`.", ephemeral=True)
    saved = await bot.settings.push_fields(ctx.guild.id, {"tags": tags})
    await ctx.send(
        f"{'✅' if saved else '⚠️'} Tag `{name.lower()}` deleted.", ephemeral=True
    )


@tag_group.command(name="list", description="List every tag in this server")
async def tag_list(ctx: commands.Context):
    tags = (await bot.settings.fetch_settings(ctx.guild.id)).get("tags") or {}
    if not tags:
        return await ctx.send(
            "ℹ️ No tags yet — add one with `/tag add`.", ephemeral=True
        )
    lines = [
        f"`{name}` — {str(content)[:100]}" for name, content in sorted(tags.items())
    ]
    pages = build_pages("Tags", lines, discord.Color.blurple(), per_page=10)
    await send_pages(ctx, pages, ephemeral=True)
