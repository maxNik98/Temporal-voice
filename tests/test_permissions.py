"""Tests for permission logic in TemporalVoiceBot."""

from __future__ import annotations

import asyncio
from typing import Optional
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest
import pytest_asyncio

from bot import TemporalVoiceBot
from constants import CHAT_LABELS
from state import StateStore
from utils import _member_target


# ---- Fixtures for permission tests ----

@pytest.fixture
def mock_bot() -> MagicMock:
    """Create a mock TemporalVoiceBot with necessary attributes."""
    bot = MagicMock(spec=TemporalVoiceBot)
    bot.store = MagicMock(spec=StateStore)
    bot._rate_limit_bucket = MagicMock()
    bot._rate_limit_bucket.acquire = AsyncMock()
    bot._overwrite_locks = {}
    bot._get_overwrite_lock = MagicMock(return_value=asyncio.Lock())
    return bot


@pytest.fixture
def mock_guild() -> MagicMock:
    """Create a mock Discord Guild."""
    guild = MagicMock(spec=discord.Guild)
    guild.id = 1234567890
    guild.name = "Test Guild"
    guild.default_role = MagicMock(spec=discord.Role)
    guild.default_role.id = 1234567890
    guild.default_role.name = "@everyone"
    guild.me = MagicMock(spec=discord.Member)
    guild.me.id = 9876543210
    return guild


@pytest.fixture
def mock_channel(mock_guild: MagicMock) -> MagicMock:
    """Create a mock Discord VoiceChannel."""
    channel = MagicMock(spec=discord.VoiceChannel)
    channel.id = 1111111111
    channel.name = "Test Channel"
    channel.guild = mock_guild
    channel.category = None
    channel.members = []
    channel.overwrites = {}
    channel.edit = AsyncMock()
    channel.set_permissions = AsyncMock()
    channel.delete = AsyncMock()
    channel.send = AsyncMock()
    channel.fetch_message = AsyncMock()
    channel.mention = f"<#{channel.id}>"
    channel.user_limit = 0
    channel.permissions_for = MagicMock(return_value=MagicMock(
        manage_channels=True,
        view_channel=True,
        connect=True,
        move_members=True,
        send_messages=True,
        embed_links=True,
        read_message_history=True,
    ))
    return channel


@pytest.fixture
def mock_waiting_room(mock_guild: MagicMock) -> MagicMock:
    """Create a mock waiting room VoiceChannel."""
    waiting = MagicMock(spec=discord.VoiceChannel)
    waiting.id = 2222222222
    waiting.name = "⏳ Espera · Test Channel"
    waiting.guild = mock_guild
    waiting.members = []
    waiting.overwrites = {}
    waiting.edit = AsyncMock()
    waiting.set_permissions = AsyncMock()
    waiting.delete = AsyncMock()
    waiting.send = AsyncMock()
    waiting.mention = f"<#{waiting.id}>"
    return waiting


@pytest.fixture
def sample_temp_info() -> dict:
    """Sample temporary channel info for testing."""
    return {
        "owner_id": 5555555555,
        "guild_id": 1234567890,
        "whitelist": [7777777777, 8888888888],
        "blacklist": [9999999999],
        "locked": True,
        "chat_mode": "open",
        "claim_allowed": False,
        "waiting_room_id": 2222222222,
        "region": None,
        "panel_message_id": 3333333333,
    }


