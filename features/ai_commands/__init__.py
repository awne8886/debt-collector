"""AI commands: the `/ai` admin group, /ask and /aiopt.

Importing this package registers the commands in their original order. Modules,
in import order: group (the /ai group, info/setup/status, shared checks) ->
personas -> tuning -> models (models/providers/order) -> admin (ignore, reset,
stats) -> public (/ask, /aiopt).
"""

import features.ai_commands.group  # noqa: F401
from features.ai_commands.personas import (
    ai_channel_persona,
    ai_remove_user_persona,
    ai_user_persona,
)
import features.ai_commands.tuning  # noqa: F401
import features.ai_commands.models  # noqa: F401
import features.ai_commands.admin  # noqa: F401
import features.ai_commands.public  # noqa: F401

__all__ = [
    "ai_channel_persona",
    "ai_remove_user_persona",
    "ai_user_persona",
]
