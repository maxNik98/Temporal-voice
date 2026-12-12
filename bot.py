from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from constants import (
    CHAT_LABELS,
    DEFAULT_TEMPLATE,
    REGION_LABELS,
    WAITING_ROOM_PREFIX,
)
from interfaces import (
    ChannelManager,
    PermissionEngine,
    StateRepository,
    VoiceStateHandler,
)
from state import StateStore
from utils import _int_or_none, _member_target, sanitize_channel_name
from views import TempControlView


class RateLimitBucket:
    """Token bucket rate limiter per channel for Discord channel edits.

    Discord's global rate limit for channel edits is ~50 requests per 5 seconds.
    This bucket tracks requests per channel_id and enforces the limit with
    exponential backoff when rate limited.
    """

    def __init__(self, max_requests: int = 50, per_seconds: float = 5.0) -> None:
        self.max_requests = max_requests
        self.per_seconds = per_seconds
        self._buckets: dict[int, list[float]] = {}
        self._locks: dict[int, asyncio.Lock] = {}
        self._global_lock = asyncio.Lock()

    def _get_lock(self, channel_id: int) -> asyncio.Lock:
        lock = self._locks.get(channel_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[channel_id] = lock
        return lock

    def _cleanup_old_entries(self, channel_id: int, now: float) -> None:
        """Remove timestamps older than the window."""
        window_start = now - self.per_seconds
        bucket = self._buckets.get(channel_id, [])
        # Keep only entries within the window
        self._buckets[channel_id] = [t for t in bucket if t > window_start]

    async def acquire(self, channel_id: int) -> None:
        """Acquire a token from the bucket, waiting if rate limited.

        Uses exponential backoff when the bucket is full.
        """
        lock = self._get_lock(channel_id)
        async with lock:
            while True:
                now = time.monotonic()
                self._cleanup_old_entries(channel_id, now)
                bucket = self._buckets.setdefault(channel_id, [])

                if len(bucket) < self.max_requests:
                    # Token available
                    bucket.append(now)
                    return

                # Bucket full - calculate wait time until oldest entry expires
                oldest = bucket[0]
                wait_time = (oldest + self.per_seconds) - now
                if wait_time <= 0:
                    # Edge case: should have been cleaned up, retry
                    continue

                # Exponential backoff: wait a bit longer each time we're rate limited
                # Cap at 2 seconds to avoid excessive delays
                backoff = min(wait_time * 1.5, 2.0)
                await asyncio.sleep(backoff)
                # Loop will retry after sleep

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
STATE_FILE = DATA_DIR / "state.json"

DELETE_DELAY_SECONDS = 3

PERMISSIONS = discord.Permissions(
    manage_channels=True,
    manage_roles=True,
    view_channel=True,
    send_messages=True,
    embed_links=True,
    read_message_history=True,
    connect=True,
    move_members=True,
)

log_level = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=getattr(logging, log_level, logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("temporal_voice")


def _id_list(info: Optional[dict], key: str) -> list[int]:
    raw = info.get(key) if info else None
    if not isinstance(raw, list):
        return []
    ids: list[int] = []
    for value in raw:
        parsed = _int_or_none(value)
        if parsed is not None:
            ids.append(parsed)
    return ids


class TemporalVoiceBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.voice_states = True
        super().__init__(command_prefix="!", intents=intents, help_command=None)
        self.store = StateStore(STATE_FILE)
        self._delete_tasks: dict[int, asyncio.Task] = {}
        self._create_lock = asyncio.Lock()
        self._overwrite_locks: dict[int, asyncio.Lock] = {}
        self._rate_limit_bucket = RateLimitBucket(max_requests=50, per_seconds=5.0)

    async def close(self) -> None:
        tasks = list(self._delete_tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await super().close()

    async def setup_hook(self) -> None:
        self.add_view(TempControlView(self))
        self.tree.on_error = self._on_app_command_error
        self._register_commands()
        await self._sync_commands()

    async def _sync_commands(self) -> None:
        guild_id = _int_or_none(os.getenv("GUILD_ID"))
        try:
            if guild_id:
                await self.tree.sync(guild=discord.Object(id=guild_id))
                log.info("Comandos sincronizados en el servidor %s", guild_id)
            else:
                await self.tree.sync()
                log.info(
                    "Comandos sincronizados globalmente. Pueden tardar unos minutos "
                    "en aparecer; define GUILD_ID para que sea instantáneo."
                )
        except discord.HTTPException as exc:
            log.error("No se pudieron sincronizar los comandos: %s", exc)

    def _register_commands(self) -> None:
        @self.tree.command(
            name="setup",
            description="Crea o configura automáticamente los canales temporales.",
        )
        @app_commands.describe(
            hub="Canal hub. Si lo omites, el bot lo crea automáticamente.",
            categoria="Categoría de los canales. Si la omites, se usa la del hub o se crea una.",
            plantilla="Nombre de los canales. Usa {usuario} para el nombre del usuario.",
        )
        @app_commands.default_permissions(manage_guild=True)
        @app_commands.guild_only()
        @app_commands.check(lambda i: i.user.id == i.guild.owner_id)
        async def setup_command(
            interaction: discord.Interaction,
            hub: Optional[discord.VoiceChannel] = None,
            categoria: Optional[discord.CategoryChannel] = None,
            plantilla: Optional[str] = None,
        ) -> None:
            await self._setup(interaction, hub, categoria, plantilla)

        @self.tree.command(
            name="panel",
            description="Vuelve a enviar el panel de control a tu canal temporal.",
        )
        @app_commands.guild_only()
        async def panel_command(interaction: discord.Interaction) -> None:
            await self._panel(interaction)

    async def on_ready(self) -> None:
        if self.user is None:
            return
        await self.wait_until_ready()
        log.info("Conectado como %s (%s)", self.user, self.user.id)
        await self.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.watching,
                name="canales temporales | /setup",
            )
        )
        invite = discord.utils.oauth_url(
            self.user.id,
            permissions=PERMISSIONS,
            scopes=("bot", "applications.commands"),
        )
        log.info("Enlace para invitar al bot: %s", invite)
        await self.wait_until_ready()
        await self._reconcile_temp_channels()

    async def _reconcile_temp_channels(self) -> None:
        """Limpia canales temporales que quedaron vacíos tras un reinicio."""
        for guild in list(self.guilds):
            if not guild.me.guild_permissions.manage_channels:
                continue
            for channel_id in list(self.store.temp_ids_for_guild(guild.id)):
                channel = guild.get_channel(channel_id)
                if not isinstance(channel, discord.VoiceChannel):
                    await self.store.remove_temp(channel_id)
                    continue
                info = self.store.temp_info(channel_id) or {}
                if (
                    info.get("waiting_room_id")
                    and self.waiting_room(channel, info) is None
                ):
                    await self.store.update_temp(channel_id, waiting_room_id=None)
                if self._temp_is_empty(channel):
                    await self.delete_channel(
                        channel, "Canal temporal vacío al iniciar el bot"
                    )
                else:
                    # Vuelve a renderizar el panel con los botones nuevos.
                    await self.refresh_panel(channel)

    # ------------------------------------------------------------------
    # Utilidades de canales
    # ------------------------------------------------------------------

    async def delete_channel(
        self, channel: discord.VoiceChannel, reason: str
    ) -> None:
        self._cancel_delete(channel.id)
        info = self.store.temp_info(channel.id)
        waiting = self.waiting_room(channel, info)
        if waiting is not None:
            # Evita que el evento de borrado intente actualizar el canal principal.
            await self.store.update_temp(channel.id, waiting_room_id=None)
            try:
                await waiting.delete(reason="Canal temporal eliminado")
            except discord.HTTPException:
                pass
        deleted = False
        try:
            await channel.delete(reason=reason)
            deleted = True
        except discord.NotFound:
            deleted = True  # Ya no existe, considerar éxito
        except discord.HTTPException as exc:
            log.warning("No se pudo eliminar el canal %s: %s", channel.id, exc)
            deleted = False
        finally:
            # Siempre limpiar state si el canal fue borrado o ya no existe
            if deleted:
                log.info("Canal temporal eliminado: %s (%s)", channel.name, channel.id)
                await self.store.remove_temp(channel.id)
            else:
                log.error("Fallo eliminando canal %s, state NO removido", channel.id)

    def _schedule_delete(self, channel: discord.VoiceChannel) -> None:
        if channel.id in self._delete_tasks:
            return

        async def runner() -> None:
            try:
                await asyncio.sleep(DELETE_DELAY_SECONDS)
                fresh = channel.guild.get_channel(channel.id)
                if not isinstance(fresh, discord.VoiceChannel):
                    log.debug("Canal %s ya no existe, limpiando estado", channel.id)
                    await self.store.remove_temp(channel.id)
                    return
                if not fresh.guild.me.guild_permissions.manage_channels:
                    log.warning("Sin permiso manage_channels en %s, no se elimina %s", fresh.guild.id, fresh.id)
                    return
                if self._temp_is_empty(fresh):
                    await self.delete_channel(fresh, "Canal temporal vacío")
                else:
                    log.debug("Canal %s no está vacío, se omite eliminación", fresh.id)
            finally:
                self._delete_tasks.pop(channel.id, None)

        self._delete_tasks[channel.id] = asyncio.create_task(runner())

    def _temp_is_empty(self, channel: discord.VoiceChannel) -> bool:
        info = self.store.temp_info(channel.id)
        waiting = self.waiting_room(channel, info)
        return not channel.members and not (waiting and waiting.members)

    def waiting_room(
        self,
        channel: discord.VoiceChannel,
        info: Optional[dict] = None,
    ) -> Optional[discord.VoiceChannel]:
        info = info if info is not None else self.store.temp_info(channel.id)
        if info is None:
            return None
        waiting_id = _int_or_none(info.get("waiting_room_id"))
        if waiting_id is None:
            return None
        waiting = channel.guild.get_channel(waiting_id)
        return waiting if isinstance(waiting, discord.VoiceChannel) else None

    def _find_temp_by_waiting_room(
        self, guild: discord.Guild, waiting_id: int
    ) -> tuple[Optional[discord.VoiceChannel], dict]:
        for channel_id in self.store.temp_ids_for_guild(guild.id):
            info = self.store.temp_info(channel_id)
            if info is None:
                continue
            if _int_or_none(info.get("waiting_room_id")) == waiting_id:
                channel = guild.get_channel(channel_id)
                if isinstance(channel, discord.VoiceChannel):
                    return channel, info
        return None, {}

    def is_locked(
        self, channel: discord.VoiceChannel, info: Optional[dict] = None
    ) -> bool:
        info = info if info is not None else self.store.temp_info(channel.id)
        if info is None:
            return False
        locked = info.get("locked")
        if isinstance(locked, bool):
            return locked
        overwrite = channel.overwrites_for(channel.guild.default_role)
        return overwrite.connect is False

    def _get_overwrite_lock(self, channel_id: int) -> asyncio.Lock:
        lock = self._overwrite_locks.get(channel_id)
        if lock is None:
            lock = asyncio.Lock()
            self._overwrite_locks[channel_id] = lock
        return lock

    async def apply_overwrites(
        self, channel: discord.VoiceChannel, info: Optional[dict] = None
    ) -> None:
        """Recalcula los permisos del canal según whitelist, blacklist y chat."""
        info = info if info is not None else self.store.temp_info(channel.id)
        if info is None or channel.guild.me is None:
            return
        # Serializar por canal para evitar race conditions (last-write-wins)
        async with self._get_overwrite_lock(channel.id):
            await self._apply_overwrites_internal(channel, info)

    async def _apply_overwrites_internal(
        self, channel: discord.VoiceChannel, info: Optional[dict] = None
    ) -> None:
        info = info if info is not None else self.store.temp_info(channel.id)
        if info is None or channel.guild.me is None:
            return
        guild = channel.guild
        locked = self.is_locked(channel, info)
        waiting = self.waiting_room(channel, info)
        chat_mode = str(info.get("chat_mode") or "open")
        if chat_mode not in CHAT_LABELS:
            chat_mode = "open"

        owner_id = _int_or_none(info.get("owner_id"))
        whitelist = set(_id_list(info, "whitelist"))
        blacklist = set(_id_list(info, "blacklist"))
        whitelist.discard(owner_id)
        blacklist.discard(owner_id)
        whitelist -= blacklist

        overwrites = dict(channel.overwrites)
        managed_ids = set(whitelist) | set(blacklist)
        if owner_id is not None:
            managed_ids.add(owner_id)
        for key in list(overwrites):
            if getattr(key, "id", None) in managed_ids:
                overwrites.pop(key)

        # Cuando hay sala de espera, el canal principal no es visible para @everyone
        main_view_channel = not locked and waiting is None
        overwrites[guild.default_role] = discord.PermissionOverwrite(
            view_channel=main_view_channel,
            connect=not locked,
            send_messages=chat_mode == "open",
        )
        overwrites[guild.me] = discord.PermissionOverwrite(
            view_channel=True,
            connect=True,
            move_members=True,
            send_messages=True,
            embed_links=True,
            read_message_history=True,
        )
        if owner_id is not None:
            overwrites[_member_target(owner_id)] = discord.PermissionOverwrite(
                view_channel=True,
                connect=True,
                move_members=True,
                send_messages=True,
                read_message_history=True,
            )
        for user_id in whitelist:
            overwrites[_member_target(user_id)] = discord.PermissionOverwrite(
                view_channel=True,
                connect=True,
                send_messages=chat_mode != "closed",
                read_message_history=True,
            )
        for user_id in blacklist:
            overwrites[_member_target(user_id)] = discord.PermissionOverwrite(
                view_channel=True,
                connect=False,
                send_messages=False,
            )

        # Rate limit: acquire token before editing main channel
        await self._rate_limit_bucket.acquire(channel.id)
        try:
            await channel.edit(
                overwrites=overwrites,
                reason="Actualizar permisos del canal temporal",
            )
        except discord.HTTPException as exc:
            log.warning(
                "No se pudieron actualizar los permisos de %s: %s", channel.id, exc
            )

        # La sala de espera también respeta la blacklist y el bloqueo.
        if waiting is not None:
            waiting_overwrites = {
                guild.default_role: discord.PermissionOverwrite(
                    view_channel=not locked,
                    connect=not locked,
                    send_messages=not locked,
                ),
                guild.me: discord.PermissionOverwrite(
                    view_channel=True,
                    connect=True,
                    move_members=True,
                    send_messages=True,
                    embed_links=True,
                    read_message_history=True,
                ),
            }
            if owner_id is not None:
                waiting_overwrites[_member_target(owner_id)] = (
                    discord.PermissionOverwrite(
                        view_channel=True,
                        connect=True,
                        move_members=True,
                        send_messages=True,
                        read_message_history=True,
                    )
                )
            for user_id in whitelist:
                waiting_overwrites[_member_target(user_id)] = (
                    discord.PermissionOverwrite(
                        view_channel=True,
                        connect=True,
                        send_messages=True,
                        read_message_history=True,
                    )
                )
            for user_id in blacklist:
                waiting_overwrites[_member_target(user_id)] = (
                    discord.PermissionOverwrite(
                        view_channel=True,
                        connect=False,
                        send_messages=False,
                    )
                )
            # Rate limit: acquire token before editing waiting room (same bucket per channel)
            await self._rate_limit_bucket.acquire(channel.id)
            try:
                await waiting.edit(
                    overwrites=waiting_overwrites,
                    reason="Actualizar permisos de la sala de espera",
                )
            except discord.HTTPException as exc:
                log.warning(
                    "No se pudieron actualizar los permisos de la sala de espera "
                    "de %s: %s",
                    channel.id,
                    exc,
                )

    async def refresh_panel(self, channel: discord.VoiceChannel) -> None:
        info = self.store.temp_info(channel.id)
        if info is None:
            return
        message_id = _int_or_none(info.get("panel_message_id"))
        if message_id is None:
            return
        try:
            message = await channel.fetch_message(message_id)
        except discord.NotFound:
            # Mensaje borrado: reenviar panel nuevo
            await self.store.update_temp(channel.id, panel_message_id=None)
            try:
                panel = await channel.send(
                    embed=self.panel_embed(channel), view=TempControlView(self)
                )
                await self.store.update_temp(channel.id, panel_message_id=panel.id)
            except discord.HTTPException as exc:
                log.warning("No se pudo reenviar panel en %s: %s", channel.id, exc)
            return
        except discord.HTTPException:
            return
        try:
            await message.edit(
                embed=self.panel_embed(channel), view=TempControlView(self)
            )
        except discord.HTTPException as exc:
            log.debug("No se pudo actualizar el panel de %s: %s", channel.id, exc)
            # Si falla el edit, intentar reenviar
            try:
                panel = await channel.send(
                    embed=self.panel_embed(channel), view=TempControlView(self)
                )
                await self.store.update_temp(channel.id, panel_message_id=panel.id)
            except discord.HTTPException:
                pass

    async def change_owner(
        self,
        channel: discord.VoiceChannel,
        info: dict,
        new_owner_id: int,
        reason: str,
    ) -> None:
        guild = channel.guild
        old_owner_id = _int_or_none(info.get("owner_id"))
        if old_owner_id == new_owner_id:
            return

        whitelist = set(_id_list(info, "whitelist"))
        blacklist = set(_id_list(info, "blacklist"))
        if old_owner_id is not None:
            target = guild.get_member(old_owner_id)
            if target is None:
                try:
                    target = await guild.fetch_member(old_owner_id)
                except discord.HTTPException:
                    target = None
            target = target or _member_target(old_owner_id)
            overwrite: Optional[discord.PermissionOverwrite] = None
            if old_owner_id in blacklist:
                overwrite = discord.PermissionOverwrite(
                    view_channel=True, connect=False, send_messages=False
                )
            elif old_owner_id in whitelist:
                overwrite = discord.PermissionOverwrite(
                    view_channel=True,
                    connect=True,
                    send_messages=True,
                    read_message_history=True,
                )
            try:
                await channel.set_permissions(
                    target, overwrite=overwrite, reason=reason
                )
            except discord.HTTPException:
                pass

        await self.store.update_temp(
            channel.id, owner_id=new_owner_id, claim_allowed=False
        )
        fresh = self.store.temp_info(channel.id) or {}
        await self.apply_overwrites(channel, fresh)
        await self.refresh_panel(channel)

    async def enable_waiting_room(
        self, channel: discord.VoiceChannel, info: Optional[dict] = None
    ) -> Optional[discord.VoiceChannel]:
        info = info if info is not None else self.store.temp_info(channel.id)
        if info is None or channel.guild.me is None:
            return None
        existing = self.waiting_room(channel, info)
        if existing is not None:
            return existing

        owner_id = _int_or_none(info.get("owner_id"))
        overwrites = {
            channel.guild.default_role: discord.PermissionOverwrite(
                view_channel=False, connect=False, send_messages=False
            ),
            channel.guild.me: discord.PermissionOverwrite(
                view_channel=True,
                connect=True,
                move_members=True,
                send_messages=True,
                embed_links=True,
                read_message_history=True,
            ),
        }
        if owner_id is not None:
            overwrites[_member_target(owner_id)] = discord.PermissionOverwrite(
                view_channel=True,
                connect=True,
                move_members=True,
                send_messages=True,
                read_message_history=True,
            )
        try:
            waiting = await channel.guild.create_voice_channel(
                name=f"{WAITING_ROOM_PREFIX}{channel.name}"[:100],
                category=channel.category,
                overwrites=overwrites,
                reason="Sala de espera del canal temporal",
            )
        except discord.HTTPException as exc:
            log.warning(
                "No se pudo crear la sala de espera de %s: %s", channel.id, exc
            )
            return None

        # Transacción: aplicar overwrites ANTES de guardar state
        fresh = {**info, "waiting_room_id": waiting.id}
        try:
            await self.apply_overwrites(channel, fresh)
        except discord.HTTPException as exc:
            log.warning(
                "Fallo aplicando permisos tras crear waiting room %s: %s",
                waiting.id, exc
            )
            # Rollback: borrar waiting room
            try:
                await waiting.delete(reason="Rollback: fallo permisos")
            except discord.HTTPException:
                pass
            return None

        await self.store.update_temp(channel.id, waiting_room_id=waiting.id)
        try:
            await waiting.send(
                "⏳ Espera aquí. El dueño del canal te admitirá cuando esté listo."
            )
        except discord.HTTPException:
            pass
        await self.refresh_panel(channel)
        return waiting

    async def disable_waiting_room(
        self, channel: discord.VoiceChannel, info: Optional[dict] = None
    ) -> None:
        info = info if info is not None else self.store.temp_info(channel.id)
        waiting = self.waiting_room(channel, info)
        if waiting is not None:
            await self.store.update_temp(channel.id, waiting_room_id=None)
            try:
                await waiting.delete(reason="Sala de espera desactivada")
            except discord.HTTPException:
                pass
        else:
            await self.store.update_temp(channel.id, waiting_room_id=None)
        fresh = self.store.temp_info(channel.id) or {}
        await self.apply_overwrites(channel, fresh)
        await self.refresh_panel(channel)
        if self._temp_is_empty(channel):
            self._schedule_delete(channel)

    async def rename_waiting_room(
        self, channel: discord.VoiceChannel, name: str
    ) -> None:
        waiting = self.waiting_room(channel)
        if waiting is None:
            return
        try:
            await waiting.edit(
                name=f"{WAITING_ROOM_PREFIX}{name}"[:100],
                reason="Nombre del canal temporal actualizado",
            )
        except discord.HTTPException:
            pass

    def _cancel_delete(self, channel_id: int) -> None:
        task = self._delete_tasks.get(channel_id)
        if task is not None:
            task.cancel()  # Cancelar siempre, da igual si está done o no
        # Siempre remover del dict para evitar memory leaks
        self._delete_tasks.pop(channel_id, None)

    async def _handle_owner_leave(
        self,
        channel: discord.VoiceChannel,
        info: dict,
        left_member: discord.Member,
    ) -> None:
        """Maneja la salida del owner: transfiere ownership o programa borrado."""
        waiting = self.waiting_room(channel)
        
        # Buscar candidato a nuevo owner
        new_owner: Optional[discord.Member] = None
        
        # Prioridad 1: Miembros en whitelist que estén en el canal
        whitelist = set(_id_list(info, "whitelist"))
        for member in channel.members:
            if not member.bot and member.id in whitelist:
                new_owner = member
                break
        
        # Prioridad 2: Miembros en waiting room (si hay claim_allowed)
        if new_owner is None and info.get("claim_allowed") and self.waiting_room(channel):
            waiting = self.waiting_room(channel)
            if waiting:
                for member in waiting.members:
                    if not member.bot:
                        new_owner = member
                        break
        
        # Prioridad 3: Cualquier miembro en el canal
        if new_owner is None:
            for member in channel.members:
                if not member.bot:
                    new_owner = member
                    break
        
        if new_owner is not None:
            # Transferir ownership
            await self.change_owner(
                channel,
                self.store.temp_info(channel.id) or {},
                new_owner.id,
                reason=f"Owner anterior ({left_member}) salió del canal"
            )
            try:
                await channel.send(f"👑 {new_owner.mention} es ahora el dueño del canal (owner anterior salió).")
            except discord.HTTPException:
                pass
        else:
            # No hay nadie más: si no hay waiting room activa, programa borrado
            waiting = self.waiting_room(channel)
            if waiting is None:
                self._schedule_delete(channel)
            else:
                # Hay waiting room pero nadie en main: deixar waiting activa
                pass

    async def _resolve_member(
        self, guild: discord.Guild, member
    ) -> Optional[discord.Member]:
        if isinstance(member, discord.Member):
            return member
        cached = guild.get_member(member.id)
        if cached is not None:
            return cached
        try:
            return await guild.fetch_member(member.id)
        except discord.HTTPException:
            return None

    async def _find_owned_channel(
        self, guild: discord.Guild, owner_id: int
    ) -> Optional[discord.VoiceChannel]:
        found: Optional[discord.VoiceChannel] = None
        stale: list[int] = []
        for channel_id in self.store.temp_ids_for_guild(guild.id):
            info = self.store.temp_info(channel_id)
            if info is None:
                continue
            if _int_or_none(info.get("owner_id")) != owner_id:
                continue
            channel = guild.get_channel(channel_id)
            if isinstance(channel, discord.VoiceChannel):
                if found is None:
                    found = channel
            else:
                stale.append(channel_id)
        for channel_id in stale:
            await self.store.remove_temp(channel_id)
        return found

    async def _create_temp_channel(
        self, member: discord.Member, hub: discord.VoiceChannel
    ) -> None:
        guild = member.guild
        config = self.store.guild_config(guild.id)
        if config is None or guild.me is None:
            return

        async with self._create_lock:
            existing = await self._find_owned_channel(guild, member.id)
            if existing is not None:
                self._cancel_delete(existing.id)
                try:
                    await member.move_to(
                        existing, reason="Volviendo a su canal temporal"
                    )
                except discord.HTTPException as exc:
                    log.info("No se pudo mover a %s a su canal: %s", member, exc)
                return

            category: Optional[discord.CategoryChannel] = None
            category_id = _int_or_none(config.get("category_id"))
            if category_id is not None:
                maybe = guild.get_channel(category_id)
                if isinstance(maybe, discord.CategoryChannel):
                    category = maybe
            if category is None and isinstance(
                hub.category, discord.CategoryChannel
            ):
                category = hub.category
            if category is not None and not category.permissions_for(
                guild.me
            ).manage_channels:
                log.warning(
                    "Sin permisos en la categoría %s; se creará sin categoría",
                    category.id,
                )
                category = None

            template = str(config.get("template") or DEFAULT_TEMPLATE)
            safe_name = sanitize_channel_name(member.display_name)
            name = template.replace("{usuario}", safe_name)[:100].strip()
            if not name:
                name = f"🔊 {safe_name}"[:100]

            overwrites = {
                guild.default_role: discord.PermissionOverwrite(
                    view_channel=False, connect=False
                ),
                member: discord.PermissionOverwrite(
                    view_channel=True,
                    connect=True,
                    move_members=True,
                    send_messages=True,
                    read_message_history=True,
                ),
                guild.me: discord.PermissionOverwrite(
                    view_channel=True,
                    connect=True,
                    move_members=True,
                    send_messages=True,
                    embed_links=True,
                    read_message_history=True,
                ),
            }

            try:
                channel = await guild.create_voice_channel(
                    name=name,
                    category=category,
                    overwrites=overwrites,
                    user_limit=0,
                    reason=f"Canal temporal para {member}",
                )
            except discord.Forbidden:
                log.error("Sin permisos para crear canales en %s", guild.id)
                return
            except discord.HTTPException as exc:
                log.error("No se pudo crear el canal temporal: %s", exc)
                return

            await self.store.add_temp(channel.id, member.id, guild.id)
            log.info(
                "Canal temporal creado: %s (%s) para %s",
                channel.name,
                channel.id,
                member,
            )

            try:
                await member.move_to(channel, reason="Canal temporal creado")
            except discord.HTTPException as exc:
                log.info("No se pudo mover a %s al canal nuevo: %s", member, exc)
                await self.delete_channel(
                    channel, "El usuario salió antes de ser movido"
                )
                return

            try:
                panel = await channel.send(
                    embed=self.panel_embed(channel), view=TempControlView(self)
                )
                await self.store.update_temp(channel.id, panel_message_id=panel.id)
            except discord.HTTPException as exc:
                log.warning(
                    "No se pudo enviar el panel en %s: %s", channel.id, exc
                )

    def panel_embed(self, channel: discord.VoiceChannel) -> discord.Embed:
        info = self.store.temp_info(channel.id) or {}
        owner_id = _int_or_none(info.get("owner_id"))
        locked = self.is_locked(channel, info)
        waiting = self.waiting_room(channel, info)
        chat_mode = str(info.get("chat_mode") or "open")
        chat_label = CHAT_LABELS.get(chat_mode, CHAT_LABELS["open"])
        region = str(info.get("region") or "automatic")
        region_label = REGION_LABELS.get(region, region)
        whitelist = _id_list(info, "whitelist")
        blacklist = _id_list(info, "blacklist")
        claim_allowed = bool(info.get("claim_allowed"))

        if waiting is not None:
            state = f"⏳ Sala de espera ({len(waiting.members)})"
            color = discord.Color.orange()
            waiting_value = waiting.mention
        elif locked:
            state = "🔒 Bloqueado"
            color = discord.Color.dark_red()
            waiting_value = "Desactivada"
        else:
            state = "🔓 Abierto"
            color = discord.Color.blurple()
            waiting_value = "Desactivada"

        embed = discord.Embed(
            title="🔊 Canal temporal",
            description=(
                "Administra tu canal con los botones de abajo.\n"
                "Cuando quede vacío (y sin gente en la sala de espera), "
                "se eliminará automáticamente."
            ),
            color=color,
        )
        embed.add_field(
            name="Dueño",
            value=f"<@{owner_id}>" if owner_id else "Desconocido",
            inline=True,
        )
        embed.add_field(name="Estado", value=state, inline=True)
        embed.add_field(
            name="Límite",
            value=str(channel.user_limit) if channel.user_limit else "Sin límite",
            inline=True,
        )
        embed.add_field(name="Chat", value=f"💬 {chat_label}", inline=True)
        embed.add_field(name="Región", value=f"🌍 {region_label}", inline=True)
        embed.add_field(
            name="Reclamo",
            value="🔑 Permitido" if claim_allowed else "🔒 No permitido",
            inline=True,
        )
        embed.add_field(
            name="Whitelist",
            value=f"✅ {len(whitelist)} usuario(s)",
            inline=True,
        )
        embed.add_field(
            name="Blacklist",
            value=f"⛔ {len(blacklist)} usuario(s)",
            inline=True,
        )
        embed.add_field(name="Sala de espera", value=waiting_value, inline=True)
        embed.set_footer(text=f"ID del canal: {channel.id}")
        return embed

    @staticmethod
    def can_manage(interaction: discord.Interaction, info: dict) -> bool:
        if interaction.user.id == _int_or_none(info.get("owner_id")):
            return True
        perms = getattr(interaction.user, "guild_permissions", None)
        return bool(perms and perms.manage_channels)

    # ------------------------------------------------------------------
    # Eventos
    # ------------------------------------------------------------------

    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        if getattr(member, "bot", False):
            return

        # 1) Detección unificada de "entró al hub" AL INICIO.
        # Esto evita race conditions cuando el usuario se mueve del hub a su canal temporal.
        # Solo dispara si: antes NO estaba en el hub Y después SÍ está en el hub.
        if after.channel is not None and before.channel != after.channel:
            config = self.store.guild_config(after.channel.guild.id)
            hub_id = _int_or_none(config.get("hub_channel_id")) if config else None
            before_hub = before.channel is not None and before.channel.id == hub_id
            if hub_id is not None and after.channel.id == hub_id and not before_hub:
                resolved = await self._resolve_member(after.channel.guild, member)
                if resolved is not None:
                    await self._create_temp_channel(resolved, after.channel)
                    # IMPORTANTE: return temprano para no ejecutar el resto de lógica
                    # con el estado previo (before.channel == hub).
                    return

        # 2) Resto de lógica: cancelar borrados, sala de espera, etc.
        if after.channel is not None:
            self._cancel_delete(after.channel.id)
            parent, parent_info = self._find_temp_by_waiting_room(
                after.channel.guild, after.channel.id
            )
            if parent is not None:
                self._cancel_delete(parent.id)
                if before.channel != after.channel:
                    owner_id = _int_or_none(parent_info.get("owner_id"))
                    if owner_id != member.id:
                        content = f"⏳ {member.mention} está en la sala de espera."
                        if owner_id is not None:
                            content += f" <@{owner_id}>"
                        try:
                            await parent.send(content)
                        except discord.HTTPException:
                            pass

        # 3) NUEVO: Manejar salida de owner del canal temporal
        if before.channel is not None and before.channel != after.channel:
            # Verificar si salía de un canal temporal
            temp: Optional[discord.VoiceChannel] = None
            if self.store.temp_info(before.channel.id) is not None:
                temp = before.channel
            else:
                temp, temp_info = self._find_temp_by_waiting_room(
                    before.channel.guild, before.channel.id
                )
            
            if temp is not None:
                info = self.store.temp_info(temp.id) or {}
                owner_id = _int_or_none(info.get("owner_id"))
                
                # Si el que sale es el owner
                if owner_id == member.id:
                    await self._handle_owner_leave(temp, info, member)

        # 4) Programar borrado si canal quedó vacío
        if before.channel is not None and before.channel != after.channel:
            temp: Optional[discord.VoiceChannel] = None
            if self.store.temp_info(before.channel.id) is not None:
                temp = before.channel
            else:
                temp, _ = self._find_temp_by_waiting_room(
                    before.channel.guild, before.channel.id
                )
            if temp is not None and self._temp_is_empty(temp):
                self._schedule_delete(temp)

    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        self._cancel_delete(channel.id)
        info = self.store.temp_info(channel.id)
        if info is not None:
            await self.store.remove_temp(channel.id)
            waiting = self.waiting_room(channel, info)
            if waiting is not None:
                try:
                    await waiting.delete(reason="Canal temporal eliminado")
                except discord.HTTPException:
                    pass
        else:
            parent, _ = self._find_temp_by_waiting_room(channel.guild, channel.id)
            if parent is not None:
                await self.store.update_temp(parent.id, waiting_room_id=None)
                await self.apply_overwrites(parent)
                await self.refresh_panel(parent)
                if self._temp_is_empty(parent):
                    self._schedule_delete(parent)

        config = self.store.guild_config(channel.guild.id)
        if config is not None and _int_or_none(config.get("hub_channel_id")) == channel.id:
            await self.store.clear_guild_config(channel.guild.id)
            log.info("El canal hub fue eliminado; configuración borrada.")

    async def on_guild_remove(self, guild: discord.Guild) -> None:
        await self.store.clear_guild(guild.id)
        log.info("El bot salió del servidor %s; datos borrados.", guild.id)

    async def _on_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        if isinstance(error, app_commands.CommandInvokeError):
            error = error.original

        if isinstance(error, app_commands.MissingPermissions):
            message = "No tienes permisos para usar este comando."
        elif isinstance(error, app_commands.CheckFailure):
            message = "No puedes usar este comando aquí."
        else:
            command = getattr(interaction.command, "name", "desconocido")
            log.error("Error en el comando %s: %s", command, error, exc_info=error)
            message = "Ocurrió un error inesperado. Revisa los logs del bot."

        try:
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except discord.HTTPException:
            pass

    async def on_error(self, event_method: str, *args, **kwargs) -> None:
        log.exception("Error no controlado en el evento %s", event_method)

    # ------------------------------------------------------------------
    # Comandos
    # ------------------------------------------------------------------

    async def _setup(
        self,
        interaction: discord.Interaction,
        hub: Optional[discord.VoiceChannel] = None,
        categoria: Optional[discord.CategoryChannel] = None,
        plantilla: Optional[str] = None,
    ) -> None:
        if interaction.guild is None or not isinstance(
            interaction.user, discord.Member
        ):
            await interaction.response.send_message(
                "Este comando solo funciona en un servidor.", ephemeral=True
            )
            return

        # Confirmar la interacción de inmediato: crear canales puede tardar y
        # Discord invalida la interacción si no se responde en 3 segundos.
        await interaction.response.defer(ephemeral=True, thinking=True)

        guild = interaction.guild
        if interaction.user.id != guild.owner_id:
            await interaction.followup.send(
                "Solo el **owner del servidor** puede usar este comando.", ephemeral=True
            )
            return

        me = guild.me
        if me is None:
            await interaction.followup.send(
                "No pude obtener mis permisos en este servidor.", ephemeral=True
            )
            return

        missing: list[str] = []
        if not me.guild_permissions.manage_channels:
            missing.append("Gestionar canales")
        if not me.guild_permissions.manage_roles:
            missing.append("Gestionar roles")
        if not me.guild_permissions.move_members:
            missing.append("Mover miembros")

        if hub is not None:
            if not hub.permissions_for(me).view_channel:
                missing.append(f"Ver el canal {hub.mention}")
            if not hub.permissions_for(me).connect:
                missing.append(f"Conectarse a {hub.mention}")

        target_category = categoria
        if target_category is None and hub is not None:
            target_category = hub.category
        if (
            isinstance(target_category, discord.CategoryChannel)
            and not target_category.permissions_for(me).manage_channels
        ):
            missing.append(f"Gestionar canales en {target_category.mention}")

        if missing:
            await interaction.followup.send(
                "Me faltan estos permisos:\n- " + "\n- ".join(missing),
                ephemeral=True,
            )
            return

        created_category = False
        created_hub = False

        if target_category is None:
            try:
                target_category = await guild.create_category(
                    name="Canales temporales",
                    overwrites={
                        guild.default_role: discord.PermissionOverwrite(
                            view_channel=True, connect=True
                        ),
                        me: discord.PermissionOverwrite(
                            view_channel=True,
                            connect=True,
                            manage_channels=True,
                            manage_roles=True,
                            move_members=True,
                            send_messages=True,
                            embed_links=True,
                            read_message_history=True,
                        ),
                    },
                    reason="Categoría para canales temporales",
                )
                created_category = True
            except discord.HTTPException as exc:
                log.error("No se pudo crear la categoría: %s", exc)
                await interaction.followup.send(
                    "No pude crear la categoría. Revisa que tenga el permiso "
                    "**Gestionar canales**.",
                    ephemeral=True,
                )
                return

        if hub is None:
            try:
                hub = await guild.create_voice_channel(
                    name="➕ Crear canal",
                    category=target_category,
                    overwrites={
                        guild.default_role: discord.PermissionOverwrite(
                            view_channel=True, connect=True
                        ),
                        me: discord.PermissionOverwrite(
                            view_channel=True,
                            connect=True,
                            manage_channels=True,
                            manage_roles=True,
                            move_members=True,
                            send_messages=True,
                            embed_links=True,
                            read_message_history=True,
                        ),
                    },
                    reason="Canal hub para canales temporales",
                )
                created_hub = True
            except discord.HTTPException as exc:
                log.error("No se pudo crear el canal hub: %s", exc)
                if created_category and isinstance(
                    target_category, discord.CategoryChannel
                ):
                    try:
                        await target_category.delete(
                            reason="No se pudo crear el canal hub"
                        )
                    except discord.HTTPException:
                        pass
                await interaction.followup.send(
                    "No pude crear el canal hub. Revisa que tenga el permiso "
                    "**Gestionar canales**.",
                    ephemeral=True,
                )
                return

        template = (plantilla or DEFAULT_TEMPLATE).strip()[:100] or DEFAULT_TEMPLATE
        await self.store.set_guild_config(
            guild.id,
            hub_channel_id=hub.id,
            category_id=target_category.id
            if isinstance(target_category, discord.CategoryChannel)
            else None,
            template=template,
        )

        embed = discord.Embed(
            title="✅ Configuración guardada",
            description=(
                f"Los usuarios que entren a {hub.mention} recibirán su propio "
                "canal temporal."
            ),
            color=discord.Color.green(),
        )
        embed.add_field(name="Canal hub", value=hub.mention, inline=True)
        embed.add_field(
            name="Categoría",
            value=target_category.mention
            if isinstance(target_category, discord.CategoryChannel)
            else "Sin categoría",
            inline=True,
        )
        embed.add_field(name="Plantilla", value=template, inline=False)

        if created_hub or created_category:
            created: list[str] = []
            if created_category and isinstance(
                target_category, discord.CategoryChannel
            ):
                created.append(f"Categoría {target_category.mention}")
            if created_hub:
                created.append(f"Canal hub {hub.mention}")
            embed.add_field(
                name="Creado automáticamente",
                value="\n".join(created),
                inline=False,
            )

        embed.add_field(
            name="Siguiente paso",
            value="Entra al canal hub para probar. Usa `/panel` dentro de un "
            "canal temporal para volver a mostrar sus controles.",
            inline=False,
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    async def _panel(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        if not isinstance(channel, discord.VoiceChannel):
            await interaction.response.send_message(
                "Usa este comando dentro de un canal de voz temporal.",
                ephemeral=True,
            )
            return
        info = self.store.temp_info(channel.id)
        if info is None:
            await interaction.response.send_message(
                "Este canal no es un canal temporal.", ephemeral=True
            )
            return
        if not self.can_manage(interaction, info):
            await interaction.response.send_message(
                "Solo el dueño del canal (o un administrador) puede usar este comando.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=self.panel_embed(channel), view=TempControlView(self)
        )
        try:
            message = await interaction.original_response()
        except discord.HTTPException:
            return
        await self.store.update_temp(channel.id, panel_message_id=message.id)


def main() -> None:
    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token:
        raise SystemExit(
            "Falta DISCORD_TOKEN. Créalo en el archivo .env o en las variables "
            "de entorno del hosting."
        )
    bot = TemporalVoiceBot()
    bot.run(token)


if __name__ == "__main__":
    main()
