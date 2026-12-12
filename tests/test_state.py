"""Unit tests for StateStore."""

from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path

import pytest
import pytest_asyncio

from state import StateStore


class TestStateStoreCRUD:
    """Test CRUD operations for StateStore."""

    @pytest_asyncio.fixture
    async def store(self) -> StateStore:
        """Create a StateStore with a temporary file."""
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            temp_path = Path(f.name)
        store = StateStore(temp_path)
        yield store
        temp_path.unlink(missing_ok=True)

    @pytest.mark.asyncio
    async def test_add_temp(self, store: StateStore) -> None:
        """Test adding a temporary channel."""
        await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)

        info = store.temp_info(1111111111)
        assert info is not None
        assert info["owner_id"] == 5555555555
        assert info["guild_id"] == 1234567890
        assert info["whitelist"] == []
        assert info["blacklist"] == []
        assert info["locked"] is True
        assert info["chat_mode"] == "open"
        assert info["claim_allowed"] is False
        assert info["waiting_room_id"] is None
        assert info["region"] is None
        assert info["panel_message_id"] is None

    @pytest.mark.asyncio
    async def test_update_temp(self, store: StateStore) -> None:
        """Test updating a temporary channel."""
        await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)

        await store.update_temp(
            1111111111,
            whitelist=[7777777777, 8888888888],
            blacklist=[9999999999],
            locked=False,
            chat_mode="whitelist",
            claim_allowed=True,
            waiting_room_id=2222222222,
            region="us-east",
            panel_message_id=3333333333,
        )

        info = store.temp_info(1111111111)
        assert info is not None
        assert info["whitelist"] == [7777777777, 8888888888]
        assert info["blacklist"] == [9999999999]
        assert info["locked"] is False
        assert info["chat_mode"] == "whitelist"
        assert info["claim_allowed"] is True
        assert info["waiting_room_id"] == 2222222222
        assert info["region"] == "us-east"
        assert info["panel_message_id"] == 3333333333

    @pytest.mark.asyncio
    async def test_remove_temp(self, store: StateStore) -> None:
        """Test removing a temporary channel."""
        await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)
        assert store.temp_info(1111111111) is not None

        await store.remove_temp(1111111111)
        assert store.temp_info(1111111111) is None

    @pytest.mark.asyncio
    async def test_temp_info_nonexistent(self, store: StateStore) -> None:
        """Test temp_info returns None for nonexistent channel."""
        assert store.temp_info(9999999999) is None

    @pytest.mark.asyncio
    async def test_update_nonexistent_channel(self, store: StateStore) -> None:
        """Test update_temp does nothing for nonexistent channel."""
        # Should not raise
        await store.update_temp(9999999999, locked=False, chat_mode="closed")


