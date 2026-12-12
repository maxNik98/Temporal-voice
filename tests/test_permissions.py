"""Tests for permission logic in TemporalVoiceBot."""

from __future__ import annotations

import asyncio
from typing import Optional
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from bot import TemporalVoiceBot
from constants import CHAT_LABELS
from utils import _member_target


class MockVoiceChannel:
    """Mock VoiceChannel for testing permission logic without Discord."""

    def __init__(
        self,
        channel_id: int,
        guild: "MockGuild",
        name: str = "Test Channel",
        overwrites: Optional[dict] = None,
    ):
        self.id = channel_id
        self.name = name
        self.guild = guild
        self.overwrites = overwrites or {}
        self.members: list = []
        self.user_limit = 0
        self.category = None
        self._edited_overwrites: Optional[dict] = None

    def permissions_for(self, member) -> MagicMock:
        perms = MagicMock(spec=discord.Permissions)
        perms.manage_channels = True
        perms.view_channel = True
        perms.connect = True
        perms.move_members = True
        perms.send_messages = True
        perms.embed_links = True
        perms.read_message_history = True
        return perms

    async def edit(self, **kwargs):
        if "overwrites" in kwargs:
            self._edited_overwrites = kwargs["overwrites"]
            self.overwrites = kwargs["overwrites"]

    async def set_permissions(self, target, overwrite=None, reason=None):
        if overwrite is None:
            self.overwrites.pop(target, None)
        else:
            self.overwrites[target] = overwrite

    async def delete(self, reason=None):
        pass

    async def send(self, content=None, embed=None, view=None):
        msg = MagicMock()
        msg.id = 9999999999
        return msg

    def fetch_message(self, msg_id):
        return AsyncMock()

    def overwrites_for(self, role):
        """Mock overwrites_for method."""
        return self.overwrites.get(role)


class MockGuild:
    """Mock Guild for testing."""

    def __init__(self, guild_id: int = 1234567890):
        self.id = guild_id
        self.name = "Test Guild"
        self.default_role = MagicMock(spec=discord.Role)
        self.default_role.id = guild_id
        self.default_role.name = "@everyone"
        self.me = MagicMock(spec=discord.Member)
        self.me.id = 9876543210
        self.me.guild_permissions = MagicMock(spec=discord.Permissions)
        self.me.guild_permissions.manage_channels = True
        self.me.guild_permissions.manage_roles = True
        self.me.guild_permissions.move_members = True
        self.me.guild_permissions.view_channel = True
        self.me.guild_permissions.connect = True
        self.me.guild_permissions.send_messages = True
        self.me.guild_permissions.embed_links = True
        self.me.guild_permissions.read_message_history = True
        self._channels: dict[int, MockVoiceChannel] = {}
        self._members: dict[int, MagicMock] = {}

    def get_channel(self, channel_id: int):
        return self._channels.get(channel_id)

    def get_member(self, member_id: int):
        return self._members.get(member_id)

    async def fetch_member(self, member_id: int):
        return self._members.get(member_id)

    async def create_voice_channel(self, name, category=None, overwrites=None, **kwargs):
        channel = MockVoiceChannel(len(self._channels) + 10000, self, name, overwrites)
        self._channels[channel.id] = channel
        return channel

    async def create_category(self, name, overwrites=None, **kwargs):
        cat = MagicMock(spec=discord.CategoryChannel)
        cat.id = len(self._channels) + 20000
        cat.name = name
        return cat


def _make_default_info(**kwargs):
    """Create default temp info dict."""
    defaults = {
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
    }
    defaults.update(kwargs)
    return defaults


