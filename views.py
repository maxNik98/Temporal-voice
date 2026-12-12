from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Optional

import discord

if TYPE_CHECKING:
    from bot import TemporalVoiceBot

log = logging.getLogger("temporal_voice.views")


OWNER_PERMISSIONS = discord.PermissionOverwrite(
    view_channel=True,
    connect=True,
    manage_channels=True,
    move_members=True,
)


class RenameModal(discord.ui.Modal, title="Renombrar canal"):
    name = discord.ui.TextInput(
        label="Nuevo nombre",
        min_length=2,
        max_length=100,
        placeholder="Ej: Sala de Max",
    )

    def __init__(self, channel: discord.VoiceChannel) -> None:
        super().__init__()
        self.channel = channel
        self.name.default = channel.name

    async def on_submit(self, interaction: discord.Interaction) -> None:
        name = str(self.name.value).strip()
        if len(name) < 2:
            await interaction.response.send_message(
                "El nombre debe tener al menos 2 caracteres.", ephemeral=True
            )
            return
        try:
            await self.channel.edit(
                name=name, reason=f"Renombrado por {interaction.user}"
            )
        except discord.HTTPException as exc:
            log.warning("No se pudo renombrar %s: %s", self.channel.id, exc)
            await interaction.response.send_message(
                "No pude renombrar el canal. Revisa mis permisos.", ephemeral=True
            )
            return
        await interaction.response.send_message(
            "✏️ Nombre actualizado.", ephemeral=True
        )


class LimitModal(discord.ui.Modal, title="Límite de usuarios"):
    value = discord.ui.TextInput(
        label="Número de usuarios (0 = sin límite)",
        min_length=1,
        max_length=2,
        placeholder="0",
    )

    def __init__(
        self,
        bot: "TemporalVoiceBot",
        channel: discord.VoiceChannel,
        panel_message: Optional[discord.Message] = None,
    ) -> None:
        super().__init__()
        self.bot = bot
        self.channel = channel
        self.panel_message = panel_message
        self.value.default = str(channel.user_limit or 0)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        raw = str(self.value.value).strip()
        if not raw.isdigit():
            await interaction.response.send_message(
                "Escribe un número entre 0 y 99.", ephemeral=True
            )
            return
        limit = int(raw)
        if not 0 <= limit <= 99:
            await interaction.response.send_message(
                "El límite debe estar entre 0 y 99.", ephemeral=True
            )
            return
        try:
            await self.channel.edit(
                user_limit=limit, reason=f"Límite cambiado por {interaction.user}"
            )
        except discord.HTTPException as exc:
            log.warning("No se pudo cambiar el límite de %s: %s", self.channel.id, exc)
            await interaction.response.send_message(
                "No pude cambiar el límite del canal.", ephemeral=True
            )
            return
        if self.panel_message is not None:
            try:
                await self.panel_message.edit(embed=self.bot.panel_embed(self.channel))
            except discord.HTTPException:
                pass
        await interaction.response.send_message(
            f"👥 Límite actualizado a {limit if limit else 'sin límite'}.",
            ephemeral=True,
        )


