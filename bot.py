from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from state import StateStore
from views import TempControlView

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
STATE_FILE = DATA_DIR / "state.json"

DEFAULT_TEMPLATE = "🔊 {usuario}"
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

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("temporal_voice")


def _int_or_none(value) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class TemporalVoiceBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.voice_states = True
        super().__init__(command_prefix="!", intents=intents, help_command=None)
        self.store = StateStore(STATE_FILE)
        self._delete_tasks: dict[int, asyncio.Task] = {}
        self._create_lock = asyncio.Lock()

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
        await self._reconcile_temp_channels()

    async def _reconcile_temp_channels(self) -> None:
        """Limpia canales temporales que quedaron vacíos tras un reinicio."""
        for guild in list(self.guilds):
            for channel_id in self.store.temp_ids_for_guild(guild.id):
                channel = guild.get_channel(channel_id)
                if not isinstance(channel, discord.VoiceChannel):
                    self.store.remove_temp(channel_id)
                    continue
                if not channel.members:
                    await self.delete_channel(
                        channel, "Canal temporal vacío al iniciar el bot"
                    )

    # ------------------------------------------------------------------
    # Utilidades de canales
    # ------------------------------------------------------------------

    async def delete_channel(
        self, channel: discord.VoiceChannel, reason: str
    ) -> None:
        self._cancel_delete(channel.id)
        try:
            await channel.delete(reason=reason)
            log.info("Canal temporal eliminado: %s (%s)", channel.name, channel.id)
        except discord.NotFound:
            pass
        except discord.HTTPException as exc:
            log.warning("No se pudo eliminar el canal %s: %s", channel.id, exc)
        finally:
            self.store.remove_temp(channel.id)

    def _schedule_delete(self, channel: discord.VoiceChannel) -> None:
        if channel.id in self._delete_tasks:
            return

        async def runner() -> None:
            try:
                await asyncio.sleep(DELETE_DELAY_SECONDS)
                fresh = channel.guild.get_channel(channel.id)
                if not isinstance(fresh, discord.VoiceChannel):
                    self.store.remove_temp(channel.id)
                    return
                if not fresh.members:
                    await self.delete_channel(fresh, "Canal temporal vacío")
            finally:
                self._delete_tasks.pop(channel.id, None)

        self._delete_tasks[channel.id] = asyncio.create_task(runner())

    def _cancel_delete(self, channel_id: int) -> None:
        task = self._delete_tasks.get(channel_id)
        if task is not None and task is not asyncio.current_task():
            task.cancel()
        self._delete_tasks.pop(channel_id, None)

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

    def _find_owned_channel(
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
            self.store.remove_temp(channel_id)
        return found

    async def _create_temp_channel(
        self, member: discord.Member, hub: discord.VoiceChannel
    ) -> None:
        guild = member.guild
        config = self.store.guild_config(guild.id)
        if config is None or guild.me is None:
            return

        async with self._create_lock:
            existing = self._find_owned_channel(guild, member.id)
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
            name = template.replace("{usuario}", member.display_name)[:100].strip()
            if not name:
                name = f"🔊 {member.display_name}"[:100]

            overwrites = {
                guild.default_role: discord.PermissionOverwrite(
                    view_channel=True, connect=True
                ),
                member: discord.PermissionOverwrite(
                    view_channel=True,
                    connect=True,
                    manage_channels=True,
                    move_members=True,
                ),
                guild.me: discord.PermissionOverwrite(
                    view_channel=True,
                    connect=True,
                    manage_channels=True,
                    manage_roles=True,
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

            self.store.add_temp(channel.id, member.id, guild.id)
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
                await channel.send(
                    embed=self.panel_embed(channel), view=TempControlView(self)
                )
            except discord.HTTPException as exc:
                log.warning(
                    "No se pudo enviar el panel en %s: %s", channel.id, exc
                )

    def panel_embed(self, channel: discord.VoiceChannel) -> discord.Embed:
        info = self.store.temp_info(channel.id)
        owner_id = _int_or_none(info.get("owner_id")) if info else None
        overwrite = channel.overwrites_for(channel.guild.default_role)
        locked = overwrite.connect is False
        embed = discord.Embed(
            title="🔊 Canal temporal",
            description=(
                "Administra tu canal con los botones de abajo.\n"
                "Cuando quede vacío, se eliminará automáticamente."
            ),
            color=discord.Color.dark_red() if locked else discord.Color.blurple(),
        )
        embed.add_field(
            name="Dueño",
            value=f"<@{owner_id}>" if owner_id else "Desconocido",
            inline=True,
        )
        embed.add_field(
            name="Estado",
            value="🔒 Bloqueado" if locked else "🔓 Abierto",
            inline=True,
        )
        embed.add_field(
            name="Límite",
            value=str(channel.user_limit) if channel.user_limit else "Sin límite",
            inline=True,
        )
        embed.set_footer(text=f"ID del canal: {channel.id}")
        return embed

    @staticmethod
    def can_manage(interaction: discord.Interaction, info: dict) -> bool:
        if interaction.user.id == _int_or_none(info.get("owner_id")):
            return True
        perms = getattr(interaction.user, "guild_permissions", None)
        return bool(perms and perms.manage_guild)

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

        if after.channel is not None:
            self._cancel_delete(after.channel.id)
            if before.channel != after.channel:
                config = self.store.guild_config(after.channel.guild.id)
                hub_id = (
                    _int_or_none(config.get("hub_channel_id")) if config else None
                )
                if hub_id is not None and after.channel.id == hub_id:
                    resolved = await self._resolve_member(
                        after.channel.guild, member
                    )
                    if resolved is not None:
                        await self._create_temp_channel(resolved, after.channel)

        if before.channel is not None and before.channel != after.channel:
            if self.store.temp_info(before.channel.id) is not None:
                if not before.channel.members:
                    self._schedule_delete(before.channel)

    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        self._cancel_delete(channel.id)
        if self.store.temp_info(channel.id) is not None:
            self.store.remove_temp(channel.id)
        config = self.store.guild_config(channel.guild.id)
        if config is not None and _int_or_none(config.get("hub_channel_id")) == channel.id:
            self.store.clear_guild_config(channel.guild.id)
            log.info("El canal hub fue eliminado; configuración borrada.")

    async def on_guild_remove(self, guild: discord.Guild) -> None:
        self.store.clear_guild(guild.id)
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
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(
                "Necesitas el permiso **Gestionar servidor**.", ephemeral=True
            )
            return

        guild = interaction.guild
        me = guild.me
        if me is None:
            await interaction.response.send_message(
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
            await interaction.response.send_message(
                "Me faltan estos permisos:\n- " + "\n- ".join(missing),
                ephemeral=True,
            )
            return

        # Crear canales puede tardar; diferimos para no superar los 3 segundos.
        await interaction.response.defer(ephemeral=True, thinking=True)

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
        self.store.set_guild_config(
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


def main() -> None:
    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token:
        raise SystemExit(
            "Falta DISCORD_TOKEN. Créalo en el archivo .env o en las variables "
            "de entorno del hosting."
        )
    bot = TemporalVoiceBot()
    bot.run(token, log_handler=None)


if __name__ == "__main__":
    main()