def create_test_bot():
    """Create a mock bot with the real _apply_overwrites_internal method bound."""
    bot = MagicMock()
    bot.store = MagicMock()
    bot._overwrite_locks = {}

    # Mock rate limit bucket with an async acquire that returns immediately
    bot._rate_limit_bucket = MagicMock()
    bot._rate_limit_bucket.acquire = AsyncMock()

    async def get_overwrite_lock(channel_id):
        if channel_id not in bot._overwrite_locks:
            bot._overwrite_locks[channel_id] = asyncio.Lock()
        return bot._overwrite_locks[channel_id]

    bot._get_overwrite_lock = get_overwrite_lock
    bot.waiting_room = MagicMock(return_value=None)
    bot.is_locked = MagicMock(return_value=False)
    bot.store.temp_info = MagicMock(return_value=_make_default_info())

    # Bind the real method to the mock bot
    bot._apply_overwrites_internal = TemporalVoiceBot._apply_overwrites_internal.__get__(bot, TemporalVoiceBot)
    return bot


class TestApplyOverwrites:
    """Tests for apply_overwrites diff logic."""

    @pytest.fixture
    def setup_bot_and_channel(self):
        """Set up a bot with a mock channel and guild."""
        guild = MockGuild(1234567890)
        channel = MockVoiceChannel(1111111111, guild, "Test Channel")
        guild._channels[channel.id] = channel

        bot = create_test_bot()
        return bot, channel, guild

    @pytest.mark.asyncio
    async def test_apply_overwrites_default_permissions(self, setup_bot_and_channel):
        """Test default permissions for unlocked channel with no waiting room."""
        bot, channel, guild = setup_bot_and_channel

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        assert overwrites is not None

        # @everyone should have view_channel=True, connect=True, send_messages=True
        everyone_overwrite = overwrites[guild.default_role]
        assert everyone_overwrite.view_channel is True
        assert everyone_overwrite.connect is True
        assert everyone_overwrite.send_messages is True

        # Bot should have full permissions
        bot_overwrite = overwrites[guild.me]
        assert bot_overwrite.view_channel is True
        assert bot_overwrite.connect is True
        assert bot_overwrite.move_members is True
        assert bot_overwrite.send_messages is True

    @pytest.mark.asyncio
    async def test_apply_overwrites_locked_channel(self, setup_bot_and_channel):
        """Test permissions when channel is locked."""
        bot, channel, guild = setup_bot_and_channel
        bot.is_locked = MagicMock(return_value=True)

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        everyone_overwrite = overwrites[guild.default_role]
        assert everyone_overwrite.connect is False
        assert everyone_overwrite.view_channel is False  # Locked = not visible

    @pytest.mark.asyncio
    async def test_apply_overwrites_with_waiting_room(self, setup_bot_and_channel):
        """Test permissions when waiting room exists."""
        bot, channel, guild = setup_bot_and_channel

        waiting_room = MockVoiceChannel(2222222222, guild, "Waiting Room")
        guild._channels[waiting_room.id] = waiting_room
        bot.waiting_room = MagicMock(return_value=waiting_room)

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        # Main channel should not be visible to @everyone when waiting room exists
        everyone_overwrite = overwrites[guild.default_role]
        assert everyone_overwrite.view_channel is False
        # connect = not locked = True (when unlocked)
        assert everyone_overwrite.connect is True

    @pytest.mark.asyncio
    async def test_apply_overwrites_owner_permissions(self, setup_bot_and_channel):
        """Test that owner gets full permissions."""
        bot, channel, guild = setup_bot_and_channel

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        # Owner should be in overwrites
        owner_target = _member_target(5555555555)
        assert owner_target in overwrites
        owner_overwrite = overwrites[owner_target]
        assert owner_overwrite.view_channel is True
        assert owner_overwrite.connect is True
        assert owner_overwrite.move_members is True
        assert owner_overwrite.send_messages is True

    @pytest.mark.asyncio
    async def test_apply_overwrites_whitelist_permissions(self, setup_bot_and_channel):
        """Test that whitelisted users get connect permissions."""
        bot, channel, guild = setup_bot_and_channel
        bot.store.temp_info = MagicMock(return_value=_make_default_info(
            whitelist=[7777777777, 8888888888],
        ))

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        for user_id in [7777777777, 8888888888]:
            target = _member_target(user_id)
            assert target in overwrites
            overwrite = overwrites[target]
            assert overwrite.view_channel is True
            assert overwrite.connect is True
            assert overwrite.send_messages is True

    @pytest.mark.asyncio
    async def test_apply_overwrites_blacklist_permissions(self, setup_bot_and_channel):
        """Test that blacklisted users cannot connect."""
        bot, channel, guild = setup_bot_and_channel
        bot.store.temp_info = MagicMock(return_value=_make_default_info(
            blacklist=[9999999999],
        ))

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        target = _member_target(9999999999)
        assert target in overwrites
        overwrite = overwrites[target]
        assert overwrite.view_channel is True
        assert overwrite.connect is False
        assert overwrite.send_messages is False

    @pytest.mark.asyncio
    async def test_apply_overwrites_chat_mode_whitelist(self, setup_bot_and_channel):
        """Test chat_mode=whitelist restricts send_messages for non-whitelisted."""
        bot, channel, guild = setup_bot_and_channel
        bot.store.temp_info = MagicMock(return_value=_make_default_info(
            whitelist=[7777777777],
            chat_mode="whitelist",
        ))

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        # Whitelisted user can send messages
        wl_target = _member_target(7777777777)
        wl_overwrite = overwrites[wl_target]
        assert wl_overwrite.send_messages is True

        # @everyone cannot send messages in whitelist mode
        everyone_overwrite = overwrites[guild.default_role]
        assert everyone_overwrite.send_messages is False

    @pytest.mark.asyncio
    async def test_apply_overwrites_chat_mode_closed(self, setup_bot_and_channel):
        """Test chat_mode=closed prevents all send_messages."""
        bot, channel, guild = setup_bot_and_channel
        bot.store.temp_info = MagicMock(return_value=_make_default_info(
            whitelist=[7777777777],
            chat_mode="closed",
        ))

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        # Even whitelisted users cannot send in closed mode
        wl_target = _member_target(7777777777)
        wl_overwrite = overwrites[wl_target]
        assert wl_overwrite.send_messages is False

        # @everyone cannot send
        everyone_overwrite = overwrites[guild.default_role]
        assert everyone_overwrite.send_messages is False

    @pytest.mark.asyncio
    async def test_apply_overwrites_owner_not_in_whitelist_blacklist(self, setup_bot_and_channel):
        """Test that owner is removed from whitelist/blacklist."""
        bot, channel, guild = setup_bot_and_channel
        bot.store.temp_info = MagicMock(return_value=_make_default_info(
            whitelist=[5555555555, 7777777777],  # Owner in whitelist
            blacklist=[5555555555],  # Owner in blacklist (should be removed)
        ))

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        # Owner should have owner permissions, not whitelist/blacklist
        owner_target = _member_target(5555555555)
        assert owner_target in overwrites
        owner_overwrite = overwrites[owner_target]
        assert owner_overwrite.move_members is True  # Owner permission

        # Other whitelisted user should still have whitelist permissions
        wl_target = _member_target(7777777777)
        assert wl_target in overwrites


