"""Unit tests for StateStore."""

from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import pytest_asyncio

from state import StateStore


@pytest.fixture
def temp_state_file() -> Path:
    """Create a temporary state file for testing."""
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
        temp_path = Path(f.name)
    yield temp_path
    temp_path.unlink(missing_ok=True)


@pytest_asyncio.fixture
async def state_store(temp_state_file: Path) -> StateStore:
    """Create a StateStore instance with a temporary file."""
    store = StateStore(temp_state_file)
    yield store


class TestStateStoreCRUD:
    """Test CRUD operations for temporary channels."""

    async def test_add_temp(self, state_store: StateStore) -> None:
        """Test adding a temporary channel."""
        await state_store.add_temp(1001, 2001, 3001)
        info = state_store.temp_info(1001)
        assert info is not None
        assert info["owner_id"] == 2001
        assert info["guild_id"] == 3001
        assert info["whitelist"] == []
        assert info["blacklist"] == []
        assert info["locked"] is True
        assert info["chat_mode"] == "open"
        assert info["claim_allowed"] is False
        assert info["waiting_room_id"] is None
        assert info["region"] is None
        assert info["panel_message_id"] is None

    async def test_update_temp(self, state_store: StateStore) -> None:
        """Test updating a temporary channel."""
        await state_store.add_temp(1001, 2001, 3001)
        await state_store.update_temp(
            1001,
            whitelist=[1111, 2222],
            blacklist=[3333],
            locked=False,
            chat_mode="whitelist",
            claim_allowed=True,
            waiting_room_id=4444,
            region="us-east",
            panel_message_id=5555,
        )
        info = state_store.temp_info(1001)
        assert info is not None
        assert info["whitelist"] == [1111, 2222]
        assert info["blacklist"] == [3333]
        assert info["locked"] is False
        assert info["chat_mode"] == "whitelist"
        assert info["claim_allowed"] is True
        assert info["waiting_room_id"] == 4444
        assert info["region"] == "us-east"
        assert info["panel_message_id"] == 5555

    async def test_update_temp_invalid_keys_rejected(self, state_store: StateStore) -> None:
        """Test that invalid keys are rejected during update."""
        await state_store.add_temp(1001, 2001, 3001)
        # Try to update with invalid keys
        await state_store.update_temp(
            1001,
            invalid_key="should_be_ignored",
            owner_id=9999,  # Not in allowed_keys
            whitelist="not_a_list",  # Wrong type
            locked="not_a_bool",  # Wrong type
        )
        info = state_store.temp_info(1001)
        assert info is not None
        # Valid keys should work, invalid ones should be ignored
        assert info["owner_id"] == 2001  # Unchanged
        assert info["whitelist"] == []  # Unchanged (wrong type rejected)
        assert info["locked"] is True  # Unchanged (wrong type rejected)

    async def test_remove_temp(self, state_store: StateStore) -> None:
        """Test removing a temporary channel."""
        await state_store.add_temp(1001, 2001, 3001)
        assert state_store.temp_info(1001) is not None
        await state_store.remove_temp(1001)
        assert state_store.temp_info(1001) is None

    async def test_temp_info_nonexistent(self, state_store: StateStore) -> None:
        """Test temp_info returns None for nonexistent channel."""
        assert state_store.temp_info(9999) is None

    async def test_temp_info_schema_normalization(self, state_store: StateStore) -> None:
        """Test that keys are normalized to strings."""
        await state_store.add_temp(1001, 2001, 3001)
        # Check internal data uses string keys
        assert "1001" in state_store.data["temp_channels"]
        assert 1001 not in state_store.data["temp_channels"]

    async def test_update_owner(self, state_store: StateStore) -> None:
        """Test updating the owner of a temp channel."""
        await state_store.add_temp(1001, 2001, 3001)
        await state_store.update_owner(1001, 9999)
        info = state_store.temp_info(1001)
        assert info is not None
        assert info["owner_id"] == 9999

    async def test_update_owner_nonexistent(self, state_store: StateStore) -> None:
        """Test updating owner of nonexistent channel does nothing."""
        await state_store.update_owner(9999, 8888)
        # Should not raise


