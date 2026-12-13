"""/ask (a one-off question, no memory) and /aiopt (members opt out of the
AI). Registers both commands. Depends on group and features.ai.
"""

import logging
import os
from typing import Dict, Literal, Optional

import discord
from discord import app_commands
from discord.ext import commands

from core.bot import bot
from core.helpers import sanitize_mass_pings
from features.ai import (
    PROVIDER_KEYS,
    _ai_is_ignored,
    _ai_quota_left,
    _ai_quota_spend,
    _ai_reply_leaks_prompt,
    _ai_save,
    _ai_word_limit,
    _format_history,
    _strip_thought_blocks,
    ai_config,
    ai_generate_reply,
    build_system_prompt,
    chunk_text,
)
from features.ai_commands.group import _load_ai_settings, _saved_mark, _saved_suffix

log: logging.Logger = logging.getLogger("debt-collector.ai_commands.public")


# --------------------------------------------------------------------------- #
# Public AI commands (anyone can use these)
# --------------------------------------------------------------------------- #


@bot.hybrid_command(name="ask", description="Ask the AI a one-off question (no memory)")
@app_commands.describe(prompt="What do you want to ask?")
@commands.guild_only()
@commands.cooldown(1, 10.0, commands.BucketType.user)
async def ask_cmd(ctx: commands.Context, *, prompt: str):
    await _load_ai_settings(ctx)
    config = ai_config(ctx.guild.id)
    if not any(os.getenv(PROVIDER_KEYS[p]) for p in config["provider_order"]):
        return await ctx.send(
            "❌ No AI provider is configured on this bot.", ephemeral=True
        )
    if _ai_is_ignored(config, ctx.author):
        return await ctx.send(
            "❌ You are excluded from AI features in this server.", ephemeral=True
        )
    if _ai_quota_left(ctx.guild.id, int(config.get("daily_limit") or 0)) <= 0:
        return await ctx.send("❌ This server hit its daily AI limit.", ephemeral=True)

    await ctx.defer(ephemeral=True)
    _ai_quota_spend(ctx.guild.id)
    asker: Dict[str, str] = {str(ctx.author.id): ctx.author.display_name}
    system_prompt = build_system_prompt(
        ctx.guild,
        ctx.channel.id,
        config,
        [str(ctx.author.id)],
        speaker_id=str(ctx.author.id),
        names=asker,
    )
    messages = _format_history(
        [],
        asker,
        {
            "role": "user",
            "author": ctx.author.display_name,
            "author_id": ctx.author.id,
            "content": prompt[:1500],
        },
    )
    reply, provider = await ai_generate_reply(
        ctx.guild.id, system_prompt, messages, config
    )
    if not reply:
        return await ctx.send(
            "⚠️ Every AI provider failed. Try again shortly.", ephemeral=True
        )

    reply = _strip_thought_blocks(reply)
    limit: int = _ai_word_limit(config)
    leak: Optional[str] = _ai_reply_leaks_prompt(reply, system_prompt, limit)
    if leak is not None:
        log.warning("Suppressed /ask reply in guild %s (%s).", ctx.guild.id, leak)
        bot.log_error(f"ai:leak_suppressed ({leak})", reply[:200], guild=ctx.guild)
        hint: str = (
            f" It ran past the **{limit}-word** limit — raise it with "
            f"`{ctx.clean_prefix}ai wordlimit` or ask something narrower."
            if leak.startswith("over the word limit")
            else " It looked like the bot's own instructions rather than an answer."
        )
        return await ctx.send(
            f"⚠️ I blocked that answer before sending it.{hint}", ephemeral=True
        )

    chunks = chunk_text(sanitize_mass_pings(reply))
    await ctx.send(
        chunks[0],
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )
    for extra in chunks[1:]:
        await ctx.send(
            extra, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
        )


@bot.hybrid_command(
    name="aiopt", description="Control whether the AI may read or reply to you"
)
@app_commands.describe(choice="out = ignore me completely, in = normal, status = check")
@commands.guild_only()
async def aiopt_cmd(
    ctx: commands.Context, choice: Literal["out", "in", "status"] = "status"
):
    await _load_ai_settings(ctx)
    config = ai_config(ctx.guild.id)
    optout = list(config.get("optout") or [])
    user_id = str(ctx.author.id)

    if choice == "status":
        state = (
            "**excluded** from AI memory and replies"
            if user_id in optout
            else "included normally"
        )
        return await ctx.send(f"🤖 You are currently {state}.", ephemeral=True)

    if choice == "out" and user_id not in optout:
        optout.append(user_id)
    elif choice == "in" and user_id in optout:
        optout.remove(user_id)

    saved = await _ai_save(ctx.guild.id, optout=optout)
    text = (
        "🚫 Your messages will no longer be stored or answered by the AI."
        if choice == "out"
        else "✅ The AI will treat your messages normally again."
    )
    await ctx.send(f"{_saved_mark(saved)} {text}{_saved_suffix(saved)}", ephemeral=True)
