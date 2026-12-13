"""/ai models, model (with its autocomplete), providers and order: which LLM
answers and in what fallback order. Registers these /ai subcommands. Depends on
group and features.ai.
"""

import os
from typing import List, Literal, Optional

import discord
from discord import app_commands
from discord.ext import commands

from core.bot import bot
from features.ai import (
    DEFAULT_PROVIDER_ORDER,
    MODEL_CATALOG,
    PROVIDER_KEYS,
    _ai_save,
    ai_config,
    resolve_model,
)
from features.ai_commands.group import (
    _require_ai_admin,
    _saved_mark,
    _saved_suffix,
    ai_group,
)


@ai_group.command(name="models", description="List the AI models you can pick from")
@app_commands.describe(provider="Optional: only show one provider's models")
async def ai_models(
    ctx: commands.Context,
    provider: Optional[Literal["openrouter", "gemini", "groq"]] = None,
):
    if not await _require_ai_admin(ctx):
        return
    config = ai_config(ctx.guild.id)
    providers = [provider] if provider else list(MODEL_CATALOG.keys())
    embed = discord.Embed(
        title="Available AI models",
        description=(
            "Set one with `/ai model <provider> <model>`. Any model string the provider "
            "accepts will work — this list is just the curated shortlist."
        ),
        color=discord.Color.blurple(),
    )
    for name in providers:
        current = config["models"].get(name)
        options = "\n".join(
            f"{'▶️' if option == current else '•'} `{option}`"
            for option in MODEL_CATALOG[name]
        )
        if current and current not in MODEL_CATALOG[name]:
            options += f"\n▶️ `{current}` *(custom)*"
        key_state = "🔑 key set" if os.getenv(PROVIDER_KEYS[name]) else "🚫 no API key"
        embed.add_field(
            name=f"{name} — {key_state}", value=options[:1024], inline=False
        )
    await ctx.send(embed=embed, ephemeral=True)


@ai_group.command(name="model", description="Set which model a provider should use")
@app_commands.describe(provider="Which provider", model="Model name (autocompletes)")
async def ai_model(
    ctx: commands.Context,
    provider: Literal["openrouter", "gemini", "groq"],
    model: str,
):
    if not await _require_ai_admin(ctx):
        return
    config = ai_config(ctx.guild.id)
    models = dict(config.get("models") or {})
    models[provider] = resolve_model(provider, model[:100])
    saved = await _ai_save(ctx.guild.id, models=models)
    known = (
        " "
        if models[provider] in MODEL_CATALOG[provider]
        else " *(custom model — untested)* "
    )
    await ctx.send(
        f"{_saved_mark(saved)} `{provider}` will now use `{models[provider]}`.{known}"
        f"{_saved_suffix(saved)}",
        ephemeral=True,
    )


@ai_model.autocomplete("model")
async def _ai_model_autocomplete(
    interaction: discord.Interaction, current: str
) -> List[app_commands.Choice[str]]:
    provider = getattr(interaction.namespace, "provider", None)
    options = MODEL_CATALOG.get(provider) or [
        m for v in MODEL_CATALOG.values() for m in v
    ]
    lowered = (current or "").lower()
    return [
        app_commands.Choice(name=option[:100], value=option[:100])
        for option in options
        if lowered in option.lower()
    ][:25]


@ai_group.command(
    name="providers", description="Show provider health and fallback order"
)
async def ai_providers(ctx: commands.Context):
    if not await _require_ai_admin(ctx):
        return
    config = ai_config(ctx.guild.id)
    embed = discord.Embed(
        title="AI providers",
        description=(
            "Fallback order: "
            + " → ".join(f"**{p}**" for p in config["provider_order"])
            + "\nChange it with `/ai order`."
        ),
        color=discord.Color.blurple(),
    )
    for name in config["provider_order"]:
        stats = bot.ai_stats.get(name, {})
        embed.add_field(
            name=name,
            value=(
                f"{'🔑 key configured' if os.getenv(PROVIDER_KEYS[name]) else '🚫 no API key'}\n"
                f"model: `{config['models'].get(name)}`\n"
                f"since restart — ok **{stats.get('ok', 0)}**, "
                f"failed **{stats.get('fail', 0)}**, blocked **{stats.get('blocked', 0)}**\n"
                f"last error: `{(stats.get('last_error') or 'none')[:100]}`"
            ),
            inline=False,
        )
    await ctx.send(embed=embed, ephemeral=True)


@ai_group.command(name="order", description="Set the provider fallback order")
@app_commands.describe(
    first="Tried first", second="Tried if the first fails", third="Last resort"
)
async def ai_order(
    ctx: commands.Context,
    first: Literal["openrouter", "gemini", "groq"],
    second: Optional[Literal["openrouter", "gemini", "groq"]] = None,
    third: Optional[Literal["openrouter", "gemini", "groq"]] = None,
):
    if not await _require_ai_admin(ctx):
        return
    order: List[str] = []
    for provider in (first, second, third):
        if provider and provider not in order:
            order.append(provider)
    for provider in DEFAULT_PROVIDER_ORDER:
        if provider not in order:
            order.append(provider)
    saved = await _ai_save(ctx.guild.id, provider_order=order)
    await ctx.send(
        f"{_saved_mark(saved)} Provider order: "
        + " → ".join(f"**{p}**" for p in order)
        + _saved_suffix(saved),
        ephemeral=True,
    )
