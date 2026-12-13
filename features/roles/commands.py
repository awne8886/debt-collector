"""/role (give or take a role), /joinrole (role given on join) and /roleall
(give members a role in batches, optionally only recent joiners). Registers these commands.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

import discord
from discord import app_commands
from discord.ext import commands

from core.permissions import is_superuser, member_has_perms
from core.bot import bot
from core.helpers import parse_duration, resolve_role


@bot.hybrid_command(name="role", description="Add or remove a role from a member.")
@app_commands.default_permissions(manage_roles=True)
@commands.guild_only()
@app_commands.describe(
    action="Whether to add or remove the role.",
    member="The member to modify.",
    role="Role mention, role ID, or exact role name.",
)
async def role_cmd(
    ctx: commands.Context,
    action: Literal["add", "remove"],
    member: discord.Member,
    *,
    role: str,
) -> None:
    if not member_has_perms(ctx.author, manage_roles=True):
        await ctx.send(
            "❌ You need the **Manage Roles** permission to use this command.",
            ephemeral=True,
        )
        return

    resolved: Optional[discord.Role] = resolve_role(ctx.guild, role)
    if resolved is None:
        await ctx.send("❌ No role found.", ephemeral=True)
        return
    if resolved.is_default() or resolved.managed:
        await ctx.send(
            "❌ That role is managed by Discord/an integration and cannot be assigned.",
            ephemeral=True,
        )
        return

    if (
        not is_superuser(ctx.author)
        and ctx.guild.owner_id != ctx.author.id
        and resolved >= ctx.author.top_role
    ):
        await ctx.send(
            f"❌ **Hierarchy protection:** **{resolved.name}** is higher than or equal to your highest role — you cannot assign or remove it, even as an Administrator.",
            ephemeral=True,
        )
        return

    if resolved >= ctx.guild.me.top_role:
        await ctx.send(
            "❌ I can't manage that role — it is at or above **my** highest role.",
            ephemeral=True,
        )
        return

    try:
        if action == "add":
            if resolved in member.roles:
                return await ctx.send(
                    f"ℹ️ {member.display_name} already has **{resolved.name}**.",
                    ephemeral=True,
                )
            await member.add_roles(resolved, reason=f"role add by {ctx.author}")
            await ctx.send(
                f"✅ Added **{resolved.name}** to {member.mention}.",
                allowed_mentions=discord.AllowedMentions.none(),
            )
        else:
            if resolved not in member.roles:
                return await ctx.send(
                    f"ℹ️ {member.display_name} does not have **{resolved.name}**.",
                    ephemeral=True,
                )
            await member.remove_roles(resolved, reason=f"role remove by {ctx.author}")
            await ctx.send(
                f"✅ Removed **{resolved.name}** from {member.mention}.",
                allowed_mentions=discord.AllowedMentions.none(),
            )
    except discord.Forbidden:
        await ctx.send(
            "❌ Discord refused that change (missing bot permissions).", ephemeral=True
        )
    except discord.HTTPException:
        await ctx.send(
            "⚠️ Role change failed due to a Discord API error.", ephemeral=True
        )


@bot.hybrid_command(
    name="joinrole", description="Automatically add a role to all new joiners."
)
@app_commands.default_permissions(manage_roles=True)
@commands.guild_only()
@app_commands.describe(role="Role mention, role ID, or exact role name.")
async def joinrole_cmd(ctx: commands.Context, *, role: str):
    if not member_has_perms(ctx.author, manage_roles=True, administrator=True):
        await ctx.send("❌ You need Administrator permission.", ephemeral=True)
        return

    resolved: Optional[discord.Role] = resolve_role(ctx.guild, role)
    if resolved is None:
        return await ctx.send("❌ No role found.", ephemeral=True)

    settings = await bot.settings.fetch_settings(ctx.guild.id)
    joinroles = settings.get("joinroles", [])

    if str(resolved.id) in joinroles:
        joinroles.remove(str(resolved.id))
        await bot.settings.push_settings(ctx.guild.id, {"joinroles": joinroles})
        await ctx.send(
            f"✅ **{resolved.name}** will no longer be given to new joiners."
        )
    else:
        joinroles.append(str(resolved.id))
        await bot.settings.push_settings(ctx.guild.id, {"joinroles": joinroles})
        await ctx.send(f"✅ **{resolved.name}** will now be given to all new joiners.")


@bot.hybrid_command(
    name="roleall",
    description="Give members a role, optionally filtering by how recently they joined.",
)
@app_commands.default_permissions(administrator=True)
@commands.guild_only()
@app_commands.describe(
    role="Role mention, role ID, or exact role name.",
    time="Optional time period (e.g., '2 hours', '1d', '30m') to only give role to recent joiners.",
)
async def roleall_cmd(ctx: commands.Context, role: str, *, time: Optional[str] = None):
    if not member_has_perms(ctx.author, manage_roles=True, administrator=True):
        await ctx.send("❌ You need Administrator permission.", ephemeral=True)
        return

    resolved: Optional[discord.Role] = resolve_role(ctx.guild, role)
    if resolved is None:
        return await ctx.send("❌ No role found.", ephemeral=True)

    if resolved >= ctx.guild.me.top_role:
        return await ctx.send(
            "❌ I can't manage that role — it is at or above **my** highest role.",
            ephemeral=True,
        )

    if (
        not is_superuser(ctx.author)
        and ctx.guild.owner_id != ctx.author.id
        and resolved >= ctx.author.top_role
    ):
        return await ctx.send(
            f"❌ **Hierarchy protection:** **{resolved.name}** is higher than or equal to your highest role.",
            ephemeral=True,
        )

    threshold_time = None
    if time:
        duration_seconds = parse_duration(time)
        if duration_seconds is None:
            return await ctx.send(
                f"❌ Invalid time format: `{time}`. Use things like `2 hours`, `30m`, `1d`.",
                ephemeral=True,
            )
        threshold_time = datetime.now(timezone.utc) - timedelta(
            seconds=duration_seconds
        )
        await ctx.send(
            f"⏳ Adding **{resolved.name}** to members who joined in the last **{time}**... This may take a while."
        )
    else:
        await ctx.send(
            f"⏳ Adding **{resolved.name}** to all members... This may take a while depending on server size."
        )

    success = 0
    failed = 0

    try:
        if not ctx.guild.chunked:
            await ctx.guild.chunk()
    except Exception as exc:
        bot.log_error("roleall:chunk", exc, guild=ctx.guild)
        return await ctx.send(
            "❌ Failed to fetch all members from Discord. Please try again later.",
            ephemeral=True,
        )

    if threshold_time:
        members_to_update = [
            m
            for m in ctx.guild.members
            if resolved not in m.roles and m.joined_at and m.joined_at >= threshold_time
        ]
    else:
        members_to_update = [m for m in ctx.guild.members if resolved not in m.roles]

    async def _add_role(m: discord.Member):
        try:
            await m.add_roles(resolved, reason=f"roleall by {ctx.author}")
            return True
        except Exception as exc:
            bot.log_error("roleall:add", exc, guild=ctx.guild, user=m)
            return False

    chunk_size = 10
    for i in range(0, len(members_to_update), chunk_size):
        chunk = members_to_update[i : i + chunk_size]

        # Run API calls and the rate-limit delay concurrently
        results, _ = await asyncio.gather(
            asyncio.gather(*(_add_role(m) for m in chunk)),
            asyncio.sleep(0.1),  # Minimum time per chunk to avoid rate limits
        )

        success += sum(1 for r in results if r)
        failed += sum(1 for r in results if not r)

    await ctx.channel.send(
        f"✅ Finished adding **{resolved.name}**! Success: {success}, Failed: {failed}"
    )