class TestLockedUnlockedWaitingRoomStates:
    """Tests for locked/unlocked/waiting_room state combinations."""

    @pytest.fixture
    def setup_bot_and_channel(self):
        """Set up a bot with a mock channel and guild."""
        guild = MockGuild(1234567890)
        channel = MockVoiceChannel(1111111111, guild, "Test Channel")
        guild._channels[channel.id] = channel

        bot = create_test_bot()
        return bot, channel, guild

    @pytest.mark.asyncio
    async def test_unlocked_no_waiting_room(self, setup_bot_and_channel):
        """Test unlocked channel without waiting room: @everyone can connect."""
        bot, channel, guild = setup_bot_and_channel
        bot.is_locked = MagicMock(return_value=False)
        bot.waiting_room = MagicMock(return_value=None)

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        everyone = overwrites[guild.default_role]
        assert everyone.connect is True
        assert everyone.view_channel is True

    @pytest.mark.asyncio
    async def test_locked_no_waiting_room(self, setup_bot_and_channel):
        """Test locked channel without waiting room: @everyone cannot connect or see."""
        bot, channel, guild = setup_bot_and_channel
        bot.is_locked = MagicMock(return_value=True)
        bot.waiting_room = MagicMock(return_value=None)

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        everyone = overwrites[guild.default_role]
        assert everyone.connect is False
        assert everyone.view_channel is False  # Locked = not visible

    @pytest.mark.asyncio
    async def test_unlocked_with_waiting_room(self, setup_bot_and_channel):
        """Test unlocked channel with waiting room: @everyone cannot see main channel but can connect."""
        bot, channel, guild = setup_bot_and_channel
        bot.is_locked = MagicMock(return_value=False)

        waiting = MockVoiceChannel(2222222222, guild, "Waiting Room")
        guild._channels[waiting.id] = waiting
        bot.waiting_room = MagicMock(return_value=waiting)

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        everyone = overwrites[guild.default_role]
        assert everyone.view_channel is False  # Hidden when waiting room exists
        # connect = not locked = True (when unlocked)
        assert everyone.connect is True

    @pytest.mark.asyncio
    async def test_locked_with_waiting_room(self, setup_bot_and_channel):
        """Test locked channel with waiting room: both locked."""
        bot, channel, guild = setup_bot_and_channel
        bot.is_locked = MagicMock(return_value=True)

        waiting = MockVoiceChannel(2222222222, guild, "Waiting Room")
        guild._channels[waiting.id] = waiting
        bot.waiting_room = MagicMock(return_value=waiting)

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        everyone = overwrites[guild.default_role]
        assert everyone.view_channel is False
        assert everyone.connect is False


