from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Optional, Protocol

import discord

from constants import CHAT_LABELS, REGION_LABELS
from interfaces import ChannelManager, PermissionEngine, StateRepository
from utils import _int_or_none, _member_target

if TYPE_CHECKING:
    from interfaces import (
        ChannelManager,
        PermissionEngine,
        StateRepository,
    )

# Protocol union for views to depend on abstractions instead of concrete bot
class BotProtocol(StateRepository, PermissionEngine, ChannelManager, Protocol):
    """Composite protocol combining all bot interfaces needed by views."""

log = logging.getLogger("temporal_voice.views")


WHITELIST_OVERWRITE = discord.PermissionOverwrite(
    view_channel=True,
    connect=True,
    send_messages=True,
    read_message_history=True,
)

BLACKLIST_OVERWRITE = discord.PermissionOverwrite(
    view_channel=True,
    connect=False,
    send_messages=False,
)


def _ids(info: Optional[dict], key: str) -> list[int]:
    raw = info.get(key) if info else None
    if not isinstance(raw, list):
        return []
    result: list[int] = []
    for value in raw:
        parsed = _int_or_none(value)
        if parsed is not None:
            result.append(parsed)
    return result


async def _member_from_user(
    interaction: discord.Interaction, user: discord.User
) -> Optional[discord.Member]:
    return await _member_from_id(interaction, user.id)


async def _member_from_id(
    interaction: discord.Interaction, member_id: int
) -> Optional[discord.Member]:
    guild = interaction.guild
    if guild is None:
        return None
    member = guild.get_member(member_id)
    if member is not None:
        return member
    try:
        return await guild.fetch_member(member_id)
    except discord.HTTPException:
        return None


async def _admit_members(
    bot: BotProtocol,
    channel: discord.VoiceChannel,
    member_ids: list[int],
    interaction: discord.Interaction,
) -> list[discord.Member]:
    info = bot.store.temp_info(channel.id) or {}
    whitelist = set(_ids(info, "whitelist"))
    blacklist = set(_ids(info, "blacklist"))
    waiting = bot.waiting_room(channel, info)
    if waiting is None or interaction.guild is None:
        return []

    candidates: list[discord.Member] = []
    for member_id in member_ids:
        if not any(member.id == member_id for member in waiting.members):
            continue
        member = await _member_from_id(interaction, member_id)
        if member is None:
            continue
        candidates.append((member_id, member))

    admitted: list[discord.Member] = []
    admitted_ids: list[int] = []
    for member_id, member in candidates:
        try:
            await member.move_to(channel, reason="Admitido desde la sala de espera")
            admitted.append(member)
            admitted_ids.append(member_id)
        except discord.HTTPException:
            pass

    if admitted_ids:
        for member_id in admitted_ids:
            whitelist.add(member_id)
            blacklist.discard(member_id)
        await bot.store.update_temp(
            channel.id,
            whitelist=sorted(whitelist),
            blacklist=sorted(blacklist),
        )
        await bot.apply_overwrites(channel)
        await bot.refresh_panel(channel)

    return admitted


class RenameModal(discord.ui.Modal, title="Renombrar canal"):
    name = discord.ui.TextInput(
        label="Nuevo nombre",
        min_length=2,
        max_length=100,
        placeholder="Ej: Sala de Max",
    )

    def __init__(self, bot: BotProtocol, channel: discord.VoiceChannel) -> None:
        super().__init__()
        self.bot = bot
        self.channel = channel
        self.name.default = channel.name[:100]

    async def on_submit(self, interaction: discord.Interaction) -> None:
        info = self.bot.store.temp_info(self.channel.id) or {}
        if not self.bot.can_manage(interaction, info):
            await interaction.response.send_message(
                "Solo el dueño del canal (o un administrador) puede renombrarlo.",
                ephemeral=True,
            )
            return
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
        await self.bot.rename_waiting_room(self.channel, name)
        await self.bot.refresh_panel(self.channel)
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
        bot: BotProtocol,
        channel: discord.VoiceChannel,
    ) -> None:
        super().__init__()
        self.bot = bot
        self.channel = channel
        self.value.default = str(channel.user_limit or 0)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        info = self.bot.store.temp_info(self.channel.id) or {}
        if not self.bot.can_manage(interaction, info):
            await interaction.response.send_message(
                "Solo el dueño del canal (o un administrador) puede cambiar el límite.",
                ephemeral=True,
            )
            return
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
        await self.bot.refresh_panel(self.channel)
        await interaction.response.send_message(
            f"👥 Límite actualizado a {limit if limit else 'sin límite'}.",
            ephemeral=True,
        )


