"""_apply_guild_automations (run on every message by features.pipeline: auto
responses, then auto reactions) and /autorespond. Registers /autorespond. Depends on
autoreact_rules.
"""

from typing import Any, Dict, List, Literal, Optional

import discord
from discord import app_commands
from discord.ext import commands

from core.permissions import member_has_perms
from core.bot import bot
from features.automations.autoreact_rules import AUTOREACT_REACTION_CAP, _autoreact_pattern, _autoreact_triggers


async def _apply_guild_automations(message: discord.Message) -> None:
    """Cache-first settings lookup drives autoreact / autorespond."""
    assert message.guild is not None
    settings = bot.settings.peek_settings(message.guild.id)

    content: str = message.content or ""
    if content:
        queued: List[str] = []
        for trigger, spec in _autoreact_triggers(message.guild.id).items():
            if not _autoreact_pattern(trigger, str(spec["mode"])).search(content):
                continue
            for emoji in spec["emojis"]:
                if emoji not in queued:
                    queued.append(emoji)
        for emoji in queued[:AUTOREACT_REACTION_CAP]:
            try:
                await message.add_reaction(emoji)
            except (discord.HTTPException, discord.Forbidden, TypeError):
                continue

    autorespond: Dict[str, Any] = settings.get("autorespond") or {}
    if autorespond.get("enabled") and autorespond.get("triggers"):
        lowered: str = message.content.casefold()
        for trigger, response in dict(autorespond["triggers"]).items():
            if trigger.casefold() in lowered:
                await message.channel.send(
                    str(response)[:2000],
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                break  # one response per message


@bot.hybrid_command(
    name="autorespond",
    description="Add, remove or list automatic replies to trigger words",
)
@app_commands.default_permissions(manage_guild=True)
async def autorespond_cmd(
    ctx: commands.Context,
    action: Literal["on", "off", "add", "remove"],
    trigger: Optional[str] = None,
    *,
    response: Optional[str] = None,
) -> None:
    if not isinstance(ctx.author, discord.Member) or not member_has_perms(
        ctx.author, manage_guild=True
    ):
        await ctx.send(
            "❌ You need the **Manage Server** permission for this.", ephemeral=True
        )
        return
    settings: Dict[str, Any] = await bot.settings.fetch_settings(ctx.guild.id)  # type: ignore[union-attr]
    conf: Dict[str, Any] = dict(
        settings.get("autorespond") or {"enabled": False, "triggers": {}}
    )
    triggers: Dict[str, str] = dict(conf.get("triggers") or {})

    if action in ("on", "off"):
        conf["enabled"] = action == "on"
    elif action == "add":
        if not trigger or not response:
            await ctx.send(
                "❌ `add` needs both a trigger and a response.", ephemeral=True
            )
            return
        triggers[trigger[:100]] = response[:500]
        conf["triggers"] = triggers
    else:  # remove
        if not trigger or trigger not in triggers:
            await ctx.send("❌ That trigger does not exist.", ephemeral=True)
            return
        triggers.pop(trigger, None)
        conf["triggers"] = triggers

    saved: bool = await bot.settings.push_settings(ctx.guild.id, {"autorespond": conf})  # type: ignore[union-attr]
    await ctx.send(
        f"{'✅' if saved else '⚠️'} Autorespond is **{'enabled' if conf.get('enabled') else 'disabled'}** "
        f"with **{len(triggers)}** trigger(s)."
        + ("" if saved else " (database write failed)"),
        allowed_mentions=discord.AllowedMentions.none(),
    )
