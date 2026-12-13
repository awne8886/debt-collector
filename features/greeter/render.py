"""Greeter config, message templates and sending.

Owns GREETER_KEYS / GREETER_PLACEHOLDERS, placeholder formatting, colours,
_render_greeter, _fire_greeter and the member join/remove listeners it registers.
Depends on core.
"""

import copy
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

import discord

from core.config import DEFAULT_SETTINGS
from core.bot import bot


# --------------------------------------------------------------------------- #
# Welcomer / leaver greetings
# --------------------------------------------------------------------------- #

GREETER_KEYS: Dict[str, Dict[str, str]] = {
    "welcome": {
        "label": "Welcomer",
        "icon": "\U0001f44b",
        "event": "joins",
        "command": "welcomer",
        "default": "\U0001f44b Welcome {mention} to **{server}** \u2014 you're our {ordinal} member!",
    },
    "goodbye": {
        "label": "Leaver",
        "icon": "\U0001f6aa",
        "event": "leaves",
        "command": "leaver",
        "default": "\U0001f6aa **{user}** left **{server}**. {count} members remain.",
    },
}

GREETER_PLACEHOLDERS: str = (
    "`{mention}` `{user}` `{tag}` `{id}` `{server}` `{count}` `{ordinal}` "
    "`{created}` `{joined}` `{avatar}`"
)


def _ordinal(number: int) -> str:
    """1 -> 1st, 2 -> 2nd, 13 -> 13th."""
    if 10 <= (number % 100) <= 20:
        suffix: str = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


def _format_member_message(template: str, member: discord.Member) -> str:
    """Substitute greeter placeholders against a member."""
    count: int = int(member.guild.member_count or 0)
    joined: Any = getattr(member, "joined_at", None) or discord.utils.utcnow()
    replacements: Dict[str, str] = {
        "{mention}": member.mention,
        "{user}": member.display_name,
        "{tag}": str(member),
        "{id}": str(member.id),
        "{server}": member.guild.name,
        "{count}": str(count),
        "{ordinal}": _ordinal(count),
        "{created}": f"<t:{int(member.created_at.timestamp())}:R>",
        "{joined}": f"<t:{int(joined.timestamp())}:R>",
        "{avatar}": member.display_avatar.url,
    }
    text: str = template or ""
    for token, value in replacements.items():
        text = text.replace(token, value)
    return text[:2000]


def _greeter_config(guild_id: int, key: str) -> Dict[str, Any]:
    stored: Dict[str, Any] = bot.settings.peek_settings(guild_id).get(key) or {}
    config: Dict[str, Any] = copy.deepcopy(DEFAULT_SETTINGS[key])
    for name, value in stored.items():
        if name in config:
            config[name] = value
    return config


def _greeter_colour(raw: Any) -> discord.Colour:
    try:
        return discord.Colour(int(str(raw).lstrip("#"), 16))
    except (TypeError, ValueError):
        return discord.Colour.blurple()


def _render_greeter(
    config: Dict[str, Any], member: discord.Member, key: str
) -> Tuple[str, Optional[discord.Embed]]:
    """Build the outgoing content and embed for one greeting."""
    template: str = str(config.get("message") or GREETER_KEYS[key]["default"])
    body: str = _format_member_message(template, member)

    if not config.get("embed"):
        return body, None

    embed: discord.Embed = discord.Embed(
        description=body,
        colour=_greeter_colour(config.get("color")),
        timestamp=datetime.now(timezone.utc),
    )
    title: str = str(config.get("title") or "")
    if title:
        embed.title = _format_member_message(title, member)[:256]
    if config.get("thumbnail"):
        embed.set_thumbnail(url=member.display_avatar.url)
    image: str = str(config.get("image") or "")
    if image.startswith("http"):
        embed.set_image(url=image)
    embed.set_footer(text=f"{member} \u00b7 {member.id}")

    content: str = member.mention if config.get("ping") and key == "welcome" else ""
    return content, embed


async def _fire_greeter(member: discord.Member, key: str) -> None:
    config: Dict[str, Any] = _greeter_config(member.guild.id, key)
    if not config.get("enabled") or not config.get("channel_id"):
        return
    channel: Any = member.guild.get_channel(int(config["channel_id"]))
    if not isinstance(channel, discord.TextChannel):
        return
    permissions: discord.Permissions = channel.permissions_for(member.guild.me)
    if not permissions.send_messages:
        return
    if config.get("embed") and not permissions.embed_links:
        config = dict(config)
        config["embed"] = False

    content, embed = _render_greeter(config, member, key)
    try:
        await channel.send(
            content or None,
            embed=embed,
            allowed_mentions=discord.AllowedMentions(users=True),
        )
    except discord.DiscordException as exc:
        bot.log_error(key, exc, guild=member.guild, user=member)

    dm_text: str = str(config.get("dm_message") or "")
    if key == "welcome" and dm_text:
        try:
            await member.send(_format_member_message(dm_text, member))
        except (discord.Forbidden, discord.HTTPException):
            pass


@bot.listen("on_member_join")
async def _welcome_listener(member: discord.Member) -> None:
    if member.bot:
        return
    await _fire_greeter(member, "welcome")


@bot.listen("on_member_remove")
async def _goodbye_listener(member: discord.Member) -> None:
    if member.bot:
        return
    await _fire_greeter(member, "goodbye")
