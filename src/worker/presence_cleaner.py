"""在线状态清理线程：每 30 秒扫描一次，把 10 分钟无活动的用户判为离线。"""
import logging
import threading

from src.service.presence_service import PresenceService

logger = logging.getLogger(__name__)


class PresenceCleaner:
    """周期清理 Redis 易失在线状态，避免异常断线用户长期残留。"""

    def __init__(self, presence: PresenceService, interval: int = 30) -> None:
        self._presence = presence
        self._interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="presence-cleaner", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                removed = self._presence.cleanup()
                if removed:
                    logger.info("在线清理：移除 %d 个超时用户", removed)
            except Exception:
                logger.exception("在线状态清理失败")
            self._stop.wait(self._interval)
