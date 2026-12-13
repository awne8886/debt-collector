"""The /welcomer and /leaver command groups (thin wrappers over handlers).
Registers both groups. Depends on handlers.
"""

from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from core.permissions import custom_has_permissions, member_has_perms
from core.bot import bot
from features.greeter.render import GREETER_PLACEHOLDERS, _format_member_message
from features.greeter.handlers import (
    _greeter_message,
    _greeter_off,
    _greeter_set,
    _greeter_status,
    _greeter_style,
    _greeter_test,
)


@bot.hybrid_group(
    name="welcomer",
    description="Greet members when they join",
    fallback="status",
)
@app_commands.default_permissions(manage_guild=True)
@commands.guild_only()
@custom_has_permissions(manage_guild=True)
async def welcomer_group(ctx: commands.Context) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    await _greeter_status(ctx, "welcome")


@welcomer_group.command(
    name="set", description="Choose the channel joins are announced in"
)
@custom_has_permissions(manage_guild=True)
@app_commands.describe(
    channel="Where to post the greeting",
    message=f"Optional greeting text. Placeholders: {GREETER_PLACEHOLDERS}",
)
async def welcomer_set(
    ctx: commands.Context,
    channel: discord.TextChannel,
    *,
    message: Optional[str] = None,
) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    await _greeter_set(ctx, "welcome", channel, message)


@welcomer_group.command(name="message", description="Set the join greeting text")
@custom_has_permissions(manage_guild=True)
@app_commands.describe(
    message=f"Leave empty to restore the default. {GREETER_PLACEHOLDERS}"
)
async def welcomer_message(
    ctx: commands.Context, *, message: Optional[str] = None
) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    await _greeter_message(ctx, "welcome", message)


@welcomer_group.command(
    name="style", description="Embed, colour, image and ping options"
)
@custom_has_permissions(manage_guild=True)
@app_commands.describe(
    embed="Send as an embed instead of plain text",
    title="Embed title",
    colour="Hex colour, e.g. 5865F2",
    image="Direct image URL for the embed banner",
    thumbnail="Show the member's avatar as the thumbnail",
    ping="Mention the member so they get a notification",
)
async def welcomer_style(
    ctx: commands.Context,
    embed: Optional[bool] = None,
    title: Optional[str] = None,
    colour: Optional[str] = None,
    image: Optional[str] = None,
    thumbnail: Optional[bool] = None,
    ping: Optional[bool] = None,
) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    await _greeter_style(ctx, "welcome", embed, title, colour, image, thumbnail, ping)


@welcomer_group.command(name="dm", description="Also DM new members a private message")
@custom_has_permissions(manage_guild=True)
@app_commands.describe(message="Leave empty to stop DMing new members")
async def welcomer_dm(ctx: commands.Context, *, message: Optional[str] = None) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    saved: bool = await bot.settings.push_fields(
        ctx.guild.id, {"welcome.dm_message": (message or "")[:1000]}
    )
    body: str = (
        f"\u2705 New members will also be DMed:\n{_format_member_message(message, ctx.author)[:500]}"
        if message
        else "\u2705 Welcome DMs turned off."
    )
    await ctx.send(
        body + ("" if saved else "\n\u26a0\ufe0f The database write failed."),
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )


@welcomer_group.command(name="test", description="Preview the greeting on yourself")
@custom_has_permissions(manage_guild=True)
async def welcomer_test(ctx: commands.Context) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    await _greeter_test(ctx, "welcome")


@welcomer_group.command(name="off", description="Stop announcing joins")
@custom_has_permissions(manage_guild=True)
async def welcomer_off(ctx: commands.Context) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    await _greeter_off(ctx, "welcome")


@bot.hybrid_group(
    name="leaver",
    description="Announce members when they leave",
    fallback="status",
)
@app_commands.default_permissions(manage_guild=True)
@commands.guild_only()
@custom_has_permissions(manage_guild=True)
async def leaver_group(ctx: commands.Context) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    await _greeter_status(ctx, "goodbye")


@leaver_group.command(
    name="set", description="Choose the channel leaves are announced in"
)
@custom_has_permissions(manage_guild=True)
@app_commands.describe(
    channel="Where to post the farewell",
    message=f"Optional farewell text. Placeholders: {GREETER_PLACEHOLDERS}",
)
async def leaver_set(
    ctx: commands.Context,
    channel: discord.TextChannel,
    *,
    message: Optional[str] = None,
) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    await _greeter_set(ctx, "goodbye", channel, message)


@leaver_group.command(name="message", description="Set the leave announcement text")
@custom_has_permissions(manage_guild=True)
@app_commands.describe(
    message=f"Leave empty to restore the default. {GREETER_PLACEHOLDERS}"
)
async def leaver_message(
    ctx: commands.Context, *, message: Optional[str] = None
) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    await _greeter_message(ctx, "goodbye", message)


@leaver_group.command(name="style", description="Embed, colour and image options")
@custom_has_permissions(manage_guild=True)
@app_commands.describe(
    embed="Send as an embed instead of plain text",
    title="Embed title",
    colour="Hex colour, e.g. ED4245",
    image="Direct image URL for the embed banner",
    thumbnail="Show the member's avatar as the thumbnail",
)
async def leaver_style(
    ctx: commands.Context,
    embed: Optional[bool] = None,
    title: Optional[str] = None,
    colour: Optional[str] = None,
    image: Optional[str] = None,
    thumbnail: Optional[bool] = None,
) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    await _greeter_style(ctx, "goodbye", embed, title, colour, image, thumbnail, None)


@leaver_group.command(name="test", description="Preview the farewell on yourself")
@custom_has_permissions(manage_guild=True)
async def leaver_test(ctx: commands.Context) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    await _greeter_test(ctx, "goodbye")


@leaver_group.command(name="off", description="Stop announcing leaves")
@custom_has_permissions(manage_guild=True)
async def leaver_off(ctx: commands.Context) -> None:
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "\u274c You need the **Manage Server** permission.", ephemeral=True
        )
    await _greeter_off(ctx, "goodbye")
