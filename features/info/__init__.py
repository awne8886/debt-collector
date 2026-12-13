"""Info commands, /diagnose and /permcheck.

Modules, in import order: basic (/ping, /uptime, /userinfo, ...) -> diagnose
(/diagnose and the health embed it builds) -> permcheck (/permcheck).
"""

import features.info.basic  # noqa: F401
from features.info.diagnose import (
    build_diagnose_embed,
)
import features.info.permcheck  # noqa: F401

__all__ = [
    "build_diagnose_embed",
]