class TestWhitelistBlacklistChatModeCombinations:
    """Tests for whitelist/blacklist/chat_mode combinations."""

    @pytest.fixture
    def setup_bot_and_channel(self):
        guild = MockGuild(1234567890)
        channel = MockVoiceChannel(1111111111, guild, "Test Channel")
        guild._channels[channel.id] = channel

        bot = create_test_bot()
        return bot, channel, guild

    @pytest.mark.asyncio
    async def test_open_mode_everyone_can_speak(self, setup_bot_and_channel):
        """Test chat_mode=open: everyone can send messages."""
        bot, channel, guild = setup_bot_and_channel
        bot.store.temp_info = MagicMock(return_value=_make_default_info(chat_mode="open"))

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        everyone = overwrites[guild.default_role]
        assert everyone.send_messages is True

    @pytest.mark.asyncio
    async def test_whitelist_mode_only_whitelist_can_speak(self, setup_bot_and_channel):
        """Test chat_mode=whitelist: only whitelist can send messages."""
        bot, channel, guild = setup_bot_and_channel
        bot.store.temp_info = MagicMock(return_value=_make_default_info(
            chat_mode="whitelist",
            whitelist=[7777777777],
        ))

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        everyone = overwrites[guild.default_role]
        assert everyone.send_messages is False

        wl_target = _member_target(7777777777)
        wl_overwrite = overwrites[wl_target]
        assert wl_overwrite.send_messages is True

    @pytest.mark.asyncio
    async def test_closed_mode_nobody_can_speak(self, setup_bot_and_channel):
        """Test chat_mode=closed: nobody except owner can send messages."""
        bot, channel, guild = setup_bot_and_channel
        bot.store.temp_info = MagicMock(return_value=_make_default_info(
            chat_mode="closed",
            whitelist=[7777777777],
        ))

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        everyone = overwrites[guild.default_role]
        assert everyone.send_messages is False

        wl_target = _member_target(7777777777)
        wl_overwrite = overwrites[wl_target]
        assert wl_overwrite.send_messages is False

        # Owner can still speak
        owner_target = _member_target(5555555555)
        owner_overwrite = overwrites[owner_target]
        assert owner_overwrite.send_messages is True

    @pytest.mark.asyncio
    async def test_blacklist_overrides_whitelist(self, setup_bot_and_channel):
        """Test that blacklist takes priority over whitelist."""
        bot, channel, guild = setup_bot_and_channel
        bot.store.temp_info = MagicMock(return_value=_make_default_info(
            whitelist=[7777777777],
            blacklist=[7777777777],  # Same user in both
        ))

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        target = _member_target(7777777777)
        # Should have blacklist permissions (cannot connect)
        overwrite = overwrites[target]
        assert overwrite.connect is False
        assert overwrite.send_messages is False

    @pytest.mark.asyncio
    async def test_whitelist_and_blacklist_both_present(self, setup_bot_and_channel):
        """Test channel with both whitelist and blacklist users."""
        bot, channel, guild = setup_bot_and_channel
        bot.store.temp_info = MagicMock(return_value=_make_default_info(
            whitelist=[7777777777, 8888888888],
            blacklist=[9999999999],
        ))

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        # Whitelisted users
        for uid in [7777777777, 8888888888]:
            target = _member_target(uid)
            assert target in overwrites
            assert overwrites[target].connect is True

        # Blacklisted user
        bl_target = _member_target(9999999999)
        assert bl_target in overwrites
        assert overwrites[bl_target].connect is False

    @pytest.mark.asyncio
    async def test_locked_with_whitelist(self, setup_bot_and_channel):
        """Test locked channel with whitelist: whitelist can still connect."""
        bot, channel, guild = setup_bot_and_channel
        bot.is_locked = MagicMock(return_value=True)
        bot.store.temp_info = MagicMock(return_value=_make_default_info(
            whitelist=[7777777777],
        ))

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        # @everyone cannot connect
        everyone = overwrites[guild.default_role]
        assert everyone.connect is False

        # Whitelisted user can connect
        wl_target = _member_target(7777777777)
        assert overwrites[wl_target].connect is True


