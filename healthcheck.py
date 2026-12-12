from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Optional

from aiohttp import web

from state import StateStore


class HealthCheckServer:
    """A simple aiohttp web server providing health and metrics endpoints."""

    def __init__(
        self,
        bot: Optional["TemporalVoiceBot"] = None,
        state_store: Optional[StateStore] = None,
    ) -> None:
        self.bot = bot
        self.store = state_store
        self._start_time = time.monotonic()
        self._app = web.Application()
        self._runner: Optional[web.AppRunner] = None
        self._site: Optional[web.TCPSite] = None
        self._port = int(os.getenv("HEALTHCHECK_PORT", "8080"))

        # Setup routes
        self._app.router.add_get("/health", self._health_handler)
        self._app.router.add_get("/metrics", self._metrics_handler)

    @property
    def port(self) -> int:
        return self._port

    @property
    def uptime_seconds(self) -> float:
        return time.monotonic() - self._start_time

    def _get_rate_limit_usage(self) -> float:
        """Calculate rate limit bucket usage as a ratio 0.0-1.0."""
        if self.bot is None or not hasattr(self.bot, "_rate_limit_bucket"):
            return 0.0
        bucket = self.bot._rate_limit_bucket
        total_requests = sum(len(b) for b in bucket._buckets.values())
        max_possible = bucket.max_requests * len(bucket._buckets) if bucket._buckets else 1
        return min(total_requests / max_possible, 1.0) if max_possible > 0 else 0.0

    def _count_temp_channels(self) -> int:
        """Count total temporary channels across all guilds."""
        if self.bot is None:
            return 0
        total = 0
        for guild in self.bot.guilds:
            total += len(self.bot.store.temp_ids_for_guild(guild.id))
        return total

    def _get_state_file_size(self) -> int:
        """Get state file size in bytes."""
        if self.store is None or not self.store.path.exists():
            return 0
        return self.store.path.stat().st_size

    async def _health_handler(self, request: web.Request) -> web.Response:
        """Health check endpoint returning JSON status."""
        bot_connected = self.bot is not None and self.bot.is_ready()
        guilds = len(self.bot.guilds) if self.bot else 0
        temp_channels = self._count_temp_channels()
        uptime = self.uptime_seconds
        state_file_exists = self.store is not None and self.store.path.exists()
        rate_limit_usage = self._get_rate_limit_usage()

        # Determine overall status
        if not bot_connected:
            status = "unhealthy"
        elif rate_limit_usage > 0.8:
            status = "degraded"
        else:
            status = "healthy"

        return web.json_response({
            "status": status,
            "bot_connected": bot_connected,
            "guilds": guilds,
            "temp_channels": temp_channels,
            "uptime_seconds": int(uptime),
            "state_file_exists": state_file_exists,
            "rate_limit_bucket_usage": round(rate_limit_usage, 2),
        })

    async def _metrics_handler(self, request: web.Request) -> web.Response:
        """Prometheus-format metrics endpoint."""
        bot_connected = self.bot is not None and self.bot.is_ready()
        guilds = len(self.bot.guilds) if self.bot else 0
        temp_channels = self._count_temp_channels()
        uptime = self.uptime_seconds
        state_size = self._get_state_file_size()
        rate_limit_usage = self._get_rate_limit_usage()

        lines = [
            f"bot_uptime_seconds {uptime:.0f}",
            f"bot_guilds {guilds}",
            f"bot_temp_channels {temp_channels}",
            f"bot_state_size_bytes {state_size}",
            f"bot_rate_limit_usage {rate_limit_usage:.2f}",
            f"bot_connected {1 if bot_connected else 0}",
        ]

        return web.Response(
            text="\n".join(lines) + "\n",
            content_type="text/plain; version=0.0.4",
            charset="utf-8",
        )

    async def start(self) -> None:
        """Start the health check server."""
        self._runner = web.AppRunner(self._app)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, "0.0.0.0", self._port)
        await self._site.start()

    async def stop(self) -> None:
        """Stop the health check server."""
        if self._site:
            await self._site.stop()
        if self._runner:
            await self._runner.cleanup()


# Type hint for circular import
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from bot import TemporalVoiceBot