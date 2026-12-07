"""在线状态：集合 + 活跃时间映射，靠定时清理判定 10 分钟无活动离线。"""
import time
from typing import Dict, List

import redis

from src.config import Settings
from src.infra import keys


class PresenceService:
    def __init__(self, redis_client: redis.Redis, settings: Settings) -> None:
        self._redis = redis_client
        self._settings = settings

    def touch(self, nickname: str, now: float = None) -> None:
        """刷新在线集合与活跃时间（心跳），只写实时层，不落库。"""
        ts = time.time() if now is None else now
        pipe = self._redis.pipeline(transaction=True)
        pipe.sadd(keys.ONLINE, nickname)
        pipe.hset(keys.ACTIVE, nickname, ts)
        pipe.execute()

    def online_users(self) -> List[str]:
        """读取前先剔除超时成员，避免把失去心跳的昵称继续展示为在线。"""
        self.cleanup()
        try:
            members = self._redis.smembers(keys.ONLINE)
            active = self._redis.hgetall(keys.ACTIVE)
        except Exception:
            return []
        now = time.time()
        alive = []
        for nick in members:
            last = active.get(nick)
            if last is not None and now - float(last) <= self._settings.idle_timeout:
                alive.append(nick)
        return sorted(alive)

    def cleanup(self) -> int:
        """清理超时在线成员；返回清理数量。由后台线程周期调用，也可测试直接调用。"""
        try:
            members = self._redis.smembers(keys.ONLINE)
            active = self._redis.hgetall(keys.ACTIVE)
        except Exception:
            return 0
        now = time.time()
        stale: List[str] = []
        for nick in members:
            last = active.get(nick)
            if last is None or now - float(last) > self._settings.idle_timeout:
                stale.append(nick)
        if stale:
            pipe = self._redis.pipeline(transaction=True)
            pipe.srem(keys.ONLINE, *stale)
            pipe.hdel(keys.ACTIVE, *stale)
            pipe.execute()
        return len(stale)

    def snapshot(self) -> Dict:
        users = self.online_users()
        return {"count": len(users), "users": users}
