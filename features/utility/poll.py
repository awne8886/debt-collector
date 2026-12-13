"""/poll: a reaction poll with up to len(POLL_EMOJI) options. Registers the
command.
"""

from datetime import datetime, timezone
from typing import Optional, Tuple

import discord
from discord import app_commands
from discord.ext import commands

from core.bot import bot


# --------------------------------------------------------------------------- #
# Polls
# --------------------------------------------------------------------------- #

POLL_EMOJI: Tuple[str, ...] = (
    "1️⃣",
    "2️⃣",
    "3️⃣",
    "4️⃣",
    "5️⃣",
    "6️⃣",
    "7️⃣",
    "8️⃣",
    "9️⃣",
    "🔟",
)


@bot.hybrid_command(name="poll", description="Start a reaction poll")
@commands.guild_only()
@app_commands.describe(
    question="The question",
    options="Up to 10 options separated by | (leave empty for a yes/no poll)",
)
async def poll_cmd(
    ctx: commands.Context, question: str, *, options: Optional[str] = None
):
    choices = [o.strip() for o in (options or "").split("|") if o.strip()][:10]
    embed = discord.Embed(
        title="📊 " + question[:250],
        color=discord.Color.blurple(),
        timestamp=datetime.now(timezone.utc),
    )
    embed.set_footer(text=f"Poll by {ctx.author.display_name}")

    if choices:
        embed.description = "\n".join(
            f"{POLL_EMOJI[i]} {choice[:100]}" for i, choice in enumerate(choices)
        )
        reactions = POLL_EMOJI[: len(choices)]
    else:
        embed.description = "👍 yes · 👎 no · 🤷 not sure"
        reactions = ("👍", "👎", "🤷")

    message = await ctx.send(embed=embed)
    if ctx.interaction is not None:
        message = await ctx.interaction.original_response()
    for emoji in reactions:
        try:
            await message.add_reaction(emoji)
        except discord.DiscordException:
            break
