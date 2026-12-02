"""Weather loopback lifecycle never starts notification or delivery workers."""
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
import asyncio
import sys
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import localWeatherWorker


def test_loopback_guard_and_first_tick_shutdown(app, monkeypatch):
    with pytest.raises(RuntimeError):
        localWeatherWorker.install(app)
    app.state.settings = replace(app.state.settings, public_origin="https://127.0.0.1:8766")
    with pytest.raises(RuntimeError):
        localWeatherWorker.install(app, interval=0)
    calls = []
    monkeypatch.setattr(localWeatherWorker, "poll_once", lambda *args: calls.append("weather"))
    localWeatherWorker.install(app, interval=0.01)
    async def run():
        async with app.router.lifespan_context(app):
            assert calls == ["weather"]
            await asyncio.sleep(0.04)
        count = len(calls)
        await asyncio.sleep(0.03)
        assert len(calls) == count
    asyncio.run(run())
    assert len(calls) >= 2 and set(calls) == {"weather"}
