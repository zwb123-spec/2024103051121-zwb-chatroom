"""维护能力：Redis 重建与两库对账（差异为 0 才算通过）。"""
import json
from datetime import datetime
from typing import Dict, List

import redis

from src.config import Settings
from src.infra import keys
from src.repository.account_repo import AccountRepository
from src.repository.message_repo import MessageRepository
from src.worker.archiver import Archiver


def _row_to_message(row: Dict) -> Dict:
    sent_at = row["sent_at"]
    return {
        "key": row["idempotency_key"],
        "nickname": row["nickname"],
        "content": row["content"],
        "seq": int(row["seq"]),
        "ts": int(sent_at.timestamp() * 1000),
    }


class MaintenanceService:
    """以 MySQL 权威数据重建 Redis，并用对账报告验证两层是否一致。"""

    def __init__(
        self,
        redis_client: redis.Redis,
        accounts: AccountRepository,
        messages: MessageRepository,
        archiver: Archiver,
        settings: Settings,
    ) -> None:
        self._redis = redis_client
        self._accounts = accounts
        self._messages = messages
        self._archiver = archiver
        self._settings = settings

    def drain_archive(self) -> int:
        """把待归档队列全部同步落库，返回处理条数。恢复/重建前必须先执行。"""
        return self._archiver.flush()

    def rebuild(self) -> Dict:
        """从 MySQL 重建 Redis 的昵称集合、热消息窗口与序号计数器，然后对账。"""
        # 先把降级期间只在 Redis 中登录的昵称补写进权威库，再开始重建
        for nickname in self._redis.smembers(keys.PENDING_ACCOUNTS):
            self._accounts.upsert_login(nickname, datetime.now())
            self._redis.srem(keys.PENDING_ACCOUNTS, nickname)

        archived = self.drain_archive()

        nicknames: List[str] = self._accounts.all_nicknames()
        pipe = self._redis.pipeline(transaction=True)
        pipe.delete(keys.NICKNAMES)
        for start in range(0, len(nicknames), 500):
            batch = nicknames[start : start + 500]
            pipe.sadd(keys.NICKNAMES, *batch)
        pipe.execute()

        rows = self._messages.latest(self._settings.hot_window)
        pipe = self._redis.pipeline(transaction=True)
        pipe.delete(keys.HOT)
        # rows 已是 seq 倒序；RPUSH 后表头为最新一条，与正常写入路径（LPUSH）一致
        for row in rows:
            payload = json.dumps(_row_to_message(row), ensure_ascii=False)
            pipe.rpush(keys.HOT, payload)
        pipe.execute()

        self._redis.set(keys.SEQ, self._messages.max_seq())
        report = self.reconcile()
        report["drained_before_rebuild"] = archived
        report["rebuilt_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return report

    def reconcile(self) -> Dict:
        """输出两库差异清单，不自动修复。"""
        db_nicknames = set(self._accounts.all_nicknames())
        redis_nicknames = set(self._redis.smembers(keys.NICKNAMES))

        raw_hot_messages = self._redis.lrange(keys.HOT, 0, -1)
        hot_messages = [json.loads(item) for item in raw_hot_messages]
        db_rows = self._messages.latest(self._settings.hot_window)

        redis_keys = [message["key"] for message in hot_messages]
        db_keys = [row["idempotency_key"] for row in db_rows]
        redis_key_set = set(redis_keys)
        db_key_set = set(db_keys)

        only_in_db = [key for key in db_keys if key not in redis_key_set]
        only_in_redis = [key for key in redis_keys if key not in db_key_set]
        pending_backlog = int(self._redis.llen(keys.PENDING))
        processing_backlog = int(self._redis.llen(keys.PROCESSING))

        report = {
            "db_nickname_count": len(db_nicknames),
            "redis_nickname_count": len(redis_nicknames),
            "nickname_only_in_db": sorted(db_nicknames - redis_nicknames),
            "nickname_only_in_redis": sorted(redis_nicknames - db_nicknames),
            "db_hot_count": len(db_rows),
            "redis_hot_count": len(hot_messages),
            "message_missing_in_redis": only_in_db,
            "message_extra_in_redis": only_in_redis,
            "order_mismatch": redis_keys != db_keys,
            "pending_backlog": pending_backlog,
            "processing_backlog": processing_backlog,
        }
        report["diff_count"] = (
            len(report["nickname_only_in_db"])
            + len(report["nickname_only_in_redis"])
            + len(only_in_db)
            + len(only_in_redis)
            + pending_backlog
            + processing_backlog
            + (1 if report["order_mismatch"] else 0)
        )
        report["consistent"] = report["diff_count"] == 0
        return report
