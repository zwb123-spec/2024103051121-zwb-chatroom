"""从 MySQL 重建 Redis：python scripts/rebuild_redis.py

重建内容：昵称占用集合、最近 200 条热消息窗口、消息序号计数器。
重建前后自动把待归档队列落库，最后输出对账结果；差异为 0 时退出码为 0。
"""
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config import load_settings  # noqa: E402
from src.container import Container  # noqa: E402


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    container = Container(load_settings())
    try:
        report = container.maintenance.rebuild()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if report["consistent"]:
            print("\n重建完成：Redis 与 MySQL 差异为 0")
            return 0
        print("\n重建完成但存在差异，请检查上方清单", file=sys.stderr)
        return 1
    finally:
        container.stop_workers()


if __name__ == "__main__":
    raise SystemExit(main())
