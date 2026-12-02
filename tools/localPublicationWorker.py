"""Publication-only lifecycle for the explicit loopback manual test server."""
import asyncio
import logging
from contextlib import asynccontextmanager

from app.worker import run_once

logger = logging.getLogger("local.publication")


def install(application, interval=5):
    if application.state.settings.public_origin != "https://127.0.0.1:8766":
        raise RuntimeError("Local publication worker requires the explicit loopback environment")
    if interval <= 0:
        raise ValueError("Publication poll interval must be positive")
    original_lifespan = application.router.lifespan_context

    async def tick():
        result = await asyncio.to_thread(run_once, application.state.database,
                                        application.state.settings, application.state.providers)
        if result and any(result.values()):
            logger.info("publication_tick published=%s blocked=%s", result["published"], result["blocked"])

    @asynccontextmanager
    async def lifespan(app):
        async with original_lifespan(app) as state:
            # Readiness must not succeed before the publication worker has run.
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
                            logger.exception("publication_tick_failed; retrying on the next poll")

            task = asyncio.create_task(poll(), name="local-publication-worker")
            logger.info("publication_worker_started interval_seconds=%s", interval)
            try:
                yield state
            finally:
                stop.set()
                await task
                logger.info("publication_worker_stopped")

    application.router.lifespan_context = lifespan
