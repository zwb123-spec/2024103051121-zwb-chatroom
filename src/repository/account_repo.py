"""账号表仓储：昵称唯一约束是账号归属的最终裁决。"""
from datetime import datetime
from typing import List

from src.infra.mysql_pool import MySQLPool


class AccountRepository:
    """封装 accounts 权威表访问；Redis 昵称集合可由这里的数据重建。"""

    def __init__(self, pool: MySQLPool) -> None:
        self._pool = pool

    def upsert_login(self, nickname: str, when: datetime) -> None:
        """登录即注册：并发下由 nickname 主键保证只有一行。"""
        with self._pool.cursor() as cur:
            cur.execute(
                """
                INSERT INTO accounts (nickname, created_at, last_login_at, status)
                VALUES (%s, %s, %s, 1)
                ON DUPLICATE KEY UPDATE last_login_at = VALUES(last_login_at), status = 1
                """,
                (nickname, when, when),
            )

    def exists(self, nickname: str) -> bool:
        with self._pool.cursor() as cur:
            cur.execute("SELECT 1 AS ok FROM accounts WHERE nickname = %s LIMIT 1", (nickname,))
            return cur.fetchone() is not None

    def all_nicknames(self) -> List[str]:
        with self._pool.cursor() as cur:
            cur.execute("SELECT nickname FROM accounts ORDER BY nickname")
            return [row["nickname"] for row in cur.fetchall()]

    def count(self) -> int:
        with self._pool.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM accounts")
            return int(cur.fetchone()["n"])
