"""Explicit loopback weather-only lifecycle; never starts notification delivery."""
import asyncio
import logging
from contextlib import asynccontextmanager
from app.weather_sync import poll_once

logger = logging.getLogger("local.weather")


def install(application, interval=5):
    if application.state.settings.public_origin != "https://127.0.0.1:8766" or interval <= 0:
        raise RuntimeError("Local weather worker requires the explicit loopback environment")
    original = application.router.lifespan_context

    async def tick():
        await asyncio.to_thread(poll_once, application.state.database, application.state.settings, application.state.providers)

    @asynccontextmanager
    async def lifespan(app):
        async with original(app) as state:
            await tick()
            stop = asyncio.Event()

            async def poll():
                while not stop.is_set():
                    try:
                        await asyncio.wait_for(stop.wait(), timeout=interval)
                    except TimeoutError:
                        try:
                            await tick()
                        except Exception:
                            logger.error("weather_tick_failed; credentials and provider response are not logged")
            task = asyncio.create_task(poll(), name="local-weather-worker")
            try:
                yield state
            finally:
                stop.set()
                await task
    application.router.lifespan_context = lifespan