class TestStateStoreAllowlist:
    """Test allowlist validation in update_temp."""

    @pytest_asyncio.fixture
    async def store(self) -> StateStore:
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            temp_path = Path(f.name)
        store = StateStore(temp_path)
        yield store
        temp_path.unlink(missing_ok=True)

    @pytest.mark.asyncio
    async def test_invalid_key_rejected(self, store: StateStore) -> None:
        """Test that invalid keys are ignored."""
        await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)

        await store.update_temp(1111111111, invalid_key="value", another_bad_key=123)

        info = store.temp_info(1111111111)
        assert "invalid_key" not in info
        assert "another_bad_key" not in info

    @pytest.mark.asyncio
    async def test_whitelist_type_enforced(self, store: StateStore) -> None:
        """Test that whitelist must be a list."""
        await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)

        # String instead of list - should be ignored
        await store.update_temp(1111111111, whitelist="not a list")
        info = store.temp_info(1111111111)
        assert info["whitelist"] == []

        # Valid list
        await store.update_temp(1111111111, whitelist=[111, 222])
        info = store.temp_info(1111111111)
        assert info["whitelist"] == [111, 222]

    @pytest.mark.asyncio
    async def test_blacklist_type_enforced(self, store: StateStore) -> None:
        """Test that blacklist must be a list."""
        await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)

        await store.update_temp(1111111111, blacklist="not a list")
        info = store.temp_info(1111111111)
        assert info["blacklist"] == []

        await store.update_temp(1111111111, blacklist=[333, 444])
        info = store.temp_info(1111111111)
        assert info["blacklist"] == [333, 444]

    @pytest.mark.asyncio
    async def test_locked_type_enforced(self, store: StateStore) -> None:
        """Test that locked must be a boolean."""
        await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)

        await store.update_temp(1111111111, locked="true")
        info = store.temp_info(1111111111)
        assert info["locked"] is True  # default unchanged

        await store.update_temp(1111111111, locked=False)
        info = store.temp_info(1111111111)
        assert info["locked"] is False

    @pytest.mark.asyncio
    async def test_claim_allowed_type_enforced(self, store: StateStore) -> None:
        """Test that claim_allowed must be a boolean."""
        await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)

        await store.update_temp(1111111111, claim_allowed="yes")
        info = store.temp_info(1111111111)
        assert info["claim_allowed"] is False

        await store.update_temp(1111111111, claim_allowed=True)
        info = store.temp_info(1111111111)
        assert info["claim_allowed"] is True

    @pytest.mark.asyncio
    async def test_chat_mode_type_enforced(self, store: StateStore) -> None:
        """Test that chat_mode must be string or None."""
        await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)

        await store.update_temp(1111111111, chat_mode=123)
        info = store.temp_info(1111111111)
        assert info["chat_mode"] == "open"

        await store.update_temp(1111111111, chat_mode="closed")
        info = store.temp_info(1111111111)
        assert info["chat_mode"] == "closed"

        await store.update_temp(1111111111, chat_mode=None)
        info = store.temp_info(1111111111)
        assert info["chat_mode"] is None

    @pytest.mark.asyncio
    async def test_region_type_enforced(self, store: StateStore) -> None:
        """Test that region must be string or None."""
        await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)

        await store.update_temp(1111111111, region=123)
        info = store.temp_info(1111111111)
        assert info["region"] is None

        await store.update_temp(1111111111, region="eu-west")
        info = store.temp_info(1111111111)
        assert info["region"] == "eu-west"

    @pytest.mark.asyncio
    async def test_waiting_room_id_type_enforced(self, store: StateStore) -> None:
        """Test that waiting_room_id must be int or None."""
        await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)

        await store.update_temp(1111111111, waiting_room_id="not int")
        info = store.temp_info(1111111111)
        assert info["waiting_room_id"] is None

        await store.update_temp(1111111111, waiting_room_id=2222222222)
        info = store.temp_info(1111111111)
        assert info["waiting_room_id"] == 2222222222

        await store.update_temp(1111111111, waiting_room_id=None)
        info = store.temp_info(1111111111)
        assert info["waiting_room_id"] is None

    @pytest.mark.asyncio
    async def test_panel_message_id_type_enforced(self, store: StateStore) -> None:
        """Test that panel_message_id must be int or None."""
        await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)

        await store.update_temp(1111111111, panel_message_id="not int")
        info = store.temp_info(1111111111)
        assert info["panel_message_id"] is None

        await store.update_temp(1111111111, panel_message_id=3333333333)
        info = store.temp_info(1111111111)
        assert info["panel_message_id"] == 3333333333


class TestStateStoreSchemaNormalization:
    """Test schema normalization (keys as strings)."""

    @pytest_asyncio.fixture
    async def store(self) -> StateStore:
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            temp_path = Path(f.name)
        store = StateStore(temp_path)
        yield store
        temp_path.unlink(missing_ok=True)

    @pytest.mark.asyncio
    async def test_keys_stored_as_strings(self, store: StateStore) -> None:
        """Test that channel IDs are stored as string keys."""
        await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)

        # Check internal data structure
        assert "1111111111" in store.data["temp_channels"]
        assert 1111111111 not in store.data["temp_channels"]

    @pytest.mark.asyncio
    async def test_guild_config_keys_as_strings(self, store: StateStore) -> None:
        """Test that guild config keys are stored as strings."""
        await store.set_guild_config(1234567890, hub_channel_id=1111111111, template="test")

        assert "1234567890" in store.data["guilds"]
        assert 1234567890 not in store.data["guilds"]

    @pytest.mark.asyncio
    async def test_load_normalizes_existing_data(self, store: StateStore) -> None:
        """Test that loading normalizes integer keys to strings."""
        # Manually write data with integer keys
        test_data = {
            "guilds": {1234567890: {"hub_channel_id": 1111111111}},
            "temp_channels": {1111111111: {"owner_id": 5555555555, "guild_id": 1234567890}},
        }
        with store.path.open("w", encoding="utf-8") as f:
            json.dump(test_data, f)

        # Create new store instance to trigger load
        new_store = StateStore(store.path)

        assert "1234567890" in new_store.data["guilds"]
        assert "1111111111" in new_store.data["temp_channels"]
        assert 1234567890 not in new_store.data["guilds"]
        assert 1111111111 not in new_store.data["temp_channels"]


