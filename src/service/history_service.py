"""历史消息：只走 MySQL 冷区，按 seq 游标分页。"""
from typing import Dict, Optional

from src.config import Settings
from src.repository.message_repo import MessageRepository
from src.service.errors import ValidationError, StorageUnavailable
from src.service.status_service import StatusService


def _serialize(row: Dict) -> Dict:
    sent_at = row["sent_at"]
    return {
        "key": row["idempotency_key"],
        "nickname": row["nickname"],
        "content": row["content"],
        "seq": int(row["seq"]),
        "ts": int(sent_at.timestamp() * 1000),
        "sent_at": sent_at.strftime("%Y-%m-%d %H:%M:%S"),
    }


class HistoryService:
    def __init__(self, messages: MessageRepository, status: StatusService, settings: Settings) -> None:
        self._messages = messages
        self._status = status
        self._settings = settings

    def page(self, before_seq: Optional[int], limit: Optional[int] = None) -> Dict:
        """按 seq 游标读取更早历史，多取一条判断是否还有下一页。

        历史数据只认 MySQL；数据库故障时明确返回不可用，而不以 Redis 热窗口冒充全量历史。
        """
        size = limit or self._settings.page_size
        if size < 1 or size > 100:
            raise ValidationError("limit 必须在 1~100 之间")
        if before_seq is not None and before_seq < 0:
            raise ValidationError("before_seq 必须为非负整数")
        try:
            rows = self._messages.history(before_seq, size + 1)
            self._status.mark_mysql_ok()
        except Exception as exc:
            self._status.mark_mysql_down()
            raise StorageUnavailable("历史消息暂不可用：MySQL 连接异常，请稍后重试") from exc
        has_more = len(rows) > size
        rows = rows[:size]
        return {
            "messages": [_serialize(row) for row in reversed(rows)],  # 按时间正序返回
            "has_more": has_more,
            "next_before_seq": int(rows[-1]["seq"]) if rows else None,
        }