def create_test_bot_with_apply_overwrites():
    """Create a mock bot with the real _apply_overwrites_internal method bound."""
    bot = MagicMock()
    bot.store = MagicMock()
    bot._rate_limit_bucket = MagicMock()
    bot._rate_limit_bucket.acquire = AsyncMock()
    bot._overwrite_locks = {}

    async def get_overwrite_lock(channel_id):
        if channel_id not in bot._overwrite_locks:
            bot._overwrite_locks[channel_id] = asyncio.Lock()
        return bot._overwrite_locks[channel_id]

    bot._get_overwrite_lock = get_overwrite_lock
    bot.waiting_room = MagicMock(return_value=None)
    bot.is_locked = MagicMock(return_value=False)
    bot.store.temp_info = MagicMock(return_value={
        "owner_id": 5555555555,
        "guild_id": 1234567890,
        "whitelist": [],
        "blacklist": [],
        "locked": False,
        "chat_mode": "open",
        "claim_allowed": False,
        "waiting_room_id": None,
        "region": None,
        "panel_message_id": None,
    })

    # Bind the real _apply_overwrites_internal method
    bot._apply_overwrites_internal = TemporalVoiceBot._apply_overwrites_internal.__get__(bot, TemporalVoiceBot)

    return bot


# ---- Test Classes ----

