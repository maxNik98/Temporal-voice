from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger("temporal_voice.state")


class StateStore:
    """Guarda la configuración por servidor y los canales temporales activos."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.data: dict[str, Any] = {"guilds": {}, "temp_channels": {}}
        self._lock = asyncio.Lock()
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                loaded = json.load(handle)
            if isinstance(loaded, dict):
                guilds = loaded.get("guilds") or {}
                temp_channels = loaded.get("temp_channels") or {}
                # Normalize keys to strings for consistency
                self.data["guilds"] = {str(k): v for k, v in guilds.items()}
                self.data["temp_channels"] = {str(k): v for k, v in temp_channels.items()}
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("No se pudo leer %s: %s", self.path, exc)

    async def save(self) -> None:
        async with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_path = tempfile.mkstemp(
                dir=self.path.parent, prefix=".state-", suffix=".json"
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(self.data, handle, ensure_ascii=False, indent=2)
                    handle.write("\n")
                os.replace(tmp_path, self.path)
            except Exception:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
                raise

    def guild_config(self, guild_id: int) -> Optional[dict[str, Any]]:
        return self.data["guilds"].get(str(guild_id))

    async def set_guild_config(self, guild_id: int, **values: Any) -> None:
        self.data["guilds"][str(guild_id)] = values
        await self.save()

    async def clear_guild_config(self, guild_id: int) -> None:
        if self.data["guilds"].pop(str(guild_id), None) is not None:
            await self.save()

    def temp_info(self, channel_id: int) -> Optional[dict[str, Any]]:
        return self.data["temp_channels"].get(str(channel_id))

    async def add_temp(self, channel_id: int, owner_id: int, guild_id: int) -> None:
        self.data["temp_channels"][str(channel_id)] = {
            "owner_id": owner_id,
            "guild_id": guild_id,
            "whitelist": [],
            "blacklist": [],
            "locked": True,
            "chat_mode": "open",
            "claim_allowed": False,
            "waiting_room_id": None,
            "region": None,
            "panel_message_id": None,
        }
        await self.save()

    async def update_temp(self, channel_id: int, **values: Any) -> None:
        info = self.data["temp_channels"].get(str(channel_id))
        if info is None:
            return
        allowed_keys = {
            "owner_id",
            "whitelist",
            "blacklist",
            "locked",
            "chat_mode",
            "claim_allowed",
            "waiting_room_id",
            "region",
            "panel_message_id",
        }
        for key, value in values.items():
            if key not in allowed_keys:
                continue
            if key in ("whitelist", "blacklist") and not isinstance(value, list):
                continue
            if key in ("locked", "claim_allowed") and not isinstance(value, bool):
                continue
            if key in ("chat_mode", "region") and not isinstance(value, (str, type(None))):
                continue
            if key == "waiting_room_id" and not isinstance(value, (int, type(None))):
                continue
            if key == "panel_message_id" and not isinstance(value, (int, type(None))):
                continue
            info[key] = value
        await self.save()

    async def update_owner(self, channel_id: int, owner_id: int) -> None:
        info = self.data["temp_channels"].get(str(channel_id))
        if info is not None:
            info["owner_id"] = owner_id
            await self.save()

    async def remove_temp(self, channel_id: int) -> None:
        if self.data["temp_channels"].pop(str(channel_id), None) is not None:
            await self.save()

    def temp_ids_for_guild(self, guild_id: int) -> list[int]:
        channel_ids: list[int] = []
        for raw_id, info in self.data["temp_channels"].items():
            try:
                if int(info.get("guild_id", 0)) == guild_id:
                    channel_ids.append(int(raw_id))
            except (TypeError, ValueError):
                continue
        return channel_ids

    async def clear_guild(self, guild_id: int) -> None:
        changed = self.data["guilds"].pop(str(guild_id), None) is not None
        for raw_id, info in list(self.data["temp_channels"].items()):
            try:
                if int(info.get("guild_id", 0)) == guild_id:
                    self.data["temp_channels"].pop(raw_id, None)
                    changed = True
            except (TypeError, ValueError):
                continue
        if changed:
            await self.save()