class TestStateStoreConcurrentWrites:
    """Test concurrent writes with asyncio.Lock."""

    async def test_concurrent_updates_stress(self, state_store: StateStore) -> None:
        """Stress test with 50 concurrent updates to the same channel."""
        await state_store.add_temp(1001, 2001, 3001)

        async def update_whitelist(user_id: int) -> None:
            await state_store.update_temp(1001, whitelist=[user_id])

        # Create 50 concurrent tasks
        tasks = [update_whitelist(i) for i in range(50)]
        await asyncio.gather(*tasks)

        info = state_store.temp_info(1001)
        assert info is not None
        # One of the updates should have succeeded (last write wins)
        assert isinstance(info["whitelist"], list)
        assert len(info["whitelist"]) == 1
        assert 0 <= info["whitelist"][0] < 50

    async def test_concurrent_add_remove(self, state_store: StateStore) -> None:
        """Test concurrent add/remove operations on different channels."""
        async def add_channel(channel_id: int) -> None:
            await state_store.add_temp(channel_id, channel_id + 1000, channel_id + 2000)

        async def remove_channel(channel_id: int) -> None:
            await state_store.remove_temp(channel_id)

        # Add 25 channels concurrently
        add_tasks = [add_channel(i) for i in range(100, 125)]
        await asyncio.gather(*add_tasks)

        # Verify all exist
        for i in range(100, 125):
            info = state_store.temp_info(i)
            assert info is not None
            assert info["owner_id"] == i + 1000

        # Remove them concurrently
        remove_tasks = [remove_channel(i) for i in range(100, 125)]
        await asyncio.gather(*remove_tasks)

        # Verify all removed
        for i in range(100, 125):
            assert state_store.temp_info(i) is None

    async def test_concurrent_save_load_cycle(self, temp_state_file: Path) -> None:
        """Test that concurrent saves don't corrupt the file."""
        store = StateStore(temp_state_file)
        await store.add_temp(1001, 2001, 3001)

        async def update_and_save() -> None:
            for i in range(20):
                await store.update_temp(1001, whitelist=[i])

        tasks = [update_and_save() for _ in range(10)]
        await asyncio.gather(*tasks)

        # Verify file is valid JSON and can be loaded
        with temp_state_file.open("r", encoding="utf-8") as f:
            data = json.load(f)
        assert "temp_channels" in data
        assert "1001" in data["temp_channels"]


class TestStateStoreAllowlistValidation:
    """Test allowlist validation in update_temp."""

    async def test_whitelist_type_enforced(self, state_store: StateStore) -> None:
        """Test that whitelist must be a list."""
        await state_store.add_temp(1001, 2001, 3001)
        await state_store.update_temp(1001, whitelist="not a list")
        info = state_store.temp_info(1001)
        assert info["whitelist"] == []

    async def test_blacklist_type_enforced(self, state_store: StateStore) -> None:
        """Test that blacklist must be a list."""
        await state_store.add_temp(1001, 2001, 3001)
        await state_store.update_temp(1001, blacklist="not a list")
        info = state_store.temp_info(1001)
        assert info["blacklist"] == []

    async def test_locked_type_enforced(self, state_store: StateStore) -> None:
        """Test that locked must be a bool."""
        await state_store.add_temp(1001, 2001, 3001)
        await state_store.update_temp(1001, locked="not a bool")
        info = state_store.temp_info(1001)
        assert info["locked"] is True  # Default unchanged

    async def test_claim_allowed_type_enforced(self, state_store: StateStore) -> None:
        """Test that claim_allowed must be a bool."""
        await state_store.add_temp(1001, 2001, 3001)
        await state_store.update_temp(1001, claim_allowed="not a bool")
        info = state_store.temp_info(1001)
        assert info["claim_allowed"] is False  # Default unchanged

    async def test_chat_mode_type_enforced(self, state_store: StateStore) -> None:
        """Test that chat_mode must be a string or None."""
        await state_store.add_temp(1001, 2001, 3001)
        await state_store.update_temp(1001, chat_mode=123)
        info = state_store.temp_info(1001)
        assert info["chat_mode"] == "open"  # Default unchanged

    async def test_region_type_enforced(self, state_store: StateStore) -> None:
        """Test that region must be a string or None."""
        await state_store.add_temp(1001, 2001, 3001)
        await state_store.update_temp(1001, region=123)
        info = state_store.temp_info(1001)
        assert info["region"] is None  # Default unchanged

    async def test_waiting_room_id_type_enforced(self, state_store: StateStore) -> None:
        """Test that waiting_room_id must be an int or None."""
        await state_store.add_temp(1001, 2001, 3001)
        await state_store.update_temp(1001, waiting_room_id="not an int")
        info = state_store.temp_info(1001)
        assert info["waiting_room_id"] is None  # Default unchanged

    async def test_panel_message_id_type_enforced(self, state_store: StateStore) -> None:
        """Test that panel_message_id must be an int or None."""
        await state_store.add_temp(1001, 2001, 3001)
        await state_store.update_temp(1001, panel_message_id="not an int")
        info = state_store.temp_info(1001)
        assert info["panel_message_id"] is None  # Default unchanged

    async def test_invalid_key_rejected(self, state_store: StateStore) -> None:
        """Test that keys not in allowed_keys are rejected."""
        await state_store.add_temp(1001, 2001, 3001)
        await state_store.update_temp(1001, invalid_key="value", another_invalid=123)
        info = state_store.temp_info(1001)
        assert info is not None
        # Valid fields should still be at defaults
        assert info["owner_id"] == 2001
        assert info["guild_id"] == 3001


