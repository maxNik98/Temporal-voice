from __future__ import annotations

from typing import Optional

import discord


def _int_or_none(value) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _member_target(user_id: int) -> discord.Object:
    """Objeto de usuario para overwrites aunque el miembro no esté en caché."""
    return discord.Object(id=user_id, type=discord.Member)
