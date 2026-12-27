"""Data as it may be stored and shown: only what JSON knows, and no secrets."""

import dataclasses
import math
from typing import Any

from eca_bot.core.redact import redact

# Fields whose value is never shown, whatever it looks like.
_SECRET_NAMES = frozenset(
    "cookie cookies authorization token password secret signature headers".split()
)


def plain(value: Any) -> Any:
    """`value` as JSON can hold it, with secrets removed from every string."""
    if value is None or isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    if isinstance(value, str):
        return storable(redact(value))
    if isinstance(value, dict):
        return {plain(str(key)): _plain_field(str(key), item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [plain(item) for item in value]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        # repr=False marks fields that must never reach logs.
        return {
            field.name: _plain_field(field.name, getattr(value, field.name))
            for field in dataclasses.fields(value)
            if field.repr
        }
    return plain(str(value))


def storable(value: str) -> str:
    """A lone surrogate, as broken titles have them, cannot be stored."""
    return value.encode("utf-8", "replace").decode()


def _plain_field(name: str, value: Any) -> Any:
    return "..." if name.lower() in _SECRET_NAMES else plain(value)
