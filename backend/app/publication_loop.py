"""Keep article appointments running with the API's configured identity and database."""
import asyncio
import logging
import threading
from contextlib import asynccontextmanager

from .worker import run_once

logger = logging.getLogger("fire.publication")
POLL_SECONDS = 5
SHUTDOWN_SECONDS = 5


@asynccontextmanager
async def lifespan(application):
    stop = threading.Event()
    finished = asyncio.Event()
    loop = asyncio.get_running_loop()

    def poll():
        try:
            while not stop.is_set():
                try:
                    # 只处理文章预约，复用 API 的权威身份与数据库；现有租约和版本更新防重。
                    run_once(application.state.database, application.state.settings,
                             application.state.providers, stop_requested=stop.is_set)
                except Exception:
                    logger.error("publication_tick_failed; retrying on the next poll")
                stop.wait(POLL_SECONDS)
        finally:
            try:
                loop.call_soon_threadsafe(finished.set)
            except RuntimeError:
                pass  # 关闭宽限期后事件循环可能已退出；不再触碰应用状态。

    # 不让身份源 I/O 拖住 API 启动，也不使用退出时会等待所有线程的默认执行器。
    thread = threading.Thread(target=poll, name="fire-publication", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        try:
            await asyncio.wait_for(finished.wait(), timeout=SHUTDOWN_SECONDS)
        except TimeoutError:
            # 阻塞适配器返回后，run_once 会先检查停止信号，不能继续发布。
            logger.warning("publication_shutdown_pending; in-flight identity call will not publish")