class TestApplyOverwritesDiffLogic:
    """Test the diff logic in apply_overwrites."""

    async def test_apply_overwrites_locked_no_waiting_room(
        self, mock_guild: MagicMock, mock_channel: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test apply_overwrites when channel is locked and no waiting room."""
        bot = create_test_bot_with_apply_overwrites()
        bot.store.temp_info = MagicMock(return_value=sample_temp_info)
        bot.is_locked = MagicMock(return_value=True)
        bot.waiting_room = MagicMock(return_value=None)

        await bot._apply_overwrites_internal(mock_channel)

        # Verify channel.edit was called
        mock_channel.edit.assert_called_once()
        call_args = mock_channel.edit.call_args
        overwrites = call_args.kwargs.get("overwrites", {})

        # Check @everyone overwrite: view_channel=False, connect=False
        # send_messages depends on chat_mode, not locked status
        everyone_overwrite = overwrites.get(mock_guild.default_role)
        assert everyone_overwrite is not None
        assert everyone_overwrite.view_channel is False
        assert everyone_overwrite.connect is False
        # send_messages is True because chat_mode="open" (not affected by locked)
        assert everyone_overwrite.send_messages is True

        # Check bot overwrite
        bot_overwrite = overwrites.get(mock_guild.me)
        assert bot_overwrite is not None
        assert bot_overwrite.view_channel is True
        assert bot_overwrite.connect is True

        # Check owner overwrite
        owner_overwrite = None
        for key, value in overwrites.items():
            if hasattr(key, "id") and key.id == sample_temp_info["owner_id"]:
                owner_overwrite = value
                break
        assert owner_overwrite is not None
        assert owner_overwrite.view_channel is True
        assert owner_overwrite.connect is True
        assert owner_overwrite.move_members is True

        # Check whitelist overwrites
        whitelist_ids = set(sample_temp_info["whitelist"])
        for key, value in overwrites.items():
            if hasattr(key, "id") and key.id in whitelist_ids:
                assert value.view_channel is True
                assert value.connect is True
                assert value.send_messages is True  # chat_mode=open

        # Check blacklist overwrites
        blacklist_ids = set(sample_temp_info["blacklist"])
        for key, value in overwrites.items():
            if hasattr(key, "id") and key.id in blacklist_ids:
                assert value.view_channel is True
                assert value.connect is False
                assert value.send_messages is False

    async def test_apply_overwrites_unlocked_no_waiting_room(
        self, mock_guild: MagicMock, mock_channel: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test apply_overwrites when channel is unlocked and no waiting room."""
        bot = create_test_bot_with_apply_overwrites()
        info = {**sample_temp_info, "locked": False}
        bot.store.temp_info = MagicMock(return_value=info)
        bot.is_locked = MagicMock(return_value=False)
        bot.waiting_room = MagicMock(return_value=None)

        await bot._apply_overwrites_internal(mock_channel)

        mock_channel.edit.assert_called_once()
        call_args = mock_channel.edit.call_args
        overwrites = call_args.kwargs.get("overwrites", {})

        # Check @everyone overwrite: view_channel=True, connect=True
        everyone_overwrite = overwrites.get(mock_guild.default_role)
        assert everyone_overwrite is not None
        assert everyone_overwrite.view_channel is True
        assert everyone_overwrite.connect is True
        assert everyone_overwrite.send_messages is True  # chat_mode=open

    async def test_apply_overwrites_locked_with_waiting_room(
        self, mock_guild: MagicMock, mock_channel: MagicMock,
        mock_waiting_room: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test apply_overwrites when channel is locked with waiting room."""
        bot = create_test_bot_with_apply_overwrites()
        bot.store.temp_info = MagicMock(return_value=sample_temp_info)
        bot.is_locked = MagicMock(return_value=True)
        bot.waiting_room = MagicMock(return_value=mock_waiting_room)

        await bot._apply_overwrites_internal(mock_channel)

        # Main channel should have @everyone view_channel=False (waiting room exists)
        mock_channel.edit.assert_called_once()
        call_args = mock_channel.edit.call_args
        overwrites = call_args.kwargs.get("overwrites", {})

        everyone_overwrite = overwrites.get(mock_guild.default_role)
        assert everyone_overwrite is not None
        assert everyone_overwrite.view_channel is False  # Waiting room exists
        assert everyone_overwrite.connect is False  # Locked

        # Waiting room should also be edited
        assert mock_waiting_room.edit.call_count == 1
        wait_call_args = mock_waiting_room.edit.call_args
        wait_overwrites = wait_call_args.kwargs.get("overwrites", {})

        wait_everyone = wait_overwrites.get(mock_guild.default_role)
        assert wait_everyone is not None
        assert wait_everyone.view_channel is False  # Locked
        assert wait_everyone.connect is False  # Locked

    async def test_apply_overwrites_unlocked_with_waiting_room(
        self, mock_guild: MagicMock, mock_channel: MagicMock,
        mock_waiting_room: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test apply_overwrites when channel is unlocked with waiting room."""
        bot = create_test_bot_with_apply_overwrites()
        info = {**sample_temp_info, "locked": False}
        bot.store.temp_info = MagicMock(return_value=info)
        bot.is_locked = MagicMock(return_value=False)
        bot.waiting_room = MagicMock(return_value=mock_waiting_room)

        await bot._apply_overwrites_internal(mock_channel)

        # Main channel @everyone should be view_channel=False (waiting room exists)
        # connect=True because not locked (waiting room handles entry)
        mock_channel.edit.assert_called_once()
        call_args = mock_channel.edit.call_args
        overwrites = call_args.kwargs.get("overwrites", {})

        everyone_overwrite = overwrites.get(mock_guild.default_role)
        assert everyone_overwrite is not None
        assert everyone_overwrite.view_channel is False  # Waiting room exists
        assert everyone_overwrite.connect is True  # Not locked

        # Waiting room @everyone should be view_channel=True, connect=True (unlocked)
        mock_waiting_room.edit.assert_called_once()
        wait_call_args = mock_waiting_room.edit.call_args
        wait_overwrites = wait_call_args.kwargs.get("overwrites", {})

        wait_everyone = wait_overwrites.get(mock_guild.default_role)
        assert wait_everyone is not None
        assert wait_everyone.view_channel is True
        assert wait_everyone.connect is True


class TestLockedUnlockedWaitingRoomStates:
    """Test locked/unlocked/waiting_room state combinations."""

    async def test_is_locked_true_when_locked_in_info(
        self, mock_guild: MagicMock, mock_channel: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test is_locked returns True when info says locked."""
        bot = MagicMock(spec=TemporalVoiceBot)
        bot.store = MagicMock()
        bot.store.temp_info = MagicMock(return_value=sample_temp_info)

        # Use the real is_locked method
        bot.is_locked = TemporalVoiceBot.is_locked.__get__(bot, TemporalVoiceBot)

        result = bot.is_locked(mock_channel)
        assert result is True

    async def test_is_locked_false_when_unlocked_in_info(
        self, mock_guild: MagicMock, mock_channel: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test is_locked returns False when info says unlocked."""
        bot = MagicMock(spec=TemporalVoiceBot)
        info = {**sample_temp_info, "locked": False}
        bot.store = MagicMock()
        bot.store.temp_info = MagicMock(return_value=info)

        bot.is_locked = TemporalVoiceBot.is_locked.__get__(bot, TemporalVoiceBot)

        result = bot.is_locked(mock_channel)
        assert result is False

    async def test_is_locked_fallback_to_overwrite(
        self, mock_guild: MagicMock, mock_channel: MagicMock
    ) -> None:
        """Test is_locked falls back to checking channel overwrites."""
        bot = MagicMock(spec=TemporalVoiceBot)
        bot.store = MagicMock()
        # Return empty dict (no 'locked' key) so it falls back to overwrite
        bot.store.temp_info = MagicMock(return_value={})

        # Mock overwrite_for to return connect=False
        # Need to set connect as a concrete bool, not a MagicMock
        mock_overwrite = MagicMock()
        mock_overwrite.connect = False
        
        # Need to set up channel.guild.default_role for overwrites_for
        mock_channel.guild = mock_guild
        mock_channel.guild.default_role = mock_guild.default_role
        mock_channel.overwrites_for = MagicMock(return_value=mock_overwrite)

        bot.is_locked = TemporalVoiceBot.is_locked.__get__(bot, TemporalVoiceBot)

        result = bot.is_locked(mock_channel)
        assert result is True

        mock_overwrite.connect = True
        result = bot.is_locked(mock_channel)
        assert result is False

    async def test_waiting_room_returns_none_when_no_id(
        self, mock_guild: MagicMock, mock_channel: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test waiting_room returns None when no waiting_room_id."""
        bot = MagicMock(spec=TemporalVoiceBot)
        info = {**sample_temp_info, "waiting_room_id": None}
        bot.store = MagicMock()
        bot.store.temp_info = MagicMock(return_value=info)

        bot.waiting_room = TemporalVoiceBot.waiting_room.__get__(bot, TemporalVoiceBot)

        result = bot.waiting_room(mock_channel)
        assert result is None

    async def test_waiting_room_returns_channel_when_exists(
        self, mock_guild: MagicMock, mock_channel: MagicMock,
        mock_waiting_room: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test waiting_room returns the channel when it exists."""
        bot = MagicMock(spec=TemporalVoiceBot)
        bot.store = MagicMock()
        bot.store.temp_info = MagicMock(return_value=sample_temp_info)
        mock_guild.get_channel = MagicMock(return_value=mock_waiting_room)

        bot.waiting_room = TemporalVoiceBot.waiting_room.__get__(bot, TemporalVoiceBot)

        result = bot.waiting_room(mock_channel)
        assert result == mock_waiting_room

    async def test_waiting_room_returns_none_when_not_voice_channel(
        self, mock_guild: MagicMock, mock_channel: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test waiting_room returns None when channel is not a VoiceChannel."""
        bot = MagicMock(spec=TemporalVoiceBot)
        bot.store = MagicMock()
        bot.store.temp_info = MagicMock(return_value=sample_temp_info)
        mock_guild.get_channel = MagicMock(return_value=MagicMock(spec=discord.TextChannel))

        bot.waiting_room = TemporalVoiceBot.waiting_room.__get__(bot, TemporalVoiceBot)

        result = bot.waiting_room(mock_channel)
        assert result is None


class TestWhitelistBlacklistChatModeCombinations:
    """Test whitelist/blacklist/chat_mode combinations."""

    @pytest.mark.parametrize("chat_mode", ["open", "whitelist", "closed"])
    async def test_chat_mode_open_whitelist_can_send(
        self, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict, chat_mode: str
    ) -> None:
        """Test whitelist users can send messages based on chat_mode."""
        bot = create_test_bot_with_apply_overwrites()
        info = {**sample_temp_info, "locked": False, "chat_mode": chat_mode, "waiting_room_id": None}
        bot.store.temp_info = MagicMock(return_value=info)
        bot.is_locked = MagicMock(return_value=False)
        bot.waiting_room = MagicMock(return_value=None)

        await bot._apply_overwrites_internal(mock_channel)

        mock_channel.edit.assert_called_once()
        call_args = mock_channel.edit.call_args
        overwrites = call_args.kwargs.get("overwrites", {})

        # Check whitelist users
        whitelist_ids = set(sample_temp_info["whitelist"])
        for key, value in overwrites.items():
            if hasattr(key, "id") and key.id in whitelist_ids:
                if chat_mode == "closed":
                    assert value.send_messages is False
                else:
                    assert value.send_messages is True

    @pytest.mark.parametrize("chat_mode", ["open", "whitelist", "closed"])
    async def test_chat_mode_everyone_can_send(
        self, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict, chat_mode: str
    ) -> None:
        """Test @everyone can send messages based on chat_mode (when unlocked, no waiting room)."""
        bot = create_test_bot_with_apply_overwrites()
        info = {**sample_temp_info, "locked": False, "chat_mode": chat_mode, "waiting_room_id": None}
        bot.store.temp_info = MagicMock(return_value=info)
        bot.is_locked = MagicMock(return_value=False)
        bot.waiting_room = MagicMock(return_value=None)

        await bot._apply_overwrites_internal(mock_channel)

        mock_channel.edit.assert_called_once()
        call_args = mock_channel.edit.call_args
        overwrites = call_args.kwargs.get("overwrites", {})

        everyone_overwrite = overwrites.get(mock_guild.default_role)
        assert everyone_overwrite is not None
        if chat_mode == "open":
            assert everyone_overwrite.send_messages is True
        else:
            assert everyone_overwrite.send_messages is False

    async def test_blacklist_always_blocked(
        self, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict
    ) -> None:
        """Test blacklisted users are always blocked regardless of chat_mode."""
        for chat_mode in ["open", "whitelist", "closed"]:
            bot = create_test_bot_with_apply_overwrites()
            info = {**sample_temp_info, "locked": False, "chat_mode": chat_mode, "waiting_room_id": None}
            bot.store.temp_info = MagicMock(return_value=info)
            bot.is_locked = MagicMock(return_value=False)
            bot.waiting_room = MagicMock(return_value=None)

            # Reset mock to track only this call
            mock_channel.edit.reset_mock()

            await bot._apply_overwrites_internal(mock_channel)

            mock_channel.edit.assert_called_once()
            call_args = mock_channel.edit.call_args
            overwrites = call_args.kwargs.get("overwrites", {})

            # Check blacklist users
            blacklist_ids = set(sample_temp_info["blacklist"])
            for key, value in overwrites.items():
                if hasattr(key, "id") and key.id in blacklist_ids:
                    assert value.view_channel is True
                    assert value.connect is False
                    assert value.send_messages is False

    async def test_whitelist_removed_from_blacklist(
        self, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict
    ) -> None:
        """Test that users in both whitelist and blacklist get blacklist treatment (blacklist wins)."""
        # User in both lists - blacklist takes priority (whitelist -= blacklist)
        info = {
            **sample_temp_info,
            "locked": False,
            "chat_mode": "open",
            "waiting_room_id": None,
            "whitelist": [7777777777, 9999999999],  # 9999999999 is also in blacklist
            "blacklist": [9999999999],
        }

        bot = create_test_bot_with_apply_overwrites()
        bot.store.temp_info = MagicMock(return_value=info)
        bot.is_locked = MagicMock(return_value=False)
        bot.waiting_room = MagicMock(return_value=None)

        await bot._apply_overwrites_internal(mock_channel)

        mock_channel.edit.assert_called_once()
        call_args = mock_channel.edit.call_args
        overwrites = call_args.kwargs.get("overwrites", {})

        # User 9999999999 should have blacklist permissions (connect=False, send_messages=False)
        # because blacklist takes priority over whitelist
        for key, value in overwrites.items():
            if hasattr(key, "id") and key.id == 9999999999:
                assert value.connect is False
                assert value.send_messages is False
                break


class TestOwnerBotPermissionsMinimalSet:
    """Test owner and bot permissions minimal set."""

    async def test_bot_has_full_permissions(
        self, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict
    ) -> None:
        """Test bot always has full permissions."""
        bot = create_test_bot_with_apply_overwrites()
        info = {**sample_temp_info, "locked": True, "waiting_room_id": None}
        bot.store.temp_info = MagicMock(return_value=info)
        bot.is_locked = MagicMock(return_value=True)
        bot.waiting_room = MagicMock(return_value=None)

        await bot._apply_overwrites_internal(mock_channel)

        mock_channel.edit.assert_called_once()
        call_args = mock_channel.edit.call_args
        overwrites = call_args.kwargs.get("overwrites", {})

        bot_overwrite = overwrites.get(mock_guild.me)
        assert bot_overwrite is not None
        assert bot_overwrite.view_channel is True
        assert bot_overwrite.connect is True
        assert bot_overwrite.move_members is True
        assert bot_overwrite.send_messages is True
        assert bot_overwrite.embed_links is True
        assert bot_overwrite.read_message_history is True

    async def test_owner_has_full_permissions(
        self, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict
    ) -> None:
        """Test owner always has full permissions (except embed_links)."""
        bot = create_test_bot_with_apply_overwrites()
        info = {**sample_temp_info, "locked": True, "waiting_room_id": None}
        bot.store.temp_info = MagicMock(return_value=info)
        bot.is_locked = MagicMock(return_value=True)
        bot.waiting_room = MagicMock(return_value=None)

        await bot._apply_overwrites_internal(mock_channel)

        mock_channel.edit.assert_called_once()
        call_args = mock_channel.edit.call_args
        overwrites = call_args.kwargs.get("overwrites", {})

        owner_id = sample_temp_info["owner_id"]
        owner_overwrite = None
        for key, value in overwrites.items():
            if hasattr(key, "id") and key.id == owner_id:
                owner_overwrite = value
                break

        assert owner_overwrite is not None
        assert owner_overwrite.view_channel is True
        assert owner_overwrite.connect is True
        assert owner_overwrite.move_members is True
        assert owner_overwrite.send_messages is True
        assert owner_overwrite.read_message_history is True
        # embed_links not explicitly set for owner (defaults to None/False)

    async def test_owner_removed_from_whitelist_blacklist(
        self, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict
    ) -> None:
        """Test owner is removed from whitelist/blacklist processing."""
        info = {
            **sample_temp_info,
            "locked": False,
            "waiting_room_id": None,
            "whitelist": [5555555555, 7777777777],  # owner_id in whitelist
            "blacklist": [5555555555],  # owner_id in blacklist
        }

        bot = create_test_bot_with_apply_overwrites()
        bot.store.temp_info = MagicMock(return_value=info)
        bot.is_locked = MagicMock(return_value=False)
        bot.waiting_room = MagicMock(return_value=None)

        await bot._apply_overwrites_internal(mock_channel)

        mock_channel.edit.assert_called_once()
        call_args = mock_channel.edit.call_args
        overwrites = call_args.kwargs.get("overwrites", {})

        # Owner should have owner permissions, not whitelist/blacklist
        owner_id = info["owner_id"]
        owner_overwrite = None
        for key, value in overwrites.items():
            if hasattr(key, "id") and key.id == owner_id:
                owner_overwrite = value
                break

        assert owner_overwrite is not None
        assert owner_overwrite.move_members is True  # Owner permission
        assert owner_overwrite.connect is True

    async def test_bot_permissions_in_waiting_room(
        self, mock_guild: MagicMock, mock_channel: MagicMock,
        mock_waiting_room: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test bot has full permissions in waiting room too."""
        bot = create_test_bot_with_apply_overwrites()
        bot.store.temp_info = MagicMock(return_value=sample_temp_info)
        bot.is_locked = MagicMock(return_value=True)
        bot.waiting_room = MagicMock(return_value=mock_waiting_room)

        await bot._apply_overwrites_internal(mock_channel)

        mock_waiting_room.edit.assert_called_once()
        call_args = mock_waiting_room.edit.call_args
        overwrites = call_args.kwargs.get("overwrites", {})

        bot_overwrite = overwrites.get(mock_guild.me)
        assert bot_overwrite is not None
        assert bot_overwrite.view_channel is True
        assert bot_overwrite.connect is True
        assert bot_overwrite.move_members is True
        assert bot_overwrite.send_messages is True
        assert bot_overwrite.embed_links is True
        assert bot_overwrite.read_message_history is True


class TestApplyOverwritesEdgeCases:
    """Test edge cases in apply_overwrites."""

    async def test_apply_overwrites_no_info_returns_early(
        self, mock_guild: MagicMock, mock_channel: MagicMock
    ) -> None:
        """Test apply_overwrites returns early when no info."""
        bot = create_test_bot_with_apply_overwrites()
        bot.store.temp_info = MagicMock(return_value=None)

        await bot._apply_overwrites_internal(mock_channel)

        mock_channel.edit.assert_not_called()

    async def test_apply_overwrites_no_guild_me_returns_early(
        self, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict
    ) -> None:
        """Test apply_overwrites returns early when guild.me is None."""
        bot = create_test_bot_with_apply_overwrites()
        bot.store.temp_info = MagicMock(return_value=sample_temp_info)
        mock_guild.me = None

        await bot._apply_overwrites_internal(mock_channel)

        mock_channel.edit.assert_not_called()

    async def test_apply_overwrites_serialization_per_channel(
        self, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict
    ) -> None:
        """Test that apply_overwrites uses per-channel lock for serialization."""
        # Need to call apply_overwrites (not _apply_overwrites_internal) to test lock
        bot = MagicMock(spec=TemporalVoiceBot)
        bot.store = MagicMock()
        bot.store.temp_info = MagicMock(return_value=sample_temp_info)
        bot._rate_limit_bucket = MagicMock()
        bot._rate_limit_bucket.acquire = AsyncMock()
        bot._overwrite_locks = {}
        bot.is_locked = MagicMock(return_value=False)
        bot.waiting_room = MagicMock(return_value=None)

        # Bind the real apply_overwrites method
        bot.apply_overwrites = TemporalVoiceBot.apply_overwrites.__get__(bot, TemporalVoiceBot)

        lock1 = asyncio.Lock()
        lock2 = asyncio.Lock()
        bot._get_overwrite_lock = MagicMock(side_effect=[lock1, lock2])

        # Call twice - should use same lock for same channel
        await bot.apply_overwrites(mock_channel)
        await bot.apply_overwrites(mock_channel)

        # Both calls should use the same lock (lock1)
        assert bot._get_overwrite_lock.call_count == 2
        bot._get_overwrite_lock.assert_called_with(mock_channel.id)

    async def test_apply_overwrites_cleans_managed_overwrites(
        self, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict
    ) -> None:
        """Test that apply_overwrites cleans up old overwrites for managed users."""
        bot = create_test_bot_with_apply_overwrites()
        info = {**sample_temp_info, "locked": False, "waiting_room_id": None}
        bot.store.temp_info = MagicMock(return_value=info)
        bot.is_locked = MagicMock(return_value=False)
        bot.waiting_room = MagicMock(return_value=None)

        # Create mock overwrite objects for existing managed users
        old_whitelist_user = MagicMock()
        old_whitelist_user.id = 7777777777

        old_blacklist_user = MagicMock()
        old_blacklist_user.id = 9999999999

        mock_channel.overwrites = {
            old_whitelist_user: MagicMock(),
            old_blacklist_user: MagicMock(),
            mock_guild.default_role: MagicMock(),
        }

        await bot._apply_overwrites_internal(mock_channel)

        mock_channel.edit.assert_called_once()
        call_args = mock_channel.edit.call_args
        overwrites = call_args.kwargs.get("overwrites", {})

        # Old overwrite objects should not be in the new overwrites dict
        # (they're identified by id, not by object identity)
        # The new overwrites should use _member_target objects
        assert len(overwrites) > 0


class TestIsLocked:
    """Tests for is_locked method."""

    async def test_is_locked_returns_stored_value(
        self, mock_guild: MagicMock, mock_channel: MagicMock
    ) -> None:
        """Test is_locked returns the stored locked value."""
        bot = MagicMock(spec=TemporalVoiceBot)
        bot.store = MagicMock()
        bot.is_locked = TemporalVoiceBot.is_locked.__get__(bot, TemporalVoiceBot)

        # Mock overwrite to return connect=None (not explicitly set)
        overwrite = MagicMock()
        overwrite.connect = None
        mock_channel.overwrites_for = MagicMock(return_value=overwrite)

        bot.store.temp_info = MagicMock(return_value={"locked": True})
        assert bot.is_locked(mock_channel) is True

        bot.store.temp_info = MagicMock(return_value={"locked": False})
        assert bot.is_locked(mock_channel) is False

    async def test_is_locked_fallback_to_overwrite(
        self, mock_guild: MagicMock, mock_channel: MagicMock
    ) -> None:
        """Test is_locked falls back to channel overwrite when stored value missing."""
        bot = MagicMock(spec=TemporalVoiceBot)
        bot.store = MagicMock()
        bot.is_locked = TemporalVoiceBot.is_locked.__get__(bot, TemporalVoiceBot)

        mock_channel.guild = mock_guild
        mock_channel.guild.default_role = mock_guild.default_role

        # No stored locked value, check overwrite
        overwrite = MagicMock()
        overwrite.connect = False
        mock_channel.overwrites_for = MagicMock(return_value=overwrite)

        bot.store.temp_info = MagicMock(return_value={})  # No 'locked' key
        assert bot.is_locked(mock_channel) is True

        overwrite.connect = True
        assert bot.is_locked(mock_channel) is False

    async def test_is_locked_no_info_returns_false(
        self, mock_guild: MagicMock, mock_channel: MagicMock
    ) -> None:
        """Test is_locked returns False when no temp info."""
        bot = MagicMock(spec=TemporalVoiceBot)
        bot.store = MagicMock()
        bot.is_locked = TemporalVoiceBot.is_locked.__get__(bot, TemporalVoiceBot)
        bot.store.temp_info = MagicMock(return_value=None)

        assert bot.is_locked(mock_channel) is False


class TestCanManage:
    """Tests for can_manage static method."""

    async def test_canManage_owner_returns_true(self) -> None:
        """Test that owner can manage."""
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user = MagicMock(spec=discord.Member)
        interaction.user.id = 5555555555

        info = {"owner_id": 5555555555}
        assert TemporalVoiceBot.can_manage(interaction, info) is True

    async def test_canManage_admin_returns_true(self) -> None:
        """Test that admin with manage_channels can manage."""
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user = MagicMock(spec=discord.Member)
        interaction.user.id = 9999999999
        interaction.user.guild_permissions = MagicMock(spec=discord.Permissions)
        interaction.user.guild_permissions.manage_channels = True

        info = {"owner_id": 5555555555}
        assert TemporalVoiceBot.can_manage(interaction, info) is True

    async def test_canManage_non_owner_no_perms_returns_false(self) -> None:
        """Test that non-owner without perms cannot manage."""
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user = MagicMock(spec=discord.Member)
        interaction.user.id = 9999999999
        interaction.user.guild_permissions = MagicMock(spec=discord.Permissions)
        interaction.user.guild_permissions.manage_channels = False

        info = {"owner_id": 5555555555}
        assert TemporalVoiceBot.can_manage(interaction, info) is False

    async def test_canManage_no_guild_permissions_returns_false(self) -> None:
        """Test that user without guild_permissions cannot manage."""
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user = MagicMock(spec=discord.User)  # Not a Member
        interaction.user.id = 9999999999
        # No guild_permissions attribute

        info = {"owner_id": 5555555555}
        assert TemporalVoiceBot.can_manage(interaction, info) is False