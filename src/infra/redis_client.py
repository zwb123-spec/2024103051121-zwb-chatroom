"""Redis 连接工具：连接池 + 统一的解码设置。"""
import redis

from src.config import Settings


def create_redis(settings: Settings) -> redis.Redis:
    pool = redis.ConnectionPool(
        host=settings.redis_host,
        port=settings.redis_port,
        db=settings.redis_db,
        password=settings.redis_password or None,
        decode_responses=True,
        socket_timeout=2,
        socket_connect_timeout=2,
        health_check_interval=30,
    )
    return redis.Redis(connection_pool=pool)
