"""审计表仓储：登录 / 登出留痕。"""
from datetime import datetime

from src.infra.mysql_pool import MySQLPool


class AuditRepository:
    def __init__(self, pool: MySQLPool) -> None:
        self._pool = pool

    def add(self, nickname: str, action: str, ip: str, when: datetime) -> None:
        """记录登录或登出留痕，不参与 Redis 实时会话的判定。"""
        with self._pool.cursor() as cur:
            cur.execute(
                "INSERT INTO audit_logs (nickname, action, ip, created_at) VALUES (%s, %s, %s, %s)",
                (nickname, action, ip, when),
            )