class TestStateStorePersistence:
    """Test persistence across instances."""

    @pytest.mark.asyncio
    async def test_save_and_load(self) -> None:
        """Test that data persists across store instances."""
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            temp_path = Path(f.name)

        try:
            store1 = StateStore(temp_path)
            await store1.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)
            await store1.set_guild_config(1234567890, hub_channel_id=1111111111, template="🔊 {usuario}")
            await store1.update_temp(1111111111, locked=False, whitelist=[7777777777])

            # Create new instance
            store2 = StateStore(temp_path)

            info = store2.temp_info(1111111111)
            assert info is not None
            assert info["owner_id"] == 5555555555
            assert info["locked"] is False
            assert info["whitelist"] == [7777777777]

            config = store2.guild_config(1234567890)
            assert config is not None
            assert config["hub_channel_id"] == 1111111111
            assert config["template"] == "🔊 {usuario}"
        finally:
            temp_path.unlink(missing_ok=True)

    @pytest.mark.asyncio
    async def test_clear_guild_config(self) -> None:
        """Test clearing guild config persists."""
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            temp_path = Path(f.name)

        try:
            store1 = StateStore(temp_path)
            await store1.set_guild_config(1234567890, hub_channel_id=1111111111)
            await store1.clear_guild_config(1234567890)

            store2 = StateStore(temp_path)
            assert store2.guild_config(1234567890) is None
        finally:
            temp_path.unlink(missing_ok=True)

    @pytest.mark.asyncio
    async def test_clear_guild_removes_temp_channels(self) -> None:
        """Test clear_guild removes temp channels for that guild."""
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            temp_path = Path(f.name)

        try:
            store1 = StateStore(temp_path)
            await store1.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)
            await store1.add_temp(channel_id=2222222222, owner_id=5555555555, guild_id=1234567890)
            await store1.add_temp(channel_id=3333333333, owner_id=9999999999, guild_id=9876543210)

            await store1.clear_guild(1234567890)

            store2 = StateStore(temp_path)
            assert store2.temp_info(1111111111) is None
            assert store2.temp_info(2222222222) is None
            assert store2.temp_info(3333333333) is not None  # Different guild
        finally:
            temp_path.unlink(missing_ok=True)


class TestStateStoreConcurrency:
    """Test concurrent writes with asyncio.Lock."""

    @pytest.mark.asyncio
    async def test_concurrent_updates_stress(self) -> None:
        """Stress test with 50 concurrent updates to the same channel."""
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            temp_path = Path(f.name)

        try:
            store = StateStore(temp_path)
            await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)

            async def update_whitelist(user_id: int) -> None:
                for _ in range(10):
                    # Read current whitelist
                    info = store.temp_info(1111111111)
                    current = info.get("whitelist", []) if info else []
                    # Append new user
                    current.append(user_id)
                    # Write back
                    await store.update_temp(1111111111, whitelist=current)
                    # Small yield to increase interleaving
                    await asyncio.sleep(0)

            # Launch 50 concurrent tasks, each adding a unique user
            tasks = [update_whitelist(i) for i in range(50)]
            await asyncio.gather(*tasks)

            # Verify final state - all 50 users should be in whitelist
            info = store.temp_info(1111111111)
            assert info is not None
            whitelist = info.get("whitelist", [])
            # Each task adds its user_id 10 times, but due to race conditions
            # some may be lost. At minimum, all 50 unique IDs should be present.
            unique_ids = set(whitelist)
            assert len(unique_ids) == 50
            assert all(i in unique_ids for i in range(50))

        finally:
            temp_path.unlink(missing_ok=True)

    @pytest.mark.asyncio
    async def test_concurrent_add_remove(self) -> None:
        """Test concurrent add/remove operations."""
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            temp_path = Path(f.name)

        try:
            store = StateStore(temp_path)

            async def add_channel(channel_id: int) -> None:
                await store.add_temp(channel_id=channel_id, owner_id=5555555555, guild_id=1234567890)

            async def remove_channel(channel_id: int) -> None:
                await asyncio.sleep(0.001)  # Let add happen first
                await store.remove_temp(channel_id)

            # Add 20 channels concurrently
            add_tasks = [add_channel(1000000000 + i) for i in range(20)]
            await asyncio.gather(*add_tasks)

            # Verify all added
            for i in range(20):
                assert store.temp_info(1000000000 + i) is not None

            # Remove all concurrently
            remove_tasks = [remove_channel(1000000000 + i) for i in range(20)]
            await asyncio.gather(*remove_tasks)

            # Verify all removed
            for i in range(20):
                assert store.temp_info(1000000000 + i) is None

        finally:
            temp_path.unlink(missing_ok=True)

    @pytest.mark.asyncio
    async def test_concurrent_save_load(self) -> None:
        """Test that concurrent saves don't corrupt data."""
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            temp_path = Path(f.name)

        try:
            store = StateStore(temp_path)
            await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)

            async def update_and_save(key: str, value: int) -> None:
                for _ in range(20):
                    await store.update_temp(1111111111, **{key: value})
                    await asyncio.sleep(0)

            # Update different fields concurrently
            tasks = [
                update_and_save("locked", True),
                update_and_save("locked", False),
                update_and_save("chat_mode", "open"),
                update_and_save("chat_mode", "closed"),
                update_and_save("claim_allowed", True),
                update_and_save("claim_allowed", False),
            ]
            await asyncio.gather(*tasks)

            # Data should be in a valid state (no corruption)
            info = store.temp_info(1111111111)
            assert info is not None
            assert isinstance(info["locked"], bool)
            assert info["chat_mode"] in ("open", "closed", "whitelist", None)
            assert isinstance(info["claim_allowed"], bool)

        finally:
            temp_path.unlink(missing_ok=True)


