"""/massban: ban many user ids at once behind a confirmation view
(MassbanConfirm), capped at MASSBAN_HARD_CAP. Registers the command.
"""

import asyncio
import logging
import re
from datetime import datetime
from typing import List, Optional

import discord
from discord import app_commands
from discord.ext import commands

from core.permissions import (
    custom_has_permissions,
    is_superuser,
    member_has_perms,
)
from core.bot import bot
from core.modlog import record_case, send_modlog

log: logging.Logger = logging.getLogger("debt-collector.moderation.massban")


# --------------------------------------------------------------------------- #
# Filtered mass ban
# --------------------------------------------------------------------------- #

MASSBAN_HARD_CAP: int = 100


class MassbanConfirm(discord.ui.View):
    """Single-use confirmation gate bound to the invoking moderator."""

    def __init__(self, author_id: int, timeout: float = 60.0) -> None:
        super().__init__(timeout=timeout)
        self.author_id: int = author_id
        self.value: Optional[bool] = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.author_id:
            return True
        await interaction.response.send_message(
            "\u274c Only the moderator who ran this command can confirm it.",
            ephemeral=True,
        )
        return False

    def _disable(self) -> None:
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True

    async def on_timeout(self) -> None:
        self.value = False
        self._disable()

    @discord.ui.button(
        label="Confirm ban", style=discord.ButtonStyle.danger, emoji="\U0001f528"
    )
    async def confirm(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        self.value = True
        self._disable()
        await interaction.response.edit_message(view=self)
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        self.value = False
        self._disable()
        await interaction.response.edit_message(view=self)
        self.stop()


@bot.hybrid_command(
    name="massban", description="Ban every member matching a filter (preview first)"
)
@app_commands.default_permissions(ban_members=True)
@commands.guild_only()
@custom_has_permissions(ban_members=True)
@commands.bot_has_permissions(ban_members=True)
@app_commands.describe(
    account_age_hours="Only accounts younger than this many hours",
    joined_within_minutes="Only members who joined in the last N minutes",
    name_pattern="Regex matched against username and nickname",
    no_avatar="Only members using the default avatar",
    reason="Audit-log reason",
)
async def massban_cmd(
    ctx: commands.Context,
    account_age_hours: Optional[app_commands.Range[int, 0, 8760]] = None,
    joined_within_minutes: Optional[app_commands.Range[int, 1, 10080]] = None,
    name_pattern: Optional[str] = None,
    no_avatar: bool = False,
    *,
    reason: Optional[str] = "Mass ban - raid cleanup",
) -> None:
    if not member_has_perms(ctx.author, ban_members=True):
        return await ctx.send(
            "\u274c You need the **Ban Members** permission.", ephemeral=True
        )

    if (
        account_age_hours is None
        and joined_within_minutes is None
        and not name_pattern
        and not no_avatar
    ):
        return await ctx.send(
            "\u274c Give me at least one filter. A filter-less mass ban is never run.",
            ephemeral=True,
        )

    pattern: Optional[re.Pattern] = None
    if name_pattern:
        try:
            pattern = re.compile(name_pattern, re.IGNORECASE)
        except re.error as exc:
            return await ctx.send(f"\u274c Invalid regex: `{exc}`.", ephemeral=True)

    await ctx.defer(ephemeral=True)

    now: datetime = discord.utils.utcnow()
    actor_top: discord.Role = ctx.author.top_role
    me: discord.Member = ctx.guild.me
    targets: List[discord.Member] = []

    for member in ctx.guild.members:
        if member.bot or member.id in (ctx.author.id, me.id, ctx.guild.owner_id):
            continue
        if is_superuser(member):
            continue
        if member.top_role >= actor_top and not is_superuser(ctx.author):
            continue
        if member.top_role >= me.top_role:
            continue
        if account_age_hours is not None:
            if (now - member.created_at).total_seconds() >= int(
                account_age_hours
            ) * 3600:
                continue
        if joined_within_minutes is not None:
            if member.joined_at is None:
                continue
            if (now - member.joined_at).total_seconds() > int(
                joined_within_minutes
            ) * 60:
                continue
        if pattern is not None:
            haystack: str = f"{member.name} {member.display_name}"
            if not pattern.search(haystack):
                continue
        if no_avatar and member.avatar is not None:
            continue
        targets.append(member)

    if not targets:
        return await ctx.send(
            "\u2705 No members matched those filters.", ephemeral=True
        )
    if len(targets) > MASSBAN_HARD_CAP:
        return await ctx.send(
            f"\u274c **{len(targets)}** members matched, above the {MASSBAN_HARD_CAP} hard cap. "
            "Tighten the filters - this guard exists to stop a runaway ban.",
            ephemeral=True,
        )

    preview: str = "\n".join(
        f"- `{member}` ({member.id}) - created <t:{int(member.created_at.timestamp())}:R>"
        for member in targets[:15]
    )
    if len(targets) > 15:
        preview += f"\n... and **{len(targets) - 15}** more."

    embed: discord.Embed = discord.Embed(
        title=f"\U0001f528 Mass ban preview - {len(targets)} target(s)",
        description=preview[:4000],
        color=discord.Color.red(),
    )
    embed.set_footer(
        text="Nothing has been banned yet. This preview expires in 60 seconds."
    )

    view: MassbanConfirm = MassbanConfirm(ctx.author.id)
    await ctx.send(embed=embed, view=view, ephemeral=True)
    await view.wait()

    if not view.value:
        return await ctx.send(
            "\u2705 Mass ban cancelled - nobody was banned.", ephemeral=True
        )

    clean_reason: str = discord.utils.escape_mentions(str(reason or "Mass ban"))[:400]
    banned: int = 0
    failed: int = 0
    for member in targets:
        try:
            await ctx.guild.ban(
                member,
                reason=f"{clean_reason} (massban by {ctx.author})",
                delete_message_seconds=3600,
            )
            banned += 1
            await record_case(ctx.guild, "massban", ctx.author, member, clean_reason)
        except discord.Forbidden:
            failed += 1
        except discord.HTTPException as exc:
            failed += 1
            bot.log_error("massban", exc, guild=ctx.guild, user=member)
        await asyncio.sleep(0.6)

    log.warning(
        "Mass ban in guild %s by %s: %d banned, %d failed.",
        ctx.guild.id,
        ctx.author,
        banned,
        failed,
    )
    await send_modlog(
        ctx.guild,
        "\U0001f528 Mass ban executed",
        f"**{banned}** banned, **{failed}** failed.\n**Reason:** {clean_reason}",
        discord.Color.red(),
        [("Moderator", f"{ctx.author.mention} (`{ctx.author}`)")],
    )
    await ctx.send(
        f"\U0001f528 Banned **{banned}** member(s)."
        + (f" **{failed}** could not be banned." if failed else ""),
        ephemeral=True,
    )
