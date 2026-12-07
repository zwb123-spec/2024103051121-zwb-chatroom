"""系统状态：把 MySQL 可用性以短 TTL 标记暴露给视图层，用于降级提示。"""
import redis

from src.infra import keys


class StatusService:
    """用短 TTL 标记传播 MySQL 故障，让可用的 Redis 功能继续服务并提示降级。"""

    def __init__(self, redis_client: redis.Redis) -> None:
        self._redis = redis_client

    def mysql_degraded(self) -> bool:
        try:
            return self._redis.get(keys.ALERT_MYSQL) == "1"
        except Exception:
            return False

    def mark_mysql_down(self) -> None:
        """设置 10 秒降级告警；持续故障会续期，成功访问后由恢复路径清除。"""
        try:
            self._redis.set(keys.ALERT_MYSQL, "1", ex=10)
        except Exception:
            pass

    def mark_mysql_ok(self) -> None:
        try:
            self._redis.delete(keys.ALERT_MYSQL)
        except Exception:
            pass
