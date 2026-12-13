"""The automod filter run on every message by features.pipeline:
_handle_automod checks the enabled rules (AUTOMOD_RULES, INVITE_RE, URL_RE), skips
exempt members, deletes the message, applies the configured action and escalates
repeat offenders.
Registers nothing. Depends on core.modlog.
"""

import re
import time
from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple

import discord

from core.permissions import is_superuser
from core.bot import bot
from core.modlog import record_case, send_modlog
from features.quarantine import _ensure_quarantine_role


# --------------------------------------------------------------------------- #
# Automod
# --------------------------------------------------------------------------- #

INVITE_RE = re.compile(
    r"(discord\.(gg|io|me|li)/|discordapp\.com/invite/)", re.IGNORECASE
)
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)

AUTOMOD_RULES: Tuple[str, ...] = ("invites", "links", "spam", "caps", "mentions")


def _automod_exempt(member: discord.Member, config: Dict[str, Any]) -> bool:
    if is_superuser(member) or member.guild_permissions.manage_messages:
        return True
    exempt = set(str(r) for r in (config.get("exempt_roles") or []))
    return bool(exempt and {str(r.id) for r in member.roles} & exempt)


async def _handle_automod(message: discord.Message) -> bool:
    """Returns True when the message was removed and further handling should stop."""
    assert message.guild is not None
    config = (await bot.settings.fetch_settings(message.guild.id)).get("automod") or {}
    if not any(config.get(rule) for rule in AUTOMOD_RULES):
        return False
    if not isinstance(message.author, discord.Member) or _automod_exempt(
        message.author, config
    ):
        return False

    content = message.content or ""
    violation: Optional[str] = None

    if config.get("invites") and INVITE_RE.search(content):
        violation = "server invite"
    elif config.get("links") and URL_RE.search(content):
        violation = "link"
    elif config.get("mentions") and len(message.mentions) + len(
        message.role_mentions
    ) >= int(config.get("mention_limit") or 5):
        violation = "mass mention"
    elif (
        config.get("caps")
        and len(content) >= 12
        and sum(1 for c in content if c.isupper())
        / max(1, sum(1 for c in content if c.isalpha()))
        > 0.7
    ):
        violation = "excessive caps"
    elif config.get("spam"):
        key = (message.guild.id, message.author.id)
        now = time.time()
        recent = [t for t in bot.automod_recent.get(key, []) if now - t < 7.0]
        recent.append(now)
        bot.automod_recent[key] = recent
        if len(bot.automod_recent) > 1000:
            bot.automod_recent.clear()
        if len(recent) >= int(config.get("spam_limit") or 6):
            violation = "spam"

    if violation is None:
        return False

    try:
        await message.delete()
    except discord.DiscordException:
        return False

    strike_key = (message.guild.id, message.author.id)
    strikes = [
        t for t in bot.automod_strikes.get(strike_key, []) if time.time() - t < 600.0
    ]
    strikes.append(time.time())
    bot.automod_strikes[strike_key] = strikes

    try:
        await message.channel.send(
            f"🛡️ {message.author.mention} — that message was removed ({violation}).",
            delete_after=6.0,
            allowed_mentions=discord.AllowedMentions(users=True),
        )
    except discord.DiscordException:
        pass

    await send_modlog(
        message.guild,
        "🛡️ Automod",
        f"Removed a message from {message.author.mention} in {message.channel.mention}.",
        discord.Color.dark_orange(),
        [("Rule", violation), ("Strikes (10 min)", str(len(strikes)))],
    )

    threshold = config.get("action_threshold", 3)
    if len(strikes) >= threshold:
        bot.automod_strikes[strike_key] = []
        action = config.get("action", "warn")
        duration = config.get("action_duration", 10)
        reason = f"Automod: repeated {violation}"
        dm_reason = config.get("dm_reason", False)

        # DM reason if enabled
        if dm_reason:
            try:
                await message.author.send(
                    f"You have received a {action} in **{message.guild.name}**. Reason: {reason}"
                )
            except discord.DiscordException:
                pass

        # Helper to warn
        async def apply_warn():
            settings = await bot.settings.fetch_settings(message.guild.id)
            warns = dict(settings.get("warns") or {})
            entries = list(warns.get(str(message.author.id)) or [])
            entries.append(
                {
                    "reason": reason,
                    "by": str(bot.user),
                    "at": int(time.time()),
                }
            )
            warns[str(message.author.id)] = entries[-25:]
            await bot.settings.push_fields(message.guild.id, {"warns": warns})
            await record_case(message.guild, "warn", bot.user, message.author, reason)
            try:
                await message.channel.send(
                    f"⚠️ {message.author.mention} has been warned for repeated {violation}.",
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except discord.DiscordException:
                pass

        if action == "warn":
            await apply_warn()
            # Escalate if needed
            escalate_threshold = config.get("escalate_threshold")
            if escalate_threshold:
                settings = await bot.settings.fetch_settings(message.guild.id)
                warns = settings.get("warns", {})
                entries = warns.get(str(message.author.id), [])
                if len(entries) >= escalate_threshold:
                    escalate_action = config.get("escalate_action", "timeout")
                    escalate_duration = config.get("escalate_duration", 10)
                    action = escalate_action
                    duration = escalate_duration
                    reason = f"Automod: reached {escalate_threshold} warns (repeated {violation})"
                    # Fall through to execute the escalated action

        if action == "timeout":
            try:
                await message.author.timeout(
                    discord.utils.utcnow() + timedelta(minutes=duration), reason=reason
                )
                try:
                    await message.channel.send(
                        f"🤐 {message.author.mention} has been timed out for {duration}m for repeated {violation}.",
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                except discord.DiscordException:
                    pass
            except discord.Forbidden:
                pass
        elif action == "quarantine":
            try:
                role: Optional[discord.Role] = await _ensure_quarantine_role(
                    message.guild
                )
                if role and role not in message.author.roles:
                    removable: List[discord.Role] = [
                        r
                        for r in message.author.roles
                        if not r.is_default()
                        and not r.managed
                        and r < message.guild.me.top_role
                    ]
                    snapshot: List[str] = [str(r.id) for r in removable]
                    if removable:
                        await message.author.remove_roles(*removable, reason=reason)
                    await message.author.add_roles(role, reason=reason)
                    quarantined = dict(
                        bot.settings.peek_settings(message.guild.id).get("quarantined")
                        or {}
                    )
                    quarantined[str(message.author.id)] = {
                        "roles": snapshot,
                        "at": int(time.time()),
                    }
                    await bot.settings.push_fields(
                        message.guild.id, {"quarantined": quarantined}
                    )

                    try:
                        await message.channel.send(
                            f"🛑 {message.author.mention} has been quarantined for repeated {violation}.",
                            allowed_mentions=discord.AllowedMentions.none(),
                        )
                    except discord.DiscordException:
                        pass
            except discord.Forbidden:
                pass
        elif action == "kick":
            try:
                await message.author.kick(reason=reason)
                try:
                    await message.channel.send(
                        f"👢 {message.author.mention} has been kicked for repeated {violation}.",
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                except discord.DiscordException:
                    pass
            except discord.Forbidden:
                pass
        elif action == "ban":
            try:
                await message.author.ban(reason=reason)
                try:
                    await message.channel.send(
                        f"🔨 {message.author.mention} has been banned for repeated {violation}.",
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                except discord.DiscordException:
                    pass
            except discord.Forbidden:
                pass
    return True
