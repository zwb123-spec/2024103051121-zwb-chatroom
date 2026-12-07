"""归档 Worker：从 Redis 待归档队列批量、幂等地写入 MySQL。

可靠性设计：
- RPOPLPUSH 认领：消息从 pending 原子转移到 processing，进程崩溃不丢认领记录；
- 落库使用 INSERT IGNORE + 唯一幂等键，重复投递被数据库丢弃；
- 只有 executemany 成功后才 LTRIM 从 processing 移除，失败保持原位重试；
- 启动时把 processing 中的残留消息回滚到 pending，实现归档中断后的补写；
- 分布式锁保证 Web 进程与重建/对账脚本不会同时消费同一条消息。
"""
import json
import logging
import threading
import time
import uuid
from contextlib import contextmanager
from typing import List

import redis

from src.config import Settings
from src.infra import keys
from src.repository.message_repo import MessageRepository
from src.service.status_service import StatusService

logger = logging.getLogger(__name__)

_LOCK_KEY = keys.PREFIX + ":lock:archiver"
_RELEASE_LOCK_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
end
return 0
"""


class Archiver:
    def __init__(
        self,
        redis_client: redis.Redis,
        messages: MessageRepository,
        status: StatusService,
        settings: Settings,
    ) -> None:
        self._redis = redis_client
        self._messages = messages
        self._status = status
        self._settings = settings
        self._stop = threading.Event()
        self._thread: threading.Thread = None
        self._lock_token = uuid.uuid4().hex
        self._release_lock = redis_client.register_script(_RELEASE_LOCK_LUA)

    # ---------- 生命周期 ----------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="chat-archiver", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    # ---------- 主循环 ----------
    def _run(self) -> None:
        try:
            with self._locked():
                self._recover()
        except Exception:
            logger.exception("归档启动恢复失败")
        while not self._stop.is_set():
            try:
                archived = self._archive_locked()
                if archived:
                    self._status.mark_mysql_ok()
                else:
                    # 队列为空：短暂休眠后重试，避免空转，也不在等待期间占用归档锁
                    self._stop.wait(0.2)
            except redis.RedisError:
                logger.exception("归档 Worker 访问 Redis 失败，1 秒后重试")
                time.sleep(1)
            except Exception:
                logger.exception("归档失败，消息保留在 processing 队列稍后重试")
                self._status.mark_mysql_down()
                time.sleep(2)

    def _recover(self) -> None:
        """把上次进程遗留的 processing 消息回滚到 pending，避免归档中断丢消息。"""
        while self._redis.rpoplpush(keys.PROCESSING, keys.PENDING) is not None:
            pass

    # ---------- 分布式锁 ----------
    @contextmanager
    def _locked(self, timeout: float = 15.0):
        """用 SET NX EX 抢锁；释放前由 Lua 校验令牌，避免误删其他 Worker 的锁。"""
        deadline = time.time() + timeout
        while True:
            if self._redis.set(_LOCK_KEY, self._lock_token, nx=True, ex=30):
                break
            if time.time() >= deadline:
                raise TimeoutError("归档锁获取超时")
            time.sleep(0.05)
        try:
            yield
        finally:
            try:
                self._release_lock(keys=[_LOCK_KEY], args=[self._lock_token])
            except Exception:
                logger.exception("释放归档锁失败")

    # ---------- 队列操作 ----------
    def _claim_batch(self) -> List[str]:
        """优先处理残留；队列为空时以 RPOPLPUSH 原子认领，再读取本批消息。"""
        if self._redis.llen(keys.PROCESSING) == 0:
            # 非阻塞认领，等待新消息的工作交给主循环的短休眠，避免持锁阻塞
            item = self._redis.rpoplpush(keys.PENDING, keys.PROCESSING)
            if item is None:
                return []
        return self._redis.lrange(keys.PROCESSING, 0, self._settings.archive_batch - 1)

    def _archive_once(self, raw_batch: List[str]) -> int:
        """先幂等落库再确认消费；失败保留 processing，重试由唯一键去重。"""
        messages = [json.loads(item) for item in raw_batch]
        self._messages.insert_batch(messages)
        # 落库成功才确认消费：从 processing 头部移除已处理条数
        self._redis.ltrim(keys.PROCESSING, len(raw_batch), -1)
        logger.info("归档成功：%d 条", len(raw_batch))
        return len(messages)

    def _archive_locked(self) -> int:
        with self._locked():
            batch = self._claim_batch()
            if not batch:
                return 0
            return self._archive_once(batch)

    def flush(self) -> int:
        """同步清空积压，供重建脚本与验收脚本使用；失败直接抛出。"""
        drained = 0
        with self._locked():
            self._recover()
            while True:
                batch = self._claim_batch()
                if not batch:
                    break
                drained += self._archive_once(batch)
        return drained
