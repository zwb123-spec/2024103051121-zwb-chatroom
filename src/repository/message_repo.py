"""消息表仓储：批量幂等归档 + 游标分页读取。"""
from datetime import datetime
from typing import Dict, List, Optional

from src.infra.mysql_pool import MySQLPool


def _to_datetime(ts_ms: int) -> datetime:
    return datetime.fromtimestamp(ts_ms / 1000.0)


class MessageRepository:
    """封装 messages 权威表；全量历史与 Redis 热窗口重建都以此为准。"""

    def __init__(self, pool: MySQLPool) -> None:
        self._pool = pool

    def insert_batch(self, messages: List[Dict]) -> int:
        """幂等写入：同一 idempotency_key 重复投递会被唯一索引丢弃。

        返回本次实际写入行数（INSERT IGNORE 时重复行不计入 rowcount）。
        """
        if not messages:
            return 0
        archived_at = datetime.now()
        params = [
            (
                m["key"],
                m["nickname"],
                m["content"],
                int(m["seq"]),
                _to_datetime(int(m["ts"])),
                archived_at,
            )
            for m in messages
        ]
        sql = (
            "INSERT IGNORE INTO messages "
            "(idempotency_key, nickname, content, seq, sent_at, archived_at) "
            "VALUES (%s, %s, %s, %s, %s, %s)"
        )
        with self._pool.cursor() as cur:
            cur.executemany(sql, params)
            return cur.rowcount

    def latest(self, limit: int) -> List[Dict]:
        """按 seq 倒序取最近 limit 条，用于热窗口重建与对账。"""
        with self._pool.cursor() as cur:
            cur.execute(
                """
                SELECT idempotency_key, nickname, content, seq, sent_at
                FROM messages
                ORDER BY seq DESC
                LIMIT %s
                """,
                (int(limit),),
            )
            return list(cur.fetchall())

    def history(self, before_seq: Optional[int], limit: int) -> List[Dict]:
        """主键游标分页：seq 单调递增，翻页不重不漏。"""
        with self._pool.cursor() as cur:
            if before_seq is None:
                cur.execute(
                    """
                    SELECT idempotency_key, nickname, content, seq, sent_at
                    FROM messages
                    ORDER BY seq DESC
                    LIMIT %s
                    """,
                    (int(limit),),
                )
            else:
                cur.execute(
                    """
                    SELECT idempotency_key, nickname, content, seq, sent_at
                    FROM messages
                    WHERE seq < %s
                    ORDER BY seq DESC
                    LIMIT %s
                    """,
                    (int(before_seq), int(limit)),
                )
            return list(cur.fetchall())

    def count(self) -> int:
        with self._pool.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM messages")
            return int(cur.fetchone()["n"])

    def max_seq(self) -> int:
        with self._pool.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(seq), 0) AS s FROM messages")
            return int(cur.fetchone()["s"])

    def archive_lag_ms(self, sample: int = 200) -> List[int]:
        """抽样统计“发送 -> 落库”时延，用于 N3 验收。"""
        with self._pool.cursor() as cur:
            cur.execute(
                """
                SELECT TIMESTAMPDIFF(MICROSECOND, sent_at, archived_at) DIV 1000 AS lag_ms
                FROM messages
                ORDER BY id DESC
                LIMIT %s
                """,
                (int(sample),),
            )
            return [int(row["lag_ms"]) for row in cur.fetchall()]
