"""账号补偿线程：MySQL 从故障中恢复后，补写降级期间只在 Redis 完成登录的昵称。

Redis 是可重建的加速层，但“昵称已占用”是用户可见事实；如果登录时 MySQL 不可用，
昵称会进入 chat:pending:accounts，本线程周期重试，直到账号表补齐，保证两库最终一致。
"""
import logging
import threading

from src.service.auth_service import AuthService

logger = logging.getLogger(__name__)


class AccountRepairWorker:
    """低频重试权威库补写，让降级期间的登录结果最终一致。"""

    def __init__(self, auth: AuthService, interval: int = 5) -> None:
        self._auth = auth
        self._interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="account-repair", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def _run(self) -> None:
        # 启动时先做一次全量核对，之后只处理待补写集合，避免周期性全表扫描
        try:
            self._auth.ensure_claimed_accounts()
        except Exception:
            logger.exception("启动账号核对失败")
        while not self._stop.is_set():
            try:
                repaired = self._auth.repair_pending_accounts()
                if repaired:
                    logger.info("账号补偿完成：%d 条", repaired)
            except Exception:
                logger.exception("账号补偿失败")
            self._stop.wait(self._interval)
