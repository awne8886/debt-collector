"""/ai probability, cooldown, wordlimit, tuning and limit: how often and how
long the AI replies. Registers these /ai subcommands. Depends on group.
"""

import logging
from typing import Any, Dict, Optional

from discord import app_commands
from discord.ext import commands

from features.ai import (
    AI_WORD_LIMIT_MAX,
    _ai_save,
    _ai_word_limit,
    ai_config,
)
from features.ai_commands.group import (
    _require_ai_admin,
    _saved_mark,
    _saved_suffix,
    ai_group,
)

log: logging.Logger = logging.getLogger("debt-collector.ai_commands.tuning")


@ai_group.command(
    name="probability", description="Set the base chance the AI replies unprompted"
)
@app_commands.describe(percent="0 = only when mentioned or replied to, 100 = always")
async def ai_probability(
    ctx: commands.Context, percent: app_commands.Range[float, 0.0, 100.0]
):
    if not await _require_ai_admin(ctx):
        return
    saved = await _ai_save(ctx.guild.id, probability=float(percent))
    await ctx.send(
        f"{_saved_mark(saved)} Base reply chance set to **{percent}%**.{_saved_suffix(saved)}",
        ephemeral=True,
    )


@ai_group.command(
    name="cooldown", description="Minimum seconds between AI replies in a channel"
)
@app_commands.describe(seconds="0-3600 seconds")
async def ai_cooldown(ctx: commands.Context, seconds: app_commands.Range[int, 0, 3600]):
    if not await _require_ai_admin(ctx):
        return
    saved = await _ai_save(ctx.guild.id, cooldown=float(seconds))
    await ctx.send(
        f"{_saved_mark(saved)} Cooldown set to **{seconds}s**.{_saved_suffix(saved)}",
        ephemeral=True,
    )


@ai_group.command(
    name="wordlimit",
    description="Refuse AI replies longer than this many words",
)
@app_commands.describe(
    words="Max words allowed in a reply. 0 turns the limit off (not recommended)."
)
async def ai_wordlimit(
    ctx: commands.Context,
    words: Optional[app_commands.Range[int, 0, AI_WORD_LIMIT_MAX]] = None,
):
    if not await _require_ai_admin(ctx):
        return

    config = ai_config(ctx.guild.id)
    current: int = _ai_word_limit(config)

    if words is None:
        state: str = f"**{current} words**" if current else "**off**"
        return await ctx.send(
            f"U0001f4cf The AI reply word limit is {state}.\n"
            f"Replies longer than this are discarded instead of sent, which stops "
            f"hallucinated essays and leaked instructions from reaching chat.\n"
            f"Change it with `{ctx.clean_prefix}ai wordlimit <words>`.",
            ephemeral=True,
        )

    saved = await _ai_save(ctx.guild.id, word_limit=int(words))
    if int(words) == 0:
        body: str = (
            "⚠️ Word limit **disabled**. Long hallucinated replies will no "
            "longer be blocked by length — the instruction-leak checks still apply."
        )
    else:
        body = (
            f"U0001f4cf Word limit set to **{int(words)} words**. Anything longer is "
            "discarded rather than sent."
        )
    log.info(
        "AI word limit set to %s in guild %s by %s.",
        int(words),
        ctx.guild.id,
        ctx.author,
    )
    await ctx.send(f"{_saved_mark(saved)} {body}{_saved_suffix(saved)}", ephemeral=True)


@ai_group.command(name="tuning", description="Set reply length and creativity")
@app_commands.describe(
    max_tokens="Maximum reply length in tokens (50-1000, default 300)",
    temperature="Creativity, 0.0 = predictable, 2.0 = chaotic (default 0.9)",
)
async def ai_tuning(
    ctx: commands.Context,
    max_tokens: Optional[app_commands.Range[int, 50, 1000]] = None,
    temperature: Optional[app_commands.Range[float, 0.0, 2.0]] = None,
):
    if not await _require_ai_admin(ctx):
        return
    if max_tokens is None and temperature is None:
        config = ai_config(ctx.guild.id)
        return await ctx.send(
            f"Current tuning — max tokens **{config['max_tokens']}**, "
            f"temperature **{config['temperature']}**.",
            ephemeral=True,
        )
    fields: Dict[str, Any] = {}
    if max_tokens is not None:
        fields["max_tokens"] = int(max_tokens)
    if temperature is not None:
        fields["temperature"] = float(temperature)
    saved = await _ai_save(ctx.guild.id, **fields)
    await ctx.send(
        f"{_saved_mark(saved)} Tuning updated: "
        + ", ".join(f"{k} = {v}" for k, v in fields.items())
        + _saved_suffix(saved),
        ephemeral=True,
    )


@ai_group.command(
    name="limit", description="Cap how many AI replies this server can use per day"
)
@app_commands.describe(replies="0 = unlimited")
async def ai_limit(ctx: commands.Context, replies: app_commands.Range[int, 0, 10000]):
    if not await _require_ai_admin(ctx):
        return
    saved = await _ai_save(ctx.guild.id, daily_limit=int(replies))
    text = "unlimited" if replies == 0 else f"{replies} replies/day"
    await ctx.send(
        f"{_saved_mark(saved)} Daily limit set to **{text}**.{_saved_suffix(saved)}",
        ephemeral=True,
    )
