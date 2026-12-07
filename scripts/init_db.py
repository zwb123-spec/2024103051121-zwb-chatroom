"""初始化数据库与三张表：python scripts/init_db.py [--drop]"""
import argparse
import sys
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config import load_settings  # noqa: E402


def split_statements(sql: str):
    lines = [line for line in sql.splitlines() if not line.strip().startswith("--")]
    body = "\n".join(lines)
    return [stmt.strip() for stmt in body.split(";") if stmt.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description="初始化 chatroom 数据库")
    parser.add_argument("--drop", action="store_true", help="先删除整个数据库再重建（危险）")
    args = parser.parse_args()

    settings = load_settings()
    sql_text = (ROOT / "sql" / "schema.sql").read_text(encoding="utf-8")
    statements = split_statements(sql_text)

    conn = pymysql.connect(
        host=settings.mysql_host,
        port=settings.mysql_port,
        user=settings.mysql_user,
        password=settings.mysql_password,
        charset="utf8mb4",
        autocommit=True,
        connect_timeout=5,
    )
    try:
        with conn.cursor() as cur:
            if args.drop:
                cur.execute(f"DROP DATABASE IF EXISTS `{settings.mysql_db}`")
                print(f"已删除数据库 {settings.mysql_db}")
            for stmt in statements:
                cur.execute(stmt)
        print(f"数据库 {settings.mysql_db} 初始化完成，共执行 {len(statements)} 条语句")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