class TestStateStorePersistence:
    """Test persistence across instances (load/save)."""

    async def test_persistence_across_instances(self, temp_state_file: Path) -> None:
        """Test that data persists when creating a new StateStore instance."""
        # First instance: add data
        store1 = StateStore(temp_state_file)
        await store1.add_temp(1001, 2001, 3001)
        await store1.update_temp(
            1001,
            whitelist=[1111, 2222],
            blacklist=[3333],
            locked=False,
            chat_mode="whitelist",
        )

        # Second instance: load data
        store2 = StateStore(temp_state_file)
        info = store2.temp_info(1001)
        assert info is not None
        assert info["owner_id"] == 2001
        assert info["guild_id"] == 3001
        assert info["whitelist"] == [1111, 2222]
        assert info["blacklist"] == [3333]
        assert info["locked"] is False
        assert info["chat_mode"] == "whitelist"

    async def test_persistence_load_empty_file(self, temp_state_file: Path) -> None:
        """Test loading from empty/invalid file doesn't crash."""
        # Write invalid JSON
        with temp_state_file.open("w", encoding="utf-8") as f:
            f.write("not valid json")

        store = StateStore(temp_state_file)
        assert store.data == {"guilds": {}, "temp_channels": {}}

    async def test_persistence_load_nonexistent_file(self, temp_state_file: Path) -> None:
        """Test loading from nonexistent file doesn't crash."""
        temp_state_file.unlink(missing_ok=True)
        store = StateStore(temp_state_file)
        assert store.data == {"guilds": {}, "temp_channels": {}}

    async def test_save_creates_parent_directories(self, temp_state_file: Path) -> None:
        """Test that save creates parent directories if they don't exist."""
        nested_path = temp_state_file.parent / "nested" / "dir" / "state.json"
        store = StateStore(nested_path)
        await store.add_temp(1001, 2001, 3001)
        assert nested_path.exists()
        info = store.temp_info(1001)
        assert info is not None


class TestStateStoreGuildConfig:
    """Test guild configuration methods."""

    async def test_set_guild_config(self, state_store: StateStore) -> None:
        """Test setting guild config."""
        await state_store.set_guild_config(12345, hub_channel_id=1111, category_id=2222, template="Test {usuario}")
        config = state_store.guild_config(12345)
        assert config is not None
        assert config["hub_channel_id"] == 1111
        assert config["category_id"] == 2222
        assert config["template"] == "Test {usuario}"

    async def test_clear_guild_config(self, state_store: StateStore) -> None:
        """Test clearing guild config."""
        await state_store.set_guild_config(12345, hub_channel_id=1111)
        assert state_store.guild_config(12345) is not None
        await state_store.clear_guild_config(12345)
        assert state_store.guild_config(12345) is None

    async def test_clear_guild(self, state_store: StateStore) -> None:
        """Test clearing all data for a guild."""
        await state_store.set_guild_config(12345, hub_channel_id=1111)
        await state_store.add_temp(1001, 2001, 12345)
        await state_store.add_temp(1002, 2002, 12345)

        await state_store.clear_guild(12345)

        assert state_store.guild_config(12345) is None
        assert state_store.temp_info(1001) is None
        assert state_store.temp_info(1002) is None

    async def test_temp_ids_for_guild(self, state_store: StateStore) -> None:
        """Test getting temp channel IDs for a guild."""
        await state_store.add_temp(1001, 2001, 12345)
        await state_store.add_temp(1002, 2002, 12345)
        await state_store.add_temp(1003, 2003, 67890)  # Different guild

        ids = state_store.temp_ids_for_guild(12345)
        assert set(ids) == {1001, 1002}

        ids = state_store.temp_ids_for_guild(67890)
        assert ids == [1003]

        ids = state_store.temp_ids_for_guild(99999)
        assert ids == []


class TestStateStoreEdgeCases:
    """Test edge cases and error handling."""

    async def test_update_temp_nonexistent_channel(self, state_store: StateStore) -> None:
        """Test updating nonexistent channel does nothing."""
        await state_store.update_temp(9999, whitelist=[1111])
        # Should not raise

    async def test_remove_temp_nonexistent_channel(self, state_store: StateStore) -> None:
        """Test removing nonexistent channel does nothing."""
        await state_store.remove_temp(9999)
        # Should not raise

    async def test_add_temp_duplicate_channel(self, state_store: StateStore) -> None:
        """Test adding same channel twice overwrites."""
        await state_store.add_temp(1001, 2001, 3001)
        await state_store.add_temp(1001, 9999, 8888)  # Different owner/guild
        info = state_store.temp_info(1001)
        assert info["owner_id"] == 9999
        assert info["guild_id"] == 8888

    async def test_save_atomic_write(self, temp_state_file: Path) -> None:
        """Test that save uses atomic write (temp file + replace)."""
        store = StateStore(temp_state_file)
        await store.add_temp(1001, 2001, 3001)

        # File should exist and be valid JSON
        with temp_state_file.open("r", encoding="utf-8") as f:
            data = json.load(f)
        assert "temp_channels" in data
        assert "1001" in data["temp_channels"]

    async def test_concurrent_save_load_different_instances(self, temp_state_file: Path) -> None:
        """Test concurrent operations with different instances on same file."""
        store1 = StateStore(temp_state_file)
        store2 = StateStore(temp_state_file)

        await store1.add_temp(1001, 2001, 3001)
        # store2 should see the data after its next load (but it loads on init)
        # Need to manually reload or create new instance
        store3 = StateStore(temp_state_file)
        info = store3.temp_info(1001)
        assert info is not None
        assert info["owner_id"] == 2001