"""系统状态：把 MySQL 可用性以短 TTL 标记暴露给视图层，用于降级提示。"""
import redis

from src.infra import keys


class StatusService:
    def __init__(self, redis_client: redis.Redis) -> None:
        self._redis = redis_client

    def mysql_degraded(self) -> bool:
        try:
            return self._redis.get(keys.ALERT_MYSQL) == "1"
        except Exception:
            return False

    def mark_mysql_down(self) -> None:
        try:
            self._redis.set(keys.ALERT_MYSQL, "1", ex=10)
        except Exception:
            pass

    def mark_mysql_ok(self) -> None:
        try:
            self._redis.delete(keys.ALERT_MYSQL)
        except Exception:
            pass