class TestOwnerBotPermissions:
    """Tests for owner and bot minimal permission sets."""

    @pytest.fixture
    def setup_bot_and_channel(self):
        guild = MockGuild(1234567890)
        channel = MockVoiceChannel(1111111111, guild, "Test Channel")
        guild._channels[channel.id] = channel

        bot = create_test_bot()
        return bot, channel, guild

    @pytest.mark.asyncio
    async def test_bot_has_minimal_permissions(self, setup_bot_and_channel):
        """Test that bot gets the minimal required permissions."""
        bot, channel, guild = setup_bot_and_channel
        bot.store.temp_info = MagicMock(return_value=_make_default_info())

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        bot_overwrite = overwrites[guild.me]
        # Bot needs these to manage the channel
        assert bot_overwrite.view_channel is True
        assert bot_overwrite.connect is True
        assert bot_overwrite.move_members is True
        assert bot_overwrite.send_messages is True
        assert bot_overwrite.embed_links is True
        assert bot_overwrite.read_message_history is True
        # Bot should NOT need manage_channels or manage_roles in overwrites
        # (those are guild-level permissions)

    @pytest.mark.asyncio
    async def test_owner_has_minimal_permissions(self, setup_bot_and_channel):
        """Test that owner gets the minimal required permissions."""
        bot, channel, guild = setup_bot_and_channel
        bot.store.temp_info = MagicMock(return_value=_make_default_info())

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        owner_target = _member_target(5555555555)
        owner_overwrite = overwrites[owner_target]
        # Owner needs these to manage their channel
        assert owner_overwrite.view_channel is True
        assert owner_overwrite.connect is True
        assert owner_overwrite.move_members is True
        assert owner_overwrite.send_messages is True
        assert owner_overwrite.read_message_history is True
        # Owner should NOT have manage_channels or manage_roles

    @pytest.mark.asyncio
    async def test_owner_can_always_connect_even_when_locked(self, setup_bot_and_channel):
        """Test that owner can connect even when channel is locked."""
        bot, channel, guild = setup_bot_and_channel
        bot.is_locked = MagicMock(return_value=True)
        bot.store.temp_info = MagicMock(return_value=_make_default_info())

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        owner_target = _member_target(5555555555)
        owner_overwrite = overwrites[owner_target]
        assert owner_overwrite.connect is True
        assert owner_overwrite.view_channel is True

    @pytest.mark.asyncio
    async def test_bot_can_always_connect_even_when_locked(self, setup_bot_and_channel):
        """Test that bot can connect even when channel is locked."""
        bot, channel, guild = setup_bot_and_channel
        bot.is_locked = MagicMock(return_value=True)
        bot.store.temp_info = MagicMock(return_value=_make_default_info())

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        bot_overwrite = overwrites[guild.me]
        assert bot_overwrite.connect is True
        assert bot_overwrite.view_channel is True

    @pytest.mark.asyncio
    async def test_waiting_room_bot_permissions(self, setup_bot_and_channel):
        """Test that bot gets proper permissions in waiting room."""
        bot, channel, guild = setup_bot_and_channel

        waiting = MockVoiceChannel(2222222222, guild, "Waiting Room")
        guild._channels[waiting.id] = waiting
        bot.waiting_room = MagicMock(return_value=waiting)
        bot.store.temp_info = MagicMock(return_value=_make_default_info())

        # Call the internal method which also handles waiting room
        await TemporalVoiceBot._apply_overwrites_internal(bot, channel)

        waiting_overwrites = waiting._edited_overwrites
        assert waiting_overwrites is not None
        bot_overwrite = waiting_overwrites[guild.me]
        assert bot_overwrite.view_channel is True
        assert bot_overwrite.connect is True
        assert bot_overwrite.move_members is True