class ConfirmDeleteView(discord.ui.View):
    def __init__(self, bot: BotProtocol, channel: discord.VoiceChannel) -> None:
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
            if interaction.message:
                await interaction.message.edit(view=None)
        except discord.HTTPException:
            pass
        self.stop()

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary)
    async def cancel(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.edit_message(content="Cancelado.", view=None)
        if interaction.message:
            await interaction.message.edit(view=None)
        self.stop()


class TempControlView(discord.ui.View):
    """Vista persistente con los controles del canal temporal."""

    def __init__(self, bot: BotProtocol) -> None:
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
        if interaction.guild is None or channel.guild.id != interaction.guild.id:
            await interaction.response.send_message(
                "Canal de otro servidor.", ephemeral=True
            )
            return None
        info = self.bot.store.temp_info(channel.id)
        if info is None:
            await interaction.response.send_message(
                "Este canal ya no está registrado como temporal.", ephemeral=True
            )
            return None
        # Permitir al owner usar el panel aunque no esté en el canal/whitelist
        owner_id = _int_or_none(info.get("owner_id"))
        is_owner = interaction.user.id == owner_id
        if not is_owner:
            # Validar que el usuario está en el canal o en whitelist
            if interaction.user not in channel.members:
                whitelist = set(_id_list(info, "whitelist"))
                if interaction.user.id not in whitelist:
                    await interaction.response.send_message(
                        "No tienes acceso a este canal.", ephemeral=True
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
        row=0,
    )
    async def rename(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, _ = resolved
        await interaction.response.send_modal(RenameModal(self.bot, channel))

    @discord.ui.button(
        label="Límite",
        emoji="👥",
        style=discord.ButtonStyle.primary,
        custom_id="tv:limit",
        row=0,
    )
    async def limit(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, _ = resolved
        await interaction.response.send_modal(LimitModal(self.bot, channel))

    @discord.ui.button(
        label="Región",
        emoji="🌍",
        style=discord.ButtonStyle.secondary,
        custom_id="tv:region",
        row=0,
    )
    async def region(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, _ = resolved
        await interaction.response.send_message(
            "Elige la región de voz del canal. **Automática** deja que Discord "
            "elija la mejor.",
            view=RegionView(self.bot, channel),
            ephemeral=True,
        )

    @discord.ui.button(
        label="Chat",
        emoji="💬",
        style=discord.ButtonStyle.secondary,
        custom_id="tv:chat",
        row=0,
    )
    async def chat(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, _ = resolved
        info = self.bot.store.temp_info(channel.id) or {}
        current = str(info.get("chat_mode") or "open")
        order = ["open", "whitelist", "closed"]
        try:
            index = order.index(current)
        except ValueError:
            index = 0
        new_mode = order[(index + 1) % len(order)]

        await interaction.response.defer(ephemeral=True)
        self.bot.store.update_temp(channel.id, chat_mode=new_mode)
        await self.bot.apply_overwrites(channel)
        await self.bot.refresh_panel(channel)
        await interaction.followup.send(
            f"💬 Chat: **{CHAT_LABELS[new_mode]}**.",
            ephemeral=True,
        )

    @discord.ui.button(
        label="Sala de espera",
        emoji="⏳",
        style=discord.ButtonStyle.secondary,
        custom_id="tv:waiting",
        row=0,
    )
    async def waiting(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, _ = resolved
        await interaction.response.defer(ephemeral=True)
        info = self.bot.store.temp_info(channel.id) or {}
        waiting = self.bot.waiting_room(channel, info)
        if waiting is None:
            waiting = await self.bot.enable_waiting_room(channel, info)
            if waiting is None:
                await interaction.followup.send(
                    "No pude crear la sala de espera. Revisa mis permisos.",
                    ephemeral=True,
                )
                return
            await interaction.followup.send(
                f"⏳ Sala de espera activada en {waiting.mention}. El canal "
                "principal quedó cerrado para quien no esté en la whitelist. "
                "Vuelve a pulsar **Sala de espera** para admitir gente.",
                ephemeral=True,
            )
            return
        await interaction.followup.send(
            f"⏳ Sala de espera activa con **{len(waiting.members)}** persona(s).",
            view=WaitingRoomView(self.bot, channel),
            ephemeral=True,
        )

    @discord.ui.button(
        label="Privacidad",
        emoji="🔒",
        style=discord.ButtonStyle.secondary,
        custom_id="tv:lock",
        row=1,
    )
    async def lock(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, _ = resolved
        await interaction.response.defer(ephemeral=True)
        info = self.bot.store.temp_info(channel.id) or {}
        new_locked = not self.bot.is_locked(channel, info)
        self.bot.store.update_temp(channel.id, locked=new_locked)
        await self.bot.apply_overwrites(channel)
        await self.bot.refresh_panel(channel)
        await interaction.followup.send(
            "🔒 Canal bloqueado." if new_locked else "🔓 Canal abierto.",
            ephemeral=True,
        )

    @discord.ui.button(
        label="Whitelist",
        emoji="✅",
        style=discord.ButtonStyle.success,
        custom_id="tv:whitelist",
        row=1,
    )
    async def whitelist(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, _ = resolved
        await interaction.response.send_message(
            "Gestiona quién puede entrar aunque el canal esté bloqueado.",
            view=WhitelistView(self.bot, channel),
            ephemeral=True,
        )

    @discord.ui.button(
        label="Blacklist",
        emoji="⛔",
        style=discord.ButtonStyle.danger,
        custom_id="tv:blacklist",
        row=1,
    )
    async def blacklist(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, _ = resolved
        await interaction.response.send_message(
            "Bloquea o desbloquea personas de este canal temporal.",
            view=BlacklistView(self.bot, channel),
            ephemeral=True,
        )

    @discord.ui.button(
        label="Invitar",
        emoji="📨",
        style=discord.ButtonStyle.primary,
        custom_id="tv:invite",
        row=1,
    )
    async def invite(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, _ = resolved
        await interaction.response.send_message(
            "Invita a alguien aunque el canal esté privado. Se le enviará un DM "
            "con el enlace y podrá entrar.",
            view=InviteView(self.bot, channel),
            ephemeral=True,
        )

    @discord.ui.button(
        label="Expulsar",
        emoji="👢",
        style=discord.ButtonStyle.danger,
        custom_id="tv:kick",
        row=1,
    )
    async def kick(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, info = resolved
        owner_id = _int_or_none(info.get("owner_id"))
        candidates = [
            member
            for member in channel.members
            if not member.bot and member.id != owner_id
        ]
        if not candidates:
            await interaction.response.send_message(
                "No hay nadie más conectado al canal.", ephemeral=True
            )
            return
        await interaction.response.send_message(
            "Elige a quién quieres expulsar del canal.",
            view=KickView(self.bot, channel),
            ephemeral=True,
        )

    @discord.ui.button(
        label="Desbloquear",
        emoji="🧹",
        style=discord.ButtonStyle.secondary,
        custom_id="tv:unblock",
        row=2,
    )
    async def unblock(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, info = resolved
        if not _ids(info, "blacklist"):
            await interaction.response.send_message(
                "No hay nadie bloqueado en este canal.", ephemeral=True
            )
            return
        await interaction.response.send_message(
            "Elige a quién quieres desbloquear.",
            view=UnblockView(self.bot, channel),
            ephemeral=True,
        )

    @discord.ui.button(
        label="Reclamar",
        emoji="🙋",
        style=discord.ButtonStyle.secondary,
        custom_id="tv:claim",
        row=2,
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

        owner_id = _int_or_none(info.get("owner_id"))
        if interaction.user.id == owner_id:
            await interaction.response.send_message(
                "Ya eres el dueño de este canal.", ephemeral=True
            )
            return
        if not bool(info.get("claim_allowed")):
            await interaction.response.send_message(
                "El dueño original no ha permitido reclamar este canal.",
                ephemeral=True,
            )
            return

        waiting = self.bot.waiting_room(channel, info)
        members = {member.id for member in channel.members}
        waiting_members = (
            {member.id for member in waiting.members} if waiting is not None else set()
        )
        if owner_id in members or owner_id in waiting_members:
            await interaction.response.send_message(
                "El dueño sigue en el canal o en la sala de espera.",
                ephemeral=True,
            )
            return
        if interaction.user.id not in members | waiting_members:
            await interaction.response.send_message(
                "Debes estar en el canal o en su sala de espera para reclamarlo.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        await self.bot.change_owner(
            channel,
            info,
            interaction.user.id,
            reason=f"Reclamado por {interaction.user}",
        )
        if interaction.user.id in waiting_members:
            try:
                await interaction.user.move_to(
                    channel, reason="Reclamar el canal temporal"
                )
            except discord.HTTPException:
                pass
        await interaction.followup.send(
            "🙋 Ahora eres el dueño del canal.", ephemeral=True
        )

    @discord.ui.button(
        label="Permitir reclamo",
        emoji="🔑",
        style=discord.ButtonStyle.secondary,
        custom_id="tv:claimtoggle",
        row=2,
    )
    async def claim_toggle(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, _ = resolved
        await interaction.response.defer(ephemeral=True)
        info = self.bot.store.temp_info(channel.id) or {}
        new_value = not bool(info.get("claim_allowed"))
        self.bot.store.update_temp(channel.id, claim_allowed=new_value)
        await self.bot.refresh_panel(channel)
        await interaction.followup.send(
            "🔑 Reclamo permitido: si te vas, alguien del canal puede reclamarlo."
            if new_value
            else "🔒 Reclamo desactivado: nadie podrá quitarte el canal.",
            ephemeral=True,
        )

    @discord.ui.button(
        label="Transferir",
        emoji="👑",
        style=discord.ButtonStyle.primary,
        custom_id="tv:transfer",
        row=2,
    )
    async def transfer(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        resolved = await self._resolve(interaction)
        if resolved is None:
            return
        channel, info = resolved
        owner_id = _int_or_none(info.get("owner_id"))
        candidates = [
            member
            for member in channel.members
            if not member.bot and member.id != owner_id
        ]
        if not candidates:
            await interaction.response.send_message(
                "No hay otros miembros conectados a los que transferir.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            "Elige al nuevo dueño del canal.",
            view=TransferView(self.bot, channel),
            ephemeral=True,
        )

    @discord.ui.button(
        label="Eliminar",
        emoji="🗑️",
        style=discord.ButtonStyle.danger,
        custom_id="tv:delete",
        row=2,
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


class RegionView(discord.ui.View):
    def __init__(self, bot: BotProtocol, channel: discord.VoiceChannel) -> None:
        super().__init__(timeout=120)
        self.bot = bot
        self.channel = channel
        info = bot.store.temp_info(channel.id) or {}
        current = str(info.get("region") or "automatic")
        
        # Discord eliminó la selección manual de región; solo "Automática" funciona
        self.add_item(discord.ui.Button(
            label=f"Región: {REGION_LABELS.get(current, current)} (fija por Discord)",
            style=discord.ButtonStyle.secondary,
            disabled=True,
            row=0,
        ))

    @discord.ui.button(
        label="OK",
        style=discord.ButtonStyle.primary,
        row=1,
    )
    async def ok(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            "ℹ️ **Discord eliminó la selección manual de región de voz.**\n"
            "Ahora Discord elige automáticamente la mejor región según la ubicación de los usuarios.",
            ephemeral=True,
        )
        self.stop()


class WhitelistView(discord.ui.View):
    def __init__(self, bot: BotProtocol, channel: discord.VoiceChannel) -> None:
        super().__init__(timeout=180)
        self.bot = bot
        self.channel = channel

    @discord.ui.select(
        cls=discord.ui.UserSelect,
        placeholder="➕ Agregar a la whitelist",
        min_values=1,
        max_values=10,
    )
    async def add(
        self, interaction: discord.Interaction, select: discord.ui.UserSelect
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        info = self.bot.store.temp_info(self.channel.id) or {}
        owner_id = _int_or_none(info.get("owner_id"))
        whitelist = set(_ids(info, "whitelist"))
        blacklist = set(_ids(info, "blacklist"))
        waiting = self.bot.waiting_room(self.channel, info)
        added: list[str] = []
        to_move: list[discord.Member] = []
        for user in select.values:
            member = await _member_from_user(interaction, user)
            if member is None or member.id == owner_id:
                continue
            blacklist.discard(member.id)
            whitelist.add(member.id)
            added.append(member.mention)
            if waiting is not None and any(
                current.id == member.id for current in waiting.members
            ):
                to_move.append(member)
        if not added:
            await interaction.followup.send(
                "No se agregó a nadie.", ephemeral=True
            )
            return
        self.bot.store.update_temp(
            self.channel.id,
            whitelist=sorted(whitelist),
            blacklist=sorted(blacklist),
        )
        await self.bot.apply_overwrites(self.channel)
        await self.bot.refresh_panel(self.channel)
        moved: list[str] = []
        for member in to_move:
            try:
                await member.move_to(
                    self.channel, reason="Admitido desde la sala de espera"
                )
                moved.append(member.mention)
            except discord.HTTPException:
                pass
        message = "✅ Whitelist: " + ", ".join(added)
        if moved:
            message += "\n⏳ Admitidos: " + ", ".join(moved)
        await interaction.followup.send(message, ephemeral=True)

    @discord.ui.select(
        cls=discord.ui.UserSelect,
        placeholder="➖ Quitar de la whitelist",
        min_values=1,
        max_values=10,
    )
    async def remove(
        self, interaction: discord.Interaction, select: discord.ui.UserSelect
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        info = self.bot.store.temp_info(self.channel.id) or {}
        whitelist = set(_ids(info, "whitelist"))
        blacklist = set(_ids(info, "blacklist"))
        removed: list[str] = []
        for user in select.values:
            if user.id not in whitelist:
                continue
            whitelist.discard(user.id)
            removed.append(f"<@{user.id}>")
            target = await _member_from_id(interaction, user.id) or _member_target(
                user.id
            )
            overwrite = BLACKLIST_OVERWRITE if user.id in blacklist else None
            try:
                await self.channel.set_permissions(
                    target, overwrite=overwrite, reason="Quitado de la whitelist"
                )
            except discord.HTTPException:
                pass
        if not removed:
            await interaction.followup.send(
                "Ninguno de los seleccionados estaba en la whitelist.",
                ephemeral=True,
            )
            return
        self.bot.store.update_temp(
            self.channel.id,
            whitelist=sorted(whitelist),
            blacklist=sorted(blacklist),
        )
        await self.bot.apply_overwrites(self.channel)
        await self.bot.refresh_panel(self.channel)
        await interaction.followup.send(
            "➖ Quitados de la whitelist: " + ", ".join(removed),
            ephemeral=True,
        )


class BlacklistView(discord.ui.View):
    def __init__(self, bot: BotProtocol, channel: discord.VoiceChannel) -> None:
        super().__init__(timeout=180)
        self.bot = bot
        self.channel = channel

    @discord.ui.select(
        cls=discord.ui.UserSelect,
        placeholder="⛔ Bloquear a alguien",
        min_values=1,
        max_values=10,
    )
    async def add(
        self, interaction: discord.Interaction, select: discord.ui.UserSelect
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        info = self.bot.store.temp_info(self.channel.id) or {}
        owner_id = _int_or_none(info.get("owner_id"))
        whitelist = set(_ids(info, "whitelist"))
        blacklist = set(_ids(info, "blacklist"))
        waiting = self.bot.waiting_room(self.channel, info)
        blocked: list[str] = []
        for user in select.values:
            member = await _member_from_user(interaction, user)
            if member is None or member.id == owner_id:
                continue
            whitelist.discard(member.id)
            blacklist.add(member.id)
            blocked.append(member.mention)
            if any(current.id == member.id for current in self.channel.members):
                try:
                    await member.move_to(None, reason="Bloqueado del canal temporal")
                except discord.HTTPException:
                    pass
            if waiting is not None and any(
                current.id == member.id for current in waiting.members
            ):
                try:
                    await member.move_to(None, reason="Bloqueado del canal temporal")
                except discord.HTTPException:
                    pass
        if not blocked:
            await interaction.followup.send(
                "No se bloqueó a nadie.", ephemeral=True
            )
            return
        self.bot.store.update_temp(
            self.channel.id,
            whitelist=sorted(whitelist),
            blacklist=sorted(blacklist),
        )
        await self.bot.apply_overwrites(self.channel)
        await self.bot.refresh_panel(self.channel)
        await interaction.followup.send(
            "⛔ Bloqueados: " + ", ".join(blocked), ephemeral=True
        )

    @discord.ui.select(
        cls=discord.ui.UserSelect,
        placeholder="➖ Quitar de la blacklist",
        min_values=1,
        max_values=10,
    )
    async def remove(
        self, interaction: discord.Interaction, select: discord.ui.UserSelect
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        info = self.bot.store.temp_info(self.channel.id) or {}
        whitelist = set(_ids(info, "whitelist"))
        blacklist = set(_ids(info, "blacklist"))
        removed: list[str] = []
        for user in select.values:
            if user.id not in blacklist:
                continue
            blacklist.discard(user.id)
            removed.append(f"<@{user.id}>")
            target = await _member_from_id(interaction, user.id) or _member_target(
                user.id
            )
            overwrite = WHITELIST_OVERWRITE if user.id in whitelist else None
            try:
                await self.channel.set_permissions(
                    target, overwrite=overwrite, reason="Quitado de la blacklist"
                )
            except discord.HTTPException:
                pass
        if not removed:
            await interaction.followup.send(
                "Ninguno de los seleccionados estaba bloqueado.", ephemeral=True
            )
            return
        self.bot.store.update_temp(
            self.channel.id,
            whitelist=sorted(whitelist),
            blacklist=sorted(blacklist),
        )
        await self.bot.apply_overwrites(self.channel)
        await self.bot.refresh_panel(self.channel)
        await interaction.followup.send(
            "✅ Desbloqueados: " + ", ".join(removed), ephemeral=True
        )


class InviteView(discord.ui.View):
    def __init__(self, bot: BotProtocol, channel: discord.VoiceChannel) -> None:
        super().__init__(timeout=180)
        self.bot = bot
        self.channel = channel

    @discord.ui.select(
        cls=discord.ui.UserSelect,
        placeholder="📨 Elegir a quién invitar",
        min_values=1,
        max_values=5,
    )
    async def invite(
        self, interaction: discord.Interaction, select: discord.ui.UserSelect
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        info = self.bot.store.temp_info(self.channel.id) or {}
        owner_id = _int_or_none(info.get("owner_id"))
        whitelist = set(_ids(info, "whitelist"))
        blacklist = set(_ids(info, "blacklist"))
        waiting = self.bot.waiting_room(self.channel, info)
        invited: list[discord.Member] = []
        skipped: list[str] = []
        dm_failed: list[str] = []
        for user in select.values:
            member = await _member_from_user(interaction, user)
            if member is None or member.id == owner_id:
                continue
            if any(current.id == member.id for current in self.channel.members):
                skipped.append(f"{member.mention} ya está dentro")
                continue
            # Intentar DM PRIMERO
            try:
                await member.send(
                    f"📨 Te invitaron al canal de voz **{self.channel.name}** "
                    f"en **{self.channel.guild.name}**.\n{self.channel.jump_url}"
                )
                dm_sent = True
            except discord.HTTPException:
                dm_sent = False
                dm_failed.append(member.mention)
            
            # Solo dar acceso si DM enviado
            if dm_sent:
                invited.append(member)

        if not invited:
            message = "No se invitó a nadie."
            if dm_failed:
                message += "\nDM falló para: " + ", ".join(dm_failed) + " (no se les dio acceso)."
            if skipped:
                message += "\n" + "\n".join(skipped)
            await interaction.followup.send(message, ephemeral=True)
            return

        self.bot.store.update_temp(
            self.channel.id,
            whitelist=sorted(whitelist),
            blacklist=sorted(blacklist),
        )
        await self.bot.apply_overwrites(self.channel)
        await self.bot.refresh_panel(self.channel)

        for member in invited:
            if member.mention in dm_failed:
                continue
            if waiting is not None and any(
                current.id == member.id for current in waiting.members
            ):
                try:
                    await member.move_to(
                        self.channel, reason="Invitado al canal temporal"
                    )
                except discord.HTTPException:
                    pass

        message = "📨 Invitados: " + ", ".join(
            member.mention for member in invited if member.mention not in dm_failed
        )
        if skipped:
            message += "\n" + "\n".join(skipped)
        if dm_failed:
            message += "\nNo pude enviar DM a " + ", ".join(dm_failed) + " (no se les dio acceso)."
        await interaction.followup.send(message, ephemeral=True)


class KickView(discord.ui.View):
    def __init__(self, bot: BotProtocol, channel: discord.VoiceChannel) -> None:
        super().__init__(timeout=120)
        self.bot = bot
        self.channel = channel

    @discord.ui.select(
        cls=discord.ui.UserSelect,
        placeholder="👢 Elegir a quién expulsar",
        min_values=1,
        max_values=10,
    )
    async def kick(
        self, interaction: discord.Interaction, select: discord.ui.UserSelect
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        info = self.bot.store.temp_info(self.channel.id) or {}
        owner_id = _int_or_none(info.get("owner_id"))
        kicked: list[str] = []
        skipped: list[str] = []
        for user in select.values:
            member = await _member_from_user(interaction, user)
            if member is None:
                continue
            if member.id == owner_id:
                skipped.append("No puedes expulsar al dueño.")
                continue
            if not any(current.id == member.id for current in self.channel.members):
                skipped.append(f"{member.mention} no está en el canal.")
                continue
            try:
                await member.move_to(None, reason=f"Expulsado por {interaction.user}")
                kicked.append(member.mention)
            except discord.HTTPException:
                skipped.append(f"No pude expulsar a {member.mention}.")
        message = (
            "👢 Expulsados: " + ", ".join(kicked)
            if kicked
            else "No se expulsó a nadie."
        )
        if skipped:
            message += "\n" + "\n".join(skipped)
        await interaction.followup.send(message, ephemeral=True)


class TransferView(discord.ui.View):
    def __init__(self, bot: BotProtocol, channel: discord.VoiceChannel) -> None:
        super().__init__(timeout=120)
        self.bot = bot
        self.channel = channel

    @discord.ui.select(
        cls=discord.ui.UserSelect,
        placeholder="👑 Elegir nuevo dueño",
        min_values=1,
        max_values=1,
    )
    async def transfer(
        self, interaction: discord.Interaction, select: discord.ui.UserSelect
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        info = self.bot.store.temp_info(self.channel.id) or {}
        owner_id = _int_or_none(info.get("owner_id"))
        member = await _member_from_user(interaction, select.values[0])
        if member is None:
            await interaction.followup.send(
                "No encontré a ese miembro en el servidor.", ephemeral=True
            )
            return
        if member.id == owner_id:
            await interaction.followup.send(
                "Esa persona ya es la dueña del canal.", ephemeral=True
            )
            return
        if not any(current.id == member.id for current in self.channel.members):
            await interaction.followup.send(
                "Esa persona debe estar conectada al canal para ser dueña.",
                ephemeral=True,
            )
            return
        await self.bot.change_owner(
            self.channel,
            info,
            member.id,
            reason=f"Transferido por {interaction.user}",
        )
        await interaction.followup.send(
            f"👑 Ahora {member.mention} es el dueño del canal.", ephemeral=True
        )


class UnblockView(discord.ui.View):
    def __init__(self, bot: BotProtocol, channel: discord.VoiceChannel) -> None:
        super().__init__(timeout=120)
        self.bot = bot
        self.channel = channel

    @discord.ui.select(
        cls=discord.ui.UserSelect,
        placeholder="🧹 Elegir a quién desbloquear",
        min_values=1,
        max_values=10,
    )
    async def unblock(
        self, interaction: discord.Interaction, select: discord.ui.UserSelect
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        info = self.bot.store.temp_info(self.channel.id) or {}
        whitelist = set(_ids(info, "whitelist"))
        blacklist = set(_ids(info, "blacklist"))
        removed: list[str] = []
        for user in select.values:
            if user.id not in blacklist:
                continue
            blacklist.discard(user.id)
            removed.append(f"<@{user.id}>")
            target = await _member_from_id(interaction, user.id) or _member_target(
                user.id
            )
            overwrite = WHITELIST_OVERWRITE if user.id in whitelist else None
            try:
                await self.channel.set_permissions(
                    target, overwrite=overwrite, reason="Desbloqueado del canal"
                )
            except discord.HTTPException:
                pass
        if not removed:
            await interaction.followup.send(
                "Ninguno de los seleccionados estaba bloqueado.", ephemeral=True
            )
            return
        self.bot.store.update_temp(
            self.channel.id,
            whitelist=sorted(whitelist),
            blacklist=sorted(blacklist),
        )
        await self.bot.apply_overwrites(self.channel)
        await self.bot.refresh_panel(self.channel)
        await interaction.followup.send(
            "✅ Desbloqueados: " + ", ".join(removed), ephemeral=True
        )


class WaitingMemberSelect(discord.ui.Select):
    def __init__(
        self,
        bot: BotProtocol,
        channel: discord.VoiceChannel,
        options: list[discord.SelectOption],
    ) -> None:
        super().__init__(
            placeholder="⏳ Admitir desde la sala de espera",
            min_values=1,
            max_values=max(1, min(25, len(options))),
            options=options,
        )
        self.bot = bot
        self.channel = channel

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        # Re-fetch waiting room to get current members (avoid stale options)
        info = self.bot.store.temp_info(self.channel.id) or {}
        waiting = self.bot.waiting_room(self.channel, info)
        if waiting is None:
            await interaction.followup.send(
                "La sala de espera ya no existe.", ephemeral=True
            )
            return
        current_member_ids = {m.id for m in waiting.members if not m.bot}
        requested_ids = [int(value) for value in self.values]
        # Filter to only those still in the waiting room
        valid_ids = [mid for mid in requested_ids if mid in current_member_ids]
        if not valid_ids:
            await interaction.followup.send(
                "Ninguno de los seleccionados sigue en la sala de espera.",
                ephemeral=True,
            )
            return
        admitted = await _admit_members(
            self.bot,
            self.channel,
            valid_ids,
            interaction,
        )
        if not admitted:
            await interaction.followup.send(
                "No se pudo admitir a nadie.", ephemeral=True
            )
            return
        await interaction.followup.send(
            "✅ Admitidos: " + ", ".join(member.mention for member in admitted),
            ephemeral=True,
        )


class WaitingRoomView(discord.ui.View):
    def __init__(self, bot: BotProtocol, channel: discord.VoiceChannel) -> None:
        super().__init__(timeout=180)
        self.bot = bot
        self.channel = channel
        waiting = bot.waiting_room(channel)
        options = [
            discord.SelectOption(
                label=member.display_name[:100],
                value=str(member.id),
                description=f"@{member.name}"[:100],
            )
            for member in (waiting.members if waiting is not None else [])
            if not member.bot
        ][:25]
        if options:
            self.add_item(WaitingMemberSelect(bot, channel, options))

class WaitingRoomView(discord.ui.View):
    def __init__(self, bot: BotProtocol, channel: discord.VoiceChannel) -> None:
        super().__init__(timeout=180)
        self.bot = bot
        self.channel = channel

    def _build_options(self) -> list[discord.SelectOption]:
        """Construye options frescas cada vez que se muestra el view."""
        waiting = self.bot.waiting_room(self.channel)
        if waiting is None:
            return []
        return [
            discord.SelectOption(
                label=member.display_name[:100],
                value=str(member.id),
                description=f"@{member.name}"[:100],
            )
            for member in waiting.members
            if not member.bot
        ][:25]

    def _ensure_select(self) -> None:
        """Asegura que el select existe con options actualizadas."""
        # Remover select anterior si existe
        for item in list(self.children):
            if isinstance(item, WaitingMemberSelect):
                self.remove_item(item)
        # Añadir select nuevo con options frescas
        options = self._build_options()
        if options:
            self.add_item(WaitingMemberSelect(self.bot, self.channel, options))

    async def _refresh_and_respond(
        self, interaction: discord.Interaction, ephemeral: bool = True
    ) -> None:
        """Refresca el view y responde/edita el mensaje."""
        self._ensure_select()
        if not self.children:
            await interaction.response.send_message(
                "No hay nadie esperando en este momento.", ephemeral=True
            )
            return
        if interaction.response.is_done():
            await interaction.edit_original_response(view=self)
        else:
            await interaction.response.send_message(
                "⏳ Sala de espera:", view=self, ephemeral=True
            )

    async def _admit_ids(
        self, interaction: discord.Interaction, member_ids: list[int]
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        if not member_ids:
            await interaction.followup.send(
                "No hay nadie esperando en este momento.", ephemeral=True
            )
            return
        admitted = await _admit_members(
            self.bot, self.channel, member_ids, interaction
        )
        if not admitted:
            await interaction.followup.send(
                "No se pudo admitir a nadie.", ephemeral=True
            )
            return
        # Refrescar view después de admitir
        self._ensure_select()
        if self.children:
            await interaction.followup.send(
                "✅ Admitidos: " + ", ".join(member.mention for member in admitted),
                view=self,
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                "✅ Admitidos: " + ", ".join(member.mention for member in admitted),
                ephemeral=True,
            )

    @discord.ui.button(
        label="Admitir a todos", emoji="✅", style=discord.ButtonStyle.success
    )
    async def admit_all(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        waiting = self.bot.waiting_room(self.channel)
        member_ids = (
            [member.id for member in waiting.members if not member.bot]
            if waiting is not None
            else []
        )
        await self._admit_ids(interaction, member_ids)

    @discord.ui.button(
        label="Desactivar", emoji="🚫", style=discord.ButtonStyle.danger
    )
    async def disable(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        info = self.bot.store.temp_info(self.channel.id) or {}
        await self.bot.disable_waiting_room(self.channel, info)
        try:
            await interaction.edit_original_response(
                content="⏳ Sala de espera desactivada.", view=None
            )
        except discord.HTTPException:
            pass
        self.stop()

    # Sobrescribir on_timeout para limpiar
    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True
        # No hay mensaje para editar, el view expira silenciosamente
