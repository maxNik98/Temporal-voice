"""Pytest configuration and fixtures for Temporal-voice tests."""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from typing import AsyncGenerator, Generator
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
import pytest_asyncio

from state import StateStore


# Configure pytest-asyncio
pytest_asyncio.plugin.AutoSubPlugin


@pytest.fixture
def temp_state_file() -> Generator[Path, None, None]:
    """Create a temporary state file for testing."""
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
        temp_path = Path(f.name)
    yield temp_path
    temp_path.unlink(missing_ok=True)


@pytest_asyncio.fixture
async def temp_state_store(temp_state_file: Path) -> AsyncGenerator[StateStore, None]:
    """Create a StateStore instance with a temporary file."""
    store = StateStore(temp_state_file)
    yield store
    # Cleanup not needed as file is deleted by temp_state_file fixture


# Alias for backwards compatibility
@pytest_asyncio.fixture
async def store(temp_state_store: StateStore) -> StateStore:
    """Alias for temp_state_store."""
    return temp_state_store


# Discord mock fixtures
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
    guild.me.guild_permissions = MagicMock(spec=discord.Permissions)
    guild.me.guild_permissions.manage_channels = True
    guild.me.guild_permissions.manage_roles = True
    guild.me.guild_permissions.move_members = True
    guild.me.guild_permissions.view_channel = True
    guild.me.guild_permissions.connect = True
    guild.me.guild_permissions.send_messages = True
    guild.me.guild_permissions.embed_links = True
    guild.me.guild_permissions.read_message_history = True
    guild.get_channel = MagicMock(return_value=None)
    guild.get_member = MagicMock(return_value=None)
    guild.fetch_member = AsyncMock(return_value=None)
    guild.create_voice_channel = AsyncMock()
    guild.create_category = AsyncMock()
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
def mock_member(mock_guild: MagicMock) -> MagicMock:
    """Create a mock Discord Member."""
    member = MagicMock(spec=discord.Member)
    member.id = 5555555555
    member.name = "TestUser"
    member.display_name = "Test User"
    member.bot = False
    member.guild = mock_guild
    member.mention = f"<@{member.id}>"
    member.move_to = AsyncMock()
    member.send = AsyncMock()
    member.guild_permissions = MagicMock(spec=discord.Permissions)
    member.guild_permissions.manage_channels = False
    return member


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
def mock_role(mock_guild: MagicMock) -> MagicMock:
    """Create a mock Discord Role."""
    role = MagicMock(spec=discord.Role)
    role.id = 3333333333
    role.name = "Test Role"
    role.guild = mock_guild
    return role


@pytest.fixture
def mock_user() -> MagicMock:
    """Create a mock Discord User."""
    user = MagicMock(spec=discord.User)
    user.id = 7777777777
    user.name = "TestUser2"
    user.mention = f"<@{user.id}>"
    user.bot = False
    return user


@pytest.fixture
def mock_interaction(mock_guild: MagicMock, mock_channel: MagicMock, mock_member: MagicMock) -> MagicMock:
    """Create a mock Discord Interaction."""
    interaction = MagicMock(spec=discord.Interaction)
    interaction.guild = mock_guild
    interaction.channel = mock_channel
    interaction.user = mock_member
    interaction.response = MagicMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.defer = AsyncMock()
    interaction.response.edit_message = AsyncMock()
    interaction.response.is_done = MagicMock(return_value=False)
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()
    interaction.edit_original_response = AsyncMock()
    interaction.original_response = AsyncMock(return_value=MagicMock())
    interaction.message = MagicMock()
    interaction.message.edit = AsyncMock()
    return interaction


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


# Bot/Channel mock fixtures for permission tests
class MockGuild:
    """Mock Discord Guild for testing without discord.py dependency."""
    def __init__(self, guild_id: int):
        self.id = guild_id
        self.name = "Test Guild"
        self._channels = {}
        self.default_role = type("Role", (), {"id": guild_id, "name": "@everyone"})()
        self.me = type("Member", (), {
            "id": 9876543210,
            "guild_permissions": type("Permissions", (), {
                "manage_channels": True,
                "manage_roles": True,
                "move_members": True,
                "view_channel": True,
                "connect": True,
                "send_messages": True,
                "embed_links": True,
                "read_message_history": True,
            })()
        })()
    
    def get_channel(self, channel_id: int):
        return self._channels.get(channel_id)
    
    def get_member(self, user_id: int):
        return None
    
    async def fetch_member(self, user_id: int):
        return None
    
    async def create_voice_channel(self, **kwargs):
        return None
    
    async def create_category(self, **kwargs):
        return None


class MockVoiceChannel:
    """Mock Discord VoiceChannel for testing."""
    def __init__(self, channel_id: int, guild: MockGuild, name: str):
        self.id = channel_id
        self.name = name
        self.guild = guild
        self.category = None
        self.members = []
        self._overwrites = {}
        self._edited_overwrites = None
        self.user_limit = 0
        self.mention = f"<#{channel_id}>"
        self.jump_url = f"https://discord.com/channels/{guild.id}/{channel_id}"
        self._delete_called = False
    
    @property
    def overwrites(self):
        return self._overwrites
    
    async def edit(self, **kwargs):
        if "overwrites" in kwargs:
            self._edited_overwrites = kwargs["overwrites"]
        if "name" in kwargs:
            self.name = kwargs["name"]
    
    async def set_permissions(self, target, overwrite=None, reason=None):
        self._overwrites[target] = overwrite
    
    async def delete(self, reason=None):
        self._delete_called = True
    
    async def send(self, content):
        pass
    
    async def fetch_message(self, msg_id):
        return None
    
    def permissions_for(self, member):
        return type("Permissions", (), {"manage_channels": True})()


@pytest_asyncio.fixture
async def setup_bot_and_channel():
    """Set up a bot with a mock channel and guild."""
    guild = MockGuild(1234567890)
    channel = MockVoiceChannel(1111111111, guild, "Test Channel")
    guild._channels[channel.id] = channel

    # Create a mock bot with the real _apply_overwrites_internal method
    from unittest.mock import MagicMock
    import asyncio
    from bot import TemporalVoiceBot

    bot = MagicMock()
    bot.store = MagicMock()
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

    # Import the actual method
    bot._apply_overwrites_internal = TemporalVoiceBot._apply_overwrites_internal.__get__(bot, TemporalVoiceBot)

    return bot, channel, guild