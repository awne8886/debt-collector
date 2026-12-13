"""Welcome and goodbye messages (the /welcomer and /leaver groups).

Modules, in import order: render (templates, placeholders, embeds, the join/leave
listeners) -> handlers (the shared implementation behind both groups) -> commands
(the /welcomer and /leaver groups).
"""

import features.greeter.render  # noqa: F401
import features.greeter.handlers  # noqa: F401
import features.greeter.commands  # noqa: F401

__all__ = [
]
