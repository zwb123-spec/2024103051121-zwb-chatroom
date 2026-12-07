"""两库对账：python scripts/reconcile.py

先把归档积压同步落库，再比对昵称集合、热窗口消息与积压数量；
差异为 0 时退出码为 0，可直接用于答辩演示。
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
        drained = container.maintenance.drain_archive()
        report = container.maintenance.reconcile()
        report["drained"] = drained
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["consistent"] else 1
    finally:
        container.stop_workers()


if __name__ == "__main__":
    raise SystemExit(main())