class TestStateStoreGuildConfig:
    """Test guild configuration methods."""

    @pytest_asyncio.fixture
    async def store(self) -> StateStore:
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            temp_path = Path(f.name)
        store = StateStore(temp_path)
        yield store
        temp_path.unlink(missing_ok=True)

    @pytest.mark.asyncio
    async def test_set_and_get_guild_config(self, store: StateStore) -> None:
        """Test setting and getting guild config."""
        await store.set_guild_config(1234567890, hub_channel_id=1111111111, template="test {usuario}")
        config = store.guild_config(1234567890)
        assert config is not None
        assert config["hub_channel_id"] == 1111111111
        assert config["template"] == "test {usuario}"

    @pytest.mark.asyncio
    async def test_guild_config_none_for_missing(self, store: StateStore) -> None:
        """Test guild_config returns None for unknown guild."""
        assert store.guild_config(9999999999) is None

    @pytest.mark.asyncio
    async def test_temp_ids_for_guild(self, store: StateStore) -> None:
        """Test getting temp channel IDs for a guild."""
        await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)
        await store.add_temp(channel_id=2222222222, owner_id=5555555555, guild_id=1234567890)
        await store.add_temp(channel_id=3333333333, owner_id=9999999999, guild_id=9876543210)

        ids = store.temp_ids_for_guild(1234567890)
        assert set(ids) == {1111111111, 2222222222}

        ids = store.temp_ids_for_guild(9876543210)
        assert ids == [3333333333]

        ids = store.temp_ids_for_guild(1111111111)
        assert ids == []


class TestStateStoreEdgeCases:
    """Test edge cases and error handling."""

    @pytest_asyncio.fixture
    async def store(self) -> StateStore:
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            temp_path = Path(f.name)
        store = StateStore(temp_path)
        yield store
        temp_path.unlink(missing_ok=True)

    @pytest.mark.asyncio
    async def test_update_owner(self, store: StateStore) -> None:
        """Test updating channel owner."""
        await store.add_temp(channel_id=1111111111, owner_id=5555555555, guild_id=1234567890)
        await store.update_owner(1111111111, 9999999999)

        info = store.temp_info(1111111111)
        assert info["owner_id"] == 9999999999

    @pytest.mark.asyncio
    async def test_update_owner_nonexistent(self, store: StateStore) -> None:
        """Test update_owner does nothing for nonexistent channel."""
        await store.update_owner(9999999999, 1234567890)  # Should not raise

    @pytest.mark.asyncio
    async def test_corrupted_json_file(self) -> None:
        """Test handling of corrupted JSON file."""
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            temp_path = Path(f.name)
        try:
            # Write invalid JSON
            with temp_path.open("w") as f:
                f.write("{ invalid json }")

            store = StateStore(temp_path)
            # Should not crash, should start with empty data
            assert store.data == {"guilds": {}, "temp_channels": {}}
        finally:
            temp_path.unlink(missing_ok=True)

    @pytest.mark.asyncio
    async def test_missing_file(self) -> None:
        """Test handling of missing state file."""
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            temp_path = Path(f.name)
        temp_path.unlink()  # Delete the file

        store = StateStore(temp_path)
        assert store.data == {"guilds": {}, "temp_channels": {}}