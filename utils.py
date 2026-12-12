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


def sanitize_channel_name(name: str, max_length: int = 100) -> str:
    """Elimina menciones (@everyone, @here, @rol) y markdown de nombres de canal."""
    # Eliminar menciones
    name = name.replace("@everyone", "").replace("@here", "")
    # Eliminar menciones de roles/usuarios <@...>
    import re
    name = re.sub(r"<@!?&?\d+>", "", name)
    # Eliminar markdown básico
    name = name.replace("**", "").replace("__", "").replace("*", "").replace("_", "").replace("~", "").replace("`", "")
    # Recortar
    return name.strip()[:max_length]
