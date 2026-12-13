"""Roles: the join role, reaction roles and role commands.

Modules, in import order: listeners (on_member_join join role, reaction-role
add/remove) -> commands (/role, /joinrole, /roleall) -> reaction_roles (the
/reactionrole group) -> tools (/reaction, /inrole).
"""

import features.roles.listeners  # noqa: F401
import features.roles.commands  # noqa: F401
import features.roles.reaction_roles  # noqa: F401
import features.roles.tools  # noqa: F401

__all__ = [
]
