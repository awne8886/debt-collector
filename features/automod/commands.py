"""The /automod group: status (the fallback), action, escalate, dm, set, limits
and exempt.
Registers the group. Depends on filters (AUTOMOD_RULES).
"""

from typing import Any, Dict, Literal, Optional

import discord
from discord import app_commands
from discord.ext import commands

from core.permissions import member_has_perms
from core.bot import bot
from features.automod.filters import AUTOMOD_RULES


@bot.hybrid_group(
    name="automod", description="Automatic message filtering", fallback="status"
)
@commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def automod_group(ctx: commands.Context):
    if ctx.invoked_subcommand is not None:
        return
    config = (await bot.settings.fetch_settings(ctx.guild.id)).get("automod") or {}
    lines = [
        f"{'🟢' if config.get(rule) else '🔴'} **{rule}**" for rule in AUTOMOD_RULES
    ]
    exempt = " ".join(f"<@&{r}>" for r in (config.get("exempt_roles") or [])) or "none"
    action = config.get("action", "warn")
    threshold = config.get("action_threshold", 3)
    duration = config.get("action_duration", 10)
    action_text = f"automatic **{action}**"
    if action == "timeout":
        action_text += f" for {duration}m"

    await ctx.send(
        embed=discord.Embed(
            title="🛡️ Automod",
            description="\n".join(lines)
            + f"\n\nMention limit: **{config.get('mention_limit', 5)}** · "
            f"Spam limit: **{config.get('spam_limit', 6)}** messages / 7s"
            f"\nExempt roles: {exempt}"
            f"\n\n**{threshold}** removals in 10 minutes = {action_text}.",
            color=discord.Color.blurple(),
        ),
        ephemeral=True,
    )


@automod_group.command(
    name="action", description="Set what happens after repeated automod removals"
)
@app_commands.describe(
    action="What to do (warn, timeout, quarantine, kick, ban)",
    threshold="How many removals trigger the action (default 3)",
    duration="How long timeouts should last in minutes (default 10)",
)
async def automod_action(
    ctx: commands.Context,
    action: Literal["warn", "timeout", "kick", "ban", "quarantine"],
    threshold: Optional[app_commands.Range[int, 1, 10]] = None,
    duration: Optional[app_commands.Range[int, 1, 1440]] = None,
):
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "❌ You need the **Manage Server** permission.", ephemeral=True
        )

    fields = {"automod.action": action}
    if threshold is not None:
        fields["automod.action_threshold"] = threshold
    if duration is not None:
        fields["automod.action_duration"] = duration

    saved = await bot.settings.push_fields(ctx.guild.id, fields)

    msg = (
        f"✅ Automod will now **{action}** members after **{threshold or 3}** removals"
    )
    if action == "timeout":
        msg += f" for **{duration or 10}m**."
    else:
        msg += "."

    await ctx.send(
        msg if saved else msg + " (database write failed)",
        ephemeral=True,
    )


@automod_group.command(
    name="escalate", description="Set what happens after reaching a warn threshold"
)
@app_commands.describe(
    threshold="How many warns trigger the action (e.g. 5)",
    action="What to do (timeout, quarantine, kick, ban)",
    duration="How long timeouts/quarantines should last in minutes",
)
async def automod_escalate(
    ctx: commands.Context,
    threshold: app_commands.Range[int, 1, 100],
    action: Literal["timeout", "quarantine", "kick", "ban"],
    duration: Optional[app_commands.Range[int, 1, 1440]] = None,
):
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "❌ You need the **Manage Server** permission.", ephemeral=True
        )

    fields = {
        "automod.escalate_threshold": threshold,
        "automod.escalate_action": action,
    }
    if duration is not None:
        fields["automod.escalate_duration"] = duration

    saved = await bot.settings.push_fields(ctx.guild.id, fields)

    msg = f"✅ Automod will now **{action}** members after reaching **{threshold}** warnings"
    if action in ("timeout", "quarantine") and duration:
        msg += f" for **{duration}m**."
    else:
        msg += "."

    await ctx.send(
        msg if saved else msg + " (database write failed)",
        ephemeral=True,
    )


@automod_group.command(
    name="dm",
    description="Whether automod should DM the user the reason for the action",
)
@app_commands.describe(state="on or off")
async def automod_dm(ctx: commands.Context, state: Literal["on", "off"]):
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "❌ You need the **Manage Server** permission.", ephemeral=True
        )

    saved = await bot.settings.push_fields(
        ctx.guild.id, {"automod.dm_reason": state == "on"}
    )
    await ctx.send(
        f"{'✅' if saved else '⚠️'} Automod DM reason is now **{state}**.",
        ephemeral=True,
    )


@automod_group.command(name="set", description="Turn an automod rule on or off")
@app_commands.describe(rule="Which filter", state="on or off")
async def automod_set(
    ctx: commands.Context,
    rule: Literal["invites", "links", "spam", "caps", "mentions"],
    state: Literal["on", "off"],
):
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "❌ You need the **Manage Server** permission.", ephemeral=True
        )
    saved = await bot.settings.push_fields(
        ctx.guild.id, {f"automod.{rule}": state == "on"}
    )
    await ctx.send(
        f"{'✅' if saved else '⚠️'} Automod **{rule}** is now **{state}**."
        + ("" if saved else " (database write failed)"),
        ephemeral=True,
    )


@automod_group.command(
    name="limits", description="Tune the spam and mention thresholds"
)
@app_commands.describe(
    spam_limit="Messages within 7 seconds before it counts as spam (default 6)",
    mention_limit="Mentions in one message before it is removed (default 5)",
)
async def automod_limits(
    ctx: commands.Context,
    spam_limit: Optional[app_commands.Range[int, 3, 20]] = None,
    mention_limit: Optional[app_commands.Range[int, 3, 30]] = None,
):
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "❌ You need the **Manage Server** permission.", ephemeral=True
        )
    fields: Dict[str, Any] = {}
    if spam_limit is not None:
        fields["automod.spam_limit"] = int(spam_limit)
    if mention_limit is not None:
        fields["automod.mention_limit"] = int(mention_limit)
    if not fields:
        return await ctx.send(
            "❌ Give me at least one value to change.", ephemeral=True
        )
    saved = await bot.settings.push_fields(ctx.guild.id, fields)
    await ctx.send(
        f"{'✅' if saved else '⚠️'} Updated: "
        + ", ".join(f"{k.split('.')[-1]} = {v}" for k, v in fields.items()),
        ephemeral=True,
    )


@automod_group.command(name="exempt", description="Roles automod should never touch")
@app_commands.describe(action="add or remove", role="The role")
async def automod_exempt(
    ctx: commands.Context, action: Literal["add", "remove"], role: discord.Role
):
    if not member_has_perms(ctx.author, manage_guild=True):
        return await ctx.send(
            "❌ You need the **Manage Server** permission.", ephemeral=True
        )
    config = (await bot.settings.fetch_settings(ctx.guild.id)).get("automod") or {}
    exempt = [str(r) for r in (config.get("exempt_roles") or [])]
    if action == "add" and str(role.id) not in exempt:
        exempt.append(str(role.id))
    elif action == "remove" and str(role.id) in exempt:
        exempt.remove(str(role.id))
    saved = await bot.settings.push_fields(
        ctx.guild.id, {"automod.exempt_roles": exempt}
    )
    await ctx.send(
        f"{'✅' if saved else '⚠️'} {role.mention} {'is now exempt' if action == 'add' else 'is no longer exempt'} from automod.",
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )
