from __future__ import annotations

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
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                loaded = json.load(handle)
            if isinstance(loaded, dict):
                self.data["guilds"] = loaded.get("guilds") or {}
                self.data["temp_channels"] = loaded.get("temp_channels") or {}
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("No se pudo leer %s: %s", self.path, exc)

    def save(self) -> None:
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

    def set_guild_config(self, guild_id: int, **values: Any) -> None:
        self.data["guilds"][str(guild_id)] = values
        self.save()

    def clear_guild_config(self, guild_id: int) -> None:
        if self.data["guilds"].pop(str(guild_id), None) is not None:
            self.save()

    def temp_info(self, channel_id: int) -> Optional[dict[str, Any]]:
        return self.data["temp_channels"].get(str(channel_id))

    def add_temp(self, channel_id: int, owner_id: int, guild_id: int) -> None:
        self.data["temp_channels"][str(channel_id)] = {
            "owner_id": owner_id,
            "guild_id": guild_id,
            "whitelist": [],
            "blacklist": [],
            "locked": False,
            "chat_mode": "open",
            "claim_allowed": False,
            "waiting_room_id": None,
            "region": None,
            "panel_message_id": None,
        }
        self.save()

    def update_temp(self, channel_id: int, **values: Any) -> None:
        info = self.data["temp_channels"].get(str(channel_id))
        if info is None:
            return
        info.update(values)
        self.save()

    def update_owner(self, channel_id: int, owner_id: int) -> None:
        info = self.data["temp_channels"].get(str(channel_id))
        if info is not None:
            info["owner_id"] = owner_id
            self.save()

    def remove_temp(self, channel_id: int) -> None:
        if self.data["temp_channels"].pop(str(channel_id), None) is not None:
            self.save()

    def temp_ids_for_guild(self, guild_id: int) -> list[int]:
        channel_ids: list[int] = []
        for raw_id, info in self.data["temp_channels"].items():
            try:
                if int(info.get("guild_id", 0)) == guild_id:
                    channel_ids.append(int(raw_id))
            except (TypeError, ValueError):
                continue
        return channel_ids

    def clear_guild(self, guild_id: int) -> None:
        changed = self.data["guilds"].pop(str(guild_id), None) is not None
        for raw_id, info in list(self.data["temp_channels"].items()):
            try:
                if int(info.get("guild_id", 0)) == guild_id:
                    self.data["temp_channels"].pop(raw_id, None)
                    changed = True
            except (TypeError, ValueError):
                continue
        if changed:
            self.save()