class ConfirmDeleteView(discord.ui.View):
    def __init__(self, bot: "TemporalVoiceBot", channel: discord.VoiceChannel) -> None:
        super().__init__(timeout=60)
        self.bot = bot
        self.channel = channel

    @discord.ui.button(label="Sí, eliminar", style=discord.ButtonStyle.danger)
    async def confirm(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        await self.bot.delete_channel(
            self.channel, f"Eliminado por {interaction.user}"
        )
        try:
            await interaction.edit_original_response(
                content="🗑️ Canal eliminado.", view=None
            )
        except discord.HTTPException:
            pass
        self.stop()

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary)
    async def cancel(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.edit_message(content="Cancelado.", view=None)
        self.stop()


class TempControlView(discord.ui.View):
    """Vista persistente con los controles del canal temporal."""

    def __init__(self, bot: "TemporalVoiceBot") -> None:
        super().__init__(timeout=None)
        self.bot = bot

    async def _resolve(
        self, interaction: discord.Interaction
    ) -> Optional[tuple[discord.VoiceChannel, dict]]:
        channel = interaction.channel
        if not isinstance(channel, discord.VoiceChannel):
            await interaction.response.send_message(
                "Este panel solo funciona en un canal de voz temporal.", ephemeral=True
            )
            return None
        info = self.bot.store.temp_info(channel.id)
        if info is None:
            await interaction.response.send_message(
                "Este canal ya no está registrado como temporal.", ephemeral=True
            )
            return None
        if not self.bot.can_manage(interaction, info):
            await interaction.response.send_message(
                "Solo el dueño del canal (o un administrador) puede usar este botón.",
                ephemeral=True,
            )
            return None
        return channel, info

    @discord.ui.button(
        label="Renombrar",
        emoji="✏️",
        style=discord.ButtonStyle.primary,
        custom_id="tv:rename",
    )
    async def rename(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, _ = resolved
        await interaction.response.send_modal(RenameModal(channel))

    @discord.ui.button(
        label="Límite",
        emoji="👥",
        style=discord.ButtonStyle.primary,
        custom_id="tv:limit",
    )
    async def limit(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, _ = resolved
        await interaction.response.send_modal(
            LimitModal(self.bot, channel, interaction.message)
        )

    @discord.ui.button(
        label="Privacidad",
        emoji="🔒",
        style=discord.ButtonStyle.secondary,
        custom_id="tv:lock",
    )
    async def lock(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, _ = resolved
        await interaction.response.defer(ephemeral=True)

        overwrite = channel.overwrites_for(channel.guild.default_role)
        was_locked = overwrite.connect is False
        overwrite.connect = True if was_locked else False
        try:
            await channel.set_permissions(
                channel.guild.default_role,
                overwrite=overwrite,
                reason="Privacidad del canal temporal",
            )
        except discord.HTTPException as exc:
            log.warning("No se pudo cambiar la privacidad de %s: %s", channel.id, exc)
            await interaction.followup.send(
                "No pude cambiar la privacidad. Revisa mis permisos.", ephemeral=True
            )
            return

        if interaction.message is not None:
            try:
                await interaction.message.edit(embed=self.bot.panel_embed(channel))
            except discord.HTTPException:
                pass
        message = "🔓 Canal abierto de nuevo." if was_locked else "🔒 Canal bloqueado."
        await interaction.followup.send(message, ephemeral=True)

    @discord.ui.button(
        label="Reclamar",
        emoji="🙋",
        style=discord.ButtonStyle.secondary,
        custom_id="tv:claim",
    )
    async def claim(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        channel = interaction.channel
        if not isinstance(channel, discord.VoiceChannel):
            await interaction.response.send_message(
                "Este panel solo funciona en un canal de voz temporal.", ephemeral=True
            )
            return
        info = self.bot.store.temp_info(channel.id)
        if info is None:
            await interaction.response.send_message(
                "Este canal ya no está registrado como temporal.", ephemeral=True
            )
            return
        try:
            owner_id = int(info.get("owner_id", 0))
        except (TypeError, ValueError):
            owner_id = 0

        if interaction.user.id == owner_id:
            await interaction.response.send_message(
                "Ya eres el dueño de este canal.", ephemeral=True
            )
            return
        member_ids = {member.id for member in channel.members}
        if owner_id in member_ids:
            await interaction.response.send_message(
                "El dueño sigue en el canal, no puedes reclamarlo.", ephemeral=True
            )
            return
        if interaction.user.id not in member_ids:
            await interaction.response.send_message(
                "Debes estar conectado al canal para reclamarlo.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        old_owner = channel.guild.get_member(owner_id)
        if old_owner is not None:
            try:
                await channel.set_permissions(
                    old_owner,
                    overwrite=None,
                    reason="Cambio de dueño del canal temporal",
                )
            except (discord.HTTPException, TypeError):
                pass
        try:
            await channel.set_permissions(
                interaction.user,
                overwrite=OWNER_PERMISSIONS,
                reason="Nuevo dueño del canal temporal",
            )
        except discord.HTTPException as exc:
            log.warning("No se pudo asignar dueño en %s: %s", channel.id, exc)
            await interaction.followup.send(
                "No pude asignarte como dueño. Revisa mis permisos.", ephemeral=True
            )
            return

        self.bot.store.update_owner(channel.id, interaction.user.id)
        if interaction.message is not None:
            try:
                await interaction.message.edit(embed=self.bot.panel_embed(channel))
            except discord.HTTPException:
                pass
        await interaction.followup.send(
            "🙋 Ahora eres el dueño del canal.", ephemeral=True
        )

    @discord.ui.button(
        label="Eliminar",
        emoji="🗑️",
        style=discord.ButtonStyle.danger,
        custom_id="tv:delete",
    )
    async def delete(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, _ = resolved
        await interaction.response.send_message(
            "¿Seguro que quieres eliminar este canal?",
            view=ConfirmDeleteView(self.bot, channel),
            ephemeral=True,
        )