class TestPermissionEdgeCases:
    """Tests for edge cases in permission logic."""

    @pytest.fixture
    def setup_bot_and_channel(self):
        guild = MockGuild(1234567890)
        channel = MockVoiceChannel(1111111111, guild, "Test Channel")
        guild._channels[channel.id] = channel

        bot = create_test_bot()
        return bot, channel, guild

    @pytest.mark.asyncio
    async def test_no_guild_me_returns_early(self, setup_bot_and_channel):
        """Test that apply_overwrites returns early if guild.me is None."""
        bot, channel, guild = setup_bot_and_channel
        bot.store.temp_info = MagicMock(return_value=_make_default_info())
        guild.me = None

        await bot._apply_overwrites_internal(channel)
        # Should not crash, just return early
        assert channel._edited_overwrites is None

    @pytest.mark.asyncio
    async def test_no_temp_info_returns_early(self, setup_bot_and_channel):
        """Test that apply_overwrites returns early if temp_info is None."""
        bot, channel, guild = setup_bot_and_channel
        bot.store.temp_info = MagicMock(return_value=None)

        await bot._apply_overwrites_internal(channel)
        # Should not crash, just return early
        assert channel._edited_overwrites is None

    @pytest.mark.asyncio
    async def test_existing_overwrites_preserved_for_unmanaged(self, setup_bot_and_channel):
        """Test that overwrites for unmanaged users are preserved."""
        bot, channel, guild = setup_bot_and_channel
        # Pre-existing overwrite for a random user
        random_user = _member_target(1111111111)
        channel.overwrites[random_user] = discord.PermissionOverwrite(view_channel=True)

        bot.store.temp_info = MagicMock(return_value=_make_default_info())

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        # Random user's overwrite should be preserved
        assert random_user in overwrites

    @pytest.mark.asyncio
    async def test_managed_user_overwrites_replaced(self, setup_bot_and_channel):
        """Test that overwrites for managed users (owner/wl/bl) are replaced."""
        bot, channel, guild = setup_bot_and_channel
        # Pre-existing overwrite for a whitelisted user
        wl_user = _member_target(7777777777)
        channel.overwrites[wl_user] = discord.PermissionOverwrite(view_channel=False, connect=False)

        bot.store.temp_info = MagicMock(return_value=_make_default_info(
            whitelist=[7777777777],
        ))

        await bot._apply_overwrites_internal(channel)

        overwrites = channel._edited_overwrites
        # Whitelisted user should have new permissions (connect=True)
        assert overwrites[wl_user].connect is True
        assert overwrites[wl_user].view_channel is True


