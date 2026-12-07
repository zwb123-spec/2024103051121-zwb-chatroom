"""聊天实时服务：热消息窗口读写、刷屏判定、消息入队归档。"""
import hashlib
import json
import time
import uuid
from typing import Dict, List, Optional

import redis

from src.config import Settings
from src.infra import keys
from src.repository.message_repo import MessageRepository
from src.service.errors import FloodLimited, RedisUnavailable, ValidationError
from src.service.status_service import StatusService

# 回源回填：仅当热窗口不存在且没有待归档消息时，才把最近 200 条灌回内存
_BACKFILL_LUA = """
if redis.call('EXISTS', KEYS[1]) == 1 then return 0 end
if redis.call('LLEN', KEYS[2]) > 0 then return 0 end
local n = tonumber(ARGV[1])
for i = 2, n + 1 do
  redis.call('RPUSH', KEYS[1], ARGV[i])
end
return n
"""


def _row_to_message(row: Dict) -> Dict:
    sent_at = row["sent_at"]
    return {
        "key": row["idempotency_key"],
        "nickname": row["nickname"],
        "content": row["content"],
        "seq": int(row["seq"]),
        "ts": int(sent_at.timestamp() * 1000),
    }


class ChatService:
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
        self._backfill_script = redis_client.register_script(_BACKFILL_LUA)

    def send(self, nickname: str, content: Optional[str]) -> Dict:
        """限流后分配 seq，并原子写入 Redis 热窗口和待归档队列。

        Redis 承担实时收发；MySQL 由归档线程异步写入，保存全量权威消息。
        """
        text = (content or "").strip()
        if not text:
            raise ValidationError("消息内容不能为空")
        if len(text) > self._settings.max_content:
            raise ValidationError(f"单条消息不能超过 {self._settings.max_content} 个字符")

        fingerprint = hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]
        flood_key = keys.FLOOD.format(nickname, fingerprint)
        try:
            # 限流：SET NX EX 一条命令同时完成“判断是否重复”和“写入标记”
            allowed = self._redis.set(flood_key, "1", nx=True, ex=self._settings.flood_ttl)
            ttl = 0 if allowed else int(self._redis.ttl(flood_key) or 0)
        except redis.RedisError as exc:
            raise RedisUnavailable("实时缓存暂不可用，消息未发送") from exc
        if not allowed:
            raise FloodLimited(max(ttl, 1))

        message = {
            "key": uuid.uuid4().hex,
            "nickname": nickname,
            "content": text,
            "ts": int(time.time() * 1000),
            "seq": 0,
        }
        try:
            # 序号与写入放在同一次连接内，失败时消息不落地
            message["seq"] = int(self._redis.incr(keys.SEQ))
            payload = json.dumps(message, ensure_ascii=False)
            pipe = self._redis.pipeline(transaction=True)
            pipe.lpush(keys.HOT, payload)                       # 热窗口最新在表头
            pipe.ltrim(keys.HOT, 0, self._settings.hot_window - 1)  # 控长，最多 200 条
            pipe.lpush(keys.PENDING, payload)                   # 写后异步归档队列
            pipe.execute()
        except redis.RedisError as exc:
            raise RedisUnavailable("实时缓存暂不可用，消息未发送") from exc
        return message

    def latest(self, limit: Optional[int] = None) -> List[Dict]:
        """读热窗口（最新在前）；窗口为空时从 MySQL 回填最近 200 条。"""
        size = limit or self._settings.first_screen
        size = max(1, min(size, self._settings.hot_window))
        try:
            raw_messages = self._redis.lrange(keys.HOT, 0, size - 1)
            if not raw_messages:
                self._backfill()
                raw_messages = self._redis.lrange(keys.HOT, 0, size - 1)
        except redis.RedisError as exc:
            raise RedisUnavailable("实时缓存暂不可用") from exc
        return [json.loads(item) for item in raw_messages]

    def hot_size(self) -> int:
        try:
            return int(self._redis.llen(keys.HOT))
        except redis.RedisError:
            return 0

    def _backfill(self) -> int:
        """热窗口为空时从权威库回填；MySQL 故障只降级读取，不伪造历史数据。"""
        try:
            rows = self._messages.latest(self._settings.hot_window)
            self._status.mark_mysql_ok()
        except Exception:
            self._status.mark_mysql_down()
            return 0
        if not rows:
            return 0
        # DB 按 seq 倒序返回（最新在前），RPUSH 后列表头部仍是最新一条
        payloads = [json.dumps(_row_to_message(row), ensure_ascii=False) for row in rows]
        script_args = [len(payloads), *payloads]
        try:
            result = self._backfill_script(keys=[keys.HOT, keys.PENDING], args=script_args)
            return int(result)
        except redis.RedisError:
            return 0
