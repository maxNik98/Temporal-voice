from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Optional, Protocol, runtime_checkable

import discord
from discord.abc import GuildChannel

if TYPE_CHECKING:
    from bot import TemporalVoiceBot


@runtime_checkable
class StateRepository(Protocol):
    """Abstract persistence interface for guild config and temp channel state."""

    def guild_config(self, guild_id: int) -> Optional[dict]: ...

    async def set_guild_config(self, guild_id: int, **values) -> None: ...

    async def clear_guild_config(self, guild_id: int) -> None: ...

    def temp_info(self, channel_id: int) -> Optional[dict]: ...

    async def add_temp(self, channel_id: int, owner_id: int, guild_id: int) -> None: ...

    async def update_temp(self, channel_id: int, **values) -> None: ...

    async def update_owner(self, channel_id: int, owner_id: int) -> None: ...

    async def remove_temp(self, channel_id: int) -> None: ...

    def temp_ids_for_guild(self, guild_id: int) -> list[int]: ...

    async def clear_guild(self, guild_id: int) -> None: ...


@runtime_checkable
class PermissionEngine(Protocol):
    """Abstract permission computation interface for temp channels."""

    def is_locked(
        self, channel: discord.VoiceChannel, info: Optional[dict] = None
    ) -> bool: ...

    def waiting_room(
        self,
        channel: discord.VoiceChannel,
        info: Optional[dict] = None,
    ) -> Optional[discord.VoiceChannel]: ...

    async def apply_overwrites(
        self, channel: discord.VoiceChannel, info: Optional[dict] = None
    ) -> None: ...

    async def _apply_overwrites_internal(
        self, channel: discord.VoiceChannel, info: Optional[dict] = None
    ) -> None: ...


@runtime_checkable
class ChannelManager(Protocol):
    """Abstract channel CRUD and management interface for temp channels."""

    def _temp_is_empty(self, channel: discord.VoiceChannel) -> bool: ...

    def _find_temp_by_waiting_room(
        self, guild: discord.Guild, waiting_id: int
    ) -> tuple[Optional[discord.VoiceChannel], dict]: ...

    def _get_overwrite_lock(self, channel_id: int) -> asyncio.Lock: ...

    async def delete_channel(
        self, channel: discord.VoiceChannel, reason: str
    ) -> None: ...

    def _schedule_delete(self, channel: discord.VoiceChannel) -> None: ...

    def _cancel_delete(self, channel_id: int) -> None: ...

    async def enable_waiting_room(
        self, channel: discord.VoiceChannel, info: Optional[dict] = None
    ) -> Optional[discord.VoiceChannel]: ...

    async def disable_waiting_room(
        self, channel: discord.VoiceChannel, info: Optional[dict] = None
    ) -> None: ...

    async def rename_waiting_room(
        self, channel: discord.VoiceChannel, name: str
    ) -> None: ...

    async def change_owner(
        self,
        channel: discord.VoiceChannel,
        info: dict,
        new_owner_id: int,
        reason: str,
    ) -> None: ...

    async def _create_temp_channel(
        self, member: discord.Member, hub: discord.VoiceChannel
    ) -> None: ...

    async def _setup(
        self,
        interaction: discord.Interaction,
        hub: Optional[discord.VoiceChannel] = None,
        categoria: Optional[discord.CategoryChannel] = None,
        plantilla: Optional[str] = None,
    ) -> None: ...

    def panel_embed(self, channel: discord.VoiceChannel) -> discord.Embed: ...

    async def refresh_panel(self, channel: discord.VoiceChannel) -> None: ...

    @staticmethod
    def can_manage(interaction: discord.Interaction, info: dict) -> bool: ...


@runtime_checkable
class VoiceStateHandler(Protocol):
    """Abstract voice event handler interface."""

    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None: ...

    async def on_guild_channel_delete(self, channel: GuildChannel) -> None: ...

    async def on_guild_remove(self, guild: discord.Guild) -> None: ...