class TestIsLocked:
    """Tests for is_locked method."""

    @pytest.mark.asyncio
    async def test_is_locked_returns_stored_value(self):
        """Test is_locked returns the stored locked value."""
        bot = MagicMock()
        bot.store = MagicMock()

        channel = MagicMock(spec=discord.VoiceChannel)
        channel.guild = MagicMock(spec=discord.Guild)
        channel.guild.default_role = MagicMock(spec=discord.Role)

        # Mock overwrite to return connect=None (not explicitly set)
        overwrite = MagicMock()
        overwrite.connect = None
        channel.overwrites_for = MagicMock(return_value=overwrite)

        bot.store.temp_info = MagicMock(return_value={"locked": True})
        assert TemporalVoiceBot.is_locked(bot, channel) is True

        bot.store.temp_info = MagicMock(return_value={"locked": False})
        assert TemporalVoiceBot.is_locked(bot, channel) is False

    @pytest.mark.asyncio
    async def test_is_locked_fallback_to_overwrite(self):
        """Test is_locked falls back to channel overwrite when stored value missing."""
        bot = MagicMock()
        bot.store = MagicMock()

        channel = MagicMock(spec=discord.VoiceChannel)
        channel.guild = MagicMock(spec=discord.Guild)
        channel.guild.default_role = MagicMock(spec=discord.Role)

        # No stored locked value, check overwrite
        overwrite = MagicMock()
        overwrite.connect = False
        channel.overwrites_for = MagicMock(return_value=overwrite)

        bot.store.temp_info = MagicMock(return_value={})  # No 'locked' key
        assert TemporalVoiceBot.is_locked(bot, channel) is True

        overwrite.connect = True
        assert TemporalVoiceBot.is_locked(bot, channel) is False

    @pytest.mark.asyncio
    async def test_is_locked_no_info_returns_false(self):
        """Test is_locked returns False when no temp info."""
        bot = MagicMock()
        bot.store = MagicMock()

        channel = MagicMock(spec=discord.VoiceChannel)
        bot.store.temp_info = MagicMock(return_value=None)

        assert TemporalVoiceBot.is_locked(bot, channel) is False


class TestCanManage:
    """Tests for can_manage static method."""

    @pytest.mark.asyncio
    async def test_canManage_owner_returns_true(self):
        """Test that owner can manage."""
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user = MagicMock(spec=discord.Member)
        interaction.user.id = 5555555555

        info = {"owner_id": 5555555555}
        assert TemporalVoiceBot.can_manage(interaction, info) is True

    @pytest.mark.asyncio
    async def test_canManage_admin_returns_true(self):
        """Test that admin with manage_channels can manage."""
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user = MagicMock(spec=discord.Member)
        interaction.user.id = 9999999999
        interaction.user.guild_permissions = MagicMock(spec=discord.Permissions)
        interaction.user.guild_permissions.manage_channels = True

        info = {"owner_id": 5555555555}
        assert TemporalVoiceBot.can_manage(interaction, info) is True

    @pytest.mark.asyncio
    async def test_canManage_non_owner_no_perms_returns_false(self):
        """Test that non-owner without perms cannot manage."""
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user = MagicMock(spec=discord.Member)
        interaction.user.id = 9999999999
        interaction.user.guild_permissions = MagicMock(spec=discord.Permissions)
        interaction.user.guild_permissions.manage_channels = False

        info = {"owner_id": 5555555555}
        assert TemporalVoiceBot.can_manage(interaction, info) is False

    @pytest.mark.asyncio
    async def test_canManage_no_guild_permissions_returns_false(self):
        """Test that user without guild_permissions cannot manage."""
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user = MagicMock(spec=discord.User)  # Not a Member
        interaction.user.id = 9999999999
        # No guild_permissions attribute

        info = {"owner_id": 5555555555}
        assert TemporalVoiceBot.can_manage(interaction, info) is False