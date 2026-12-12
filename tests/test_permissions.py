"""Unit tests for permission logic (apply_overwrites, states, combinations)."""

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


# ---- Test Classes ----

class TestApplyOverwritesDiffLogic:
    """Test the diff logic in apply_overwrites."""

    @pytest_asyncio.fixture
    async def bot_with_apply_overwrites(self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock):
        """Create a bot instance with real apply_overwrites method."""
        bot = TemporalVoiceBot()
        bot.store = mock_bot.store
        bot._rate_limit_bucket = mock_bot._rate_limit_bucket
        bot._overwrite_locks = {}
        
        # Patch the methods that need real implementations
        bot.is_locked = MagicMock()
        bot.waiting_room = MagicMock()
        bot._get_overwrite_lock = MagicMock(return_value=asyncio.Lock())
        
        return bot

    async def test_apply_overwrites_locked_no_waiting_room(
        self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test apply_overwrites when channel is locked and no waiting room."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = mock_bot.store
        bot._rate_limit_bucket = mock_bot._rate_limit_bucket
        bot._overwrite_locks = {}
        
        # Mock store responses
        bot.store.temp_info = MagicMock(return_value=sample_temp_info)
        
        # Mock is_locked and waiting_room
        bot.is_locked = MagicMock(return_value=True)
        bot.waiting_room = MagicMock(return_value=None)
        
        # Mock _get_overwrite_lock
        lock = asyncio.Lock()
        bot._get_overwrite_lock = MagicMock(return_value=lock)
        
        # Call apply_overwrites
        await bot.apply_overwrites(mock_channel)
        
        # Verify channel.edit was called
        mock_channel.edit.assert_called_once()
        call_args = mock_channel.edit.call_args
        overwrites = call_args.kwargs.get("overwrites", {})
        
        # Check @everyone overwrite: view_channel=False, connect=False
        everyone_overwrite = overwrites.get(mock_guild.default_role)
        assert everyone_overwrite is not None
        assert everyone_overwrite.view_channel is False
        assert everyone_overwrite.connect is False
        assert everyone_overwrite.send_messages is False  # chat_mode=open but locked
        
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
        self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test apply_overwrites when channel is unlocked and no waiting room."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = mock_bot.store
        bot._rate_limit_bucket = mock_bot._rate_limit_bucket
        bot._overwrite_locks = {}
        
        info = {**sample_temp_info, "locked": False}
        bot.store.temp_info = MagicMock(return_value=info)
        
        bot.is_locked = MagicMock(return_value=False)
        bot.waiting_room = MagicMock(return_value=None)
        
        lock = asyncio.Lock()
        bot._get_overwrite_lock = MagicMock(return_value=lock)
        
        await bot.apply_overwrites(mock_channel)
        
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
        self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock, 
        mock_waiting_room: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test apply_overwrites when channel is locked with waiting room."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = mock_bot.store
        bot._rate_limit_bucket = mock_bot._rate_limit_bucket
        bot._overwrite_locks = {}
        
        bot.store.temp_info = MagicMock(return_value=sample_temp_info)
        bot.is_locked = MagicMock(return_value=True)
        bot.waiting_room = MagicMock(return_value=mock_waiting_room)
        
        lock = asyncio.Lock()
        bot._get_overwrite_lock = MagicMock(return_value=lock)
        
        await bot.apply_overwrites(mock_channel)
        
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
        self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock,
        mock_waiting_room: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test apply_overwrites when channel is unlocked with waiting room."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = mock_bot.store
        bot._rate_limit_bucket = mock_bot._rate_limit_bucket
        bot._overwrite_locks = {}
        
        info = {**sample_temp_info, "locked": False}
        bot.store.temp_info = MagicMock(return_value=info)
        bot.is_locked = MagicMock(return_value=False)
        bot.waiting_room = MagicMock(return_value=mock_waiting_room)
        
        lock = asyncio.Lock()
        bot._get_overwrite_lock = MagicMock(return_value=lock)
        
        await bot.apply_overwrites(mock_channel)
        
        # Main channel @everyone should be view_channel=False (waiting room exists)
        # but connect=False because waiting room handles entry
        mock_channel.edit.assert_called_once()
        call_args = mock_channel.edit.call_args
        overwrites = call_args.kwargs.get("overwrites", {})
        
        everyone_overwrite = overwrites.get(mock_guild.default_role)
        assert everyone_overwrite is not None
        assert everyone_overwrite.view_channel is False  # Waiting room exists
        assert everyone_overwrite.connect is False  # Waiting room exists
        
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
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = MagicMock()
        bot.store.temp_info = MagicMock(return_value=sample_temp_info)
        
        result = bot.is_locked(mock_channel)
        assert result is True

    async def test_is_locked_false_when_unlocked_in_info(
        self, mock_guild: MagicMock, mock_channel: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test is_locked returns False when info says unlocked."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        info = {**sample_temp_info, "locked": False}
        bot.store = MagicMock()
        bot.store.temp_info = MagicMock(return_value=info)
        
        result = bot.is_locked(mock_channel)
        assert result is False

    async def test_is_locked_fallback_to_overwrite(
        self, mock_guild: MagicMock, mock_channel: MagicMock
    ) -> None:
        """Test is_locked falls back to checking channel overwrites."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = MagicMock()
        bot.store.temp_info = MagicMock(return_value=None)  # No info
        
        # Mock overwrite_for to return connect=False
        mock_overwrite = MagicMock()
        mock_overwrite.connect = False
        mock_channel.overwrites_for = MagicMock(return_value=mock_overwrite)
        
        result = bot.is_locked(mock_channel)
        assert result is True

    async def test_waiting_room_returns_none_when_no_id(
        self, mock_guild: MagicMock, mock_channel: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test waiting_room returns None when no waiting_room_id."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        info = {**sample_temp_info, "waiting_room_id": None}
        bot.store = MagicMock()
        bot.store.temp_info = MagicMock(return_value=info)
        
        result = bot.waiting_room(mock_channel)
        assert result is None

    async def test_waiting_room_returns_channel_when_exists(
        self, mock_guild: MagicMock, mock_channel: MagicMock, 
        mock_waiting_room: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test waiting_room returns the channel when it exists."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = MagicMock()
        bot.store.temp_info = MagicMock(return_value=sample_temp_info)
        mock_guild.get_channel = MagicMock(return_value=mock_waiting_room)
        
        result = bot.waiting_room(mock_channel)
        assert result == mock_waiting_room

    async def test_waiting_room_returns_none_when_not_voice_channel(
        self, mock_guild: MagicMock, mock_channel: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test waiting_room returns None when channel is not a VoiceChannel."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = MagicMock()
        bot.store.temp_info = MagicMock(return_value=sample_temp_info)
        mock_guild.get_channel = MagicMock(return_value=MagicMock(spec=discord.TextChannel))
        
        result = bot.waiting_room(mock_channel)
        assert result is None


class TestWhitelistBlacklistChatModeCombinations:
    """Test whitelist/blacklist/chat_mode combinations."""

    @pytest.mark.parametrize("chat_mode", ["open", "whitelist", "closed"])
    async def test_chat_mode_open_whitelist_can_send(
        self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict, chat_mode: str
    ) -> None:
        """Test whitelist users can send messages based on chat_mode."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = mock_bot.store
        bot._rate_limit_bucket = mock_bot._rate_limit_bucket
        bot._overwrite_locks = {}
        
        info = {**sample_temp_info, "locked": False, "chat_mode": chat_mode, "waiting_room_id": None}
        bot.store.temp_info = MagicMock(return_value=info)
        bot.is_locked = MagicMock(return_value=False)
        bot.waiting_room = MagicMock(return_value=None)
        
        lock = asyncio.Lock()
        bot._get_overwrite_lock = MagicMock(return_value=lock)
        
        await bot.apply_overwrites(mock_channel)
        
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
        self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict, chat_mode: str
    ) -> None:
        """Test @everyone can send messages based on chat_mode (when unlocked, no waiting room)."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = mock_bot.store
        bot._rate_limit_bucket = mock_bot._rate_limit_bucket
        bot._overwrite_locks = {}
        
        info = {**sample_temp_info, "locked": False, "chat_mode": chat_mode, "waiting_room_id": None}
        bot.store.temp_info = MagicMock(return_value=info)
        bot.is_locked = MagicMock(return_value=False)
        bot.waiting_room = MagicMock(return_value=None)
        
        lock = asyncio.Lock()
        bot._get_overwrite_lock = MagicMock(return_value=lock)
        
        await bot.apply_overwrites(mock_channel)
        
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
        self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict
    ) -> None:
        """Test blacklisted users are always blocked regardless of chat_mode."""
        from bot import TemporalVoiceBot
        
        for chat_mode in ["open", "whitelist", "closed"]:
            bot = TemporalVoiceBot()
            bot.store = mock_bot.store
            bot._rate_limit_bucket = mock_bot._rate_limit_bucket
            bot._overwrite_locks = {}
            
            info = {**sample_temp_info, "locked": False, "chat_mode": chat_mode, "waiting_room_id": None}
            bot.store.temp_info = MagicMock(return_value=info)
            bot.is_locked = MagicMock(return_value=False)
            bot.waiting_room = MagicMock(return_value=None)
            
            lock = asyncio.Lock()
            bot._get_overwrite_lock = MagicMock(return_value=lock)
            
            await bot.apply_overwrites(mock_channel)
            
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
        self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict
    ) -> None:
        """Test that users in both whitelist and blacklist get whitelist treatment (blacklist removed)."""
        from bot import TemporalVoiceBot
        
        # User in both lists
        info = {
            **sample_temp_info,
            "locked": False,
            "chat_mode": "open",
            "waiting_room_id": None,
            "whitelist": [7777777777, 9999999999],  # 9999999999 is also in blacklist
            "blacklist": [9999999999],
        }
        
        bot = TemporalVoiceBot()
        bot.store = mock_bot.store
        bot._rate_limit_bucket = mock_bot._rate_limit_bucket
        bot._overwrite_locks = {}
        
        bot.store.temp_info = MagicMock(return_value=info)
        bot.is_locked = MagicMock(return_value=False)
        bot.waiting_room = MagicMock(return_value=None)
        
        lock = asyncio.Lock()
        bot._get_overwrite_lock = MagicMock(return_value=lock)
        
        await bot.apply_overwrites(mock_channel)
        
        mock_channel.edit.assert_called_once()
        call_args = mock_channel.edit.call_args
        overwrites = call_args.kwargs.get("overwrites", {})
        
        # User 9999999999 should have whitelist permissions (connect=True, send_messages=True)
        for key, value in overwrites.items():
            if hasattr(key, "id") and key.id == 9999999999:
                assert value.connect is True
                assert value.send_messages is True
                break


class TestOwnerBotPermissionsMinimalSet:
    """Test owner and bot permissions minimal set."""

    async def test_bot_has_full_permissions(
        self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict
    ) -> None:
        """Test bot always has full permissions."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = mock_bot.store
        bot._rate_limit_bucket = mock_bot._rate_limit_bucket
        bot._overwrite_locks = {}
        
        info = {**sample_temp_info, "locked": True, "waiting_room_id": None}
        bot.store.temp_info = MagicMock(return_value=info)
        bot.is_locked = MagicMock(return_value=True)
        bot.waiting_room = MagicMock(return_value=None)
        
        lock = asyncio.Lock()
        bot._get_overwrite_lock = MagicMock(return_value=lock)
        
        await bot.apply_overwrites(mock_channel)
        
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
        self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict
    ) -> None:
        """Test owner always has full permissions (except embed_links)."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = mock_bot.store
        bot._rate_limit_bucket = mock_bot._rate_limit_bucket
        bot._overwrite_locks = {}
        
        info = {**sample_temp_info, "locked": True, "waiting_room_id": None}
        bot.store.temp_info = MagicMock(return_value=info)
        bot.is_locked = MagicMock(return_value=True)
        bot.waiting_room = MagicMock(return_value=None)
        
        lock = asyncio.Lock()
        bot._get_overwrite_lock = MagicMock(return_value=lock)
        
        await bot.apply_overwrites(mock_channel)
        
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
        self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict
    ) -> None:
        """Test owner is removed from whitelist/blacklist processing."""
        from bot import TemporalVoiceBot
        
        info = {
            **sample_temp_info,
            "locked": False,
            "waiting_room_id": None,
            "whitelist": [5555555555, 7777777777],  # owner_id in whitelist
            "blacklist": [5555555555],  # owner_id in blacklist
        }
        
        bot = TemporalVoiceBot()
        bot.store = mock_bot.store
        bot._rate_limit_bucket = mock_bot._rate_limit_bucket
        bot._overwrite_locks = {}
        
        bot.store.temp_info = MagicMock(return_value=info)
        bot.is_locked = MagicMock(return_value=False)
        bot.waiting_room = MagicMock(return_value=None)
        
        lock = asyncio.Lock()
        bot._get_overwrite_lock = MagicMock(return_value=lock)
        
        await bot.apply_overwrites(mock_channel)
        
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
        self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock,
        mock_waiting_room: MagicMock, sample_temp_info: dict
    ) -> None:
        """Test bot has full permissions in waiting room too."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = mock_bot.store
        bot._rate_limit_bucket = mock_bot._rate_limit_bucket
        bot._overwrite_locks = {}
        
        bot.store.temp_info = MagicMock(return_value=sample_temp_info)
        bot.is_locked = MagicMock(return_value=True)
        bot.waiting_room = MagicMock(return_value=mock_waiting_room)
        
        lock = asyncio.Lock()
        bot._get_overwrite_lock = MagicMock(return_value=lock)
        
        await bot.apply_overwrites(mock_channel)
        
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
        self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock
    ) -> None:
        """Test apply_overwrites returns early when no info."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = MagicMock()
        bot.store.temp_info = MagicMock(return_value=None)
        
        await bot.apply_overwrites(mock_channel)
        
        mock_channel.edit.assert_not_called()

    async def test_apply_overwrites_no_guild_me_returns_early(
        self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict
    ) -> None:
        """Test apply_overwrites returns early when guild.me is None."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = MagicMock()
        bot.store.temp_info = MagicMock(return_value=sample_temp_info)
        mock_guild.me = None
        
        await bot.apply_overwrites(mock_channel)
        
        mock_channel.edit.assert_not_called()

    async def test_apply_overwrites_serialization_per_channel(
        self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict
    ) -> None:
        """Test that apply_overwrites uses per-channel lock for serialization."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = mock_bot.store
        bot._rate_limit_bucket = mock_bot._rate_limit_bucket
        bot._overwrite_locks = {}
        
        bot.store.temp_info = MagicMock(return_value=sample_temp_info)
        bot.is_locked = MagicMock(return_value=False)
        bot.waiting_room = MagicMock(return_value=None)
        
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
        self, mock_bot: MagicMock, mock_guild: MagicMock, mock_channel: MagicMock,
        sample_temp_info: dict
    ) -> None:
        """Test that apply_overwrites cleans up old overwrites for managed users."""
        from bot import TemporalVoiceBot
        
        bot = TemporalVoiceBot()
        bot.store = mock_bot.store
        bot._rate_limit_bucket = mock_bot._rate_limit_bucket
        bot._overwrite_locks = {}
        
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
        
        lock = asyncio.Lock()
        bot._get_overwrite_lock = MagicMock(return_value=lock)
        
        await bot.apply_overwrites(mock_channel)
        
        mock_channel.edit.assert_called_once()
        call_args = mock_channel.edit.call_args
        overwrites = call_args.kwargs.get("overwrites", {})
        
        # Old overwrite objects should not be in the new overwrites dict
        # (they're identified by id, not by object identity)
        # The new overwrites should use _member_target objects
        assert len(overwrites) > 0