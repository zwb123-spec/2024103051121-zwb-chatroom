"""轻量 MySQL 连接池（基于 pymysql + queue.LifoQueue）。

设计要点：
- 懒创建：进程启动时不需要 MySQL 一定可用，只有真正查询时才建连；
- 取用前 ping(reconnect=True)，避免使用到被 MySQL 主动断开的空闲连接；
- 事务边界由调用方通过 ``connection()`` / ``cursor()`` 控制，异常自动回滚。
"""
import queue
from contextlib import contextmanager
from typing import Iterator

import pymysql
from pymysql.connections import Connection
from pymysql.cursors import DictCursor

from src.config import Settings


def _close_quietly(conn: Connection) -> None:
    """关闭连接并忽略二次异常，避免影响原有处理流程。"""
    try:
        conn.close()
    except Exception:
        pass


class MySQLPool:
    """复用权威数据库连接，并把事务提交、回滚与连接归还集中管理。"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._pool: "queue.LifoQueue[Connection]" = queue.LifoQueue(maxsize=settings.mysql_pool_size)

    def _new_connection(self) -> Connection:
        settings = self._settings
        return pymysql.connect(
            host=settings.mysql_host,
            port=settings.mysql_port,
            user=settings.mysql_user,
            password=settings.mysql_password,
            database=settings.mysql_db,
            charset="utf8mb4",
            cursorclass=DictCursor,
            autocommit=False,
            connect_timeout=3,
            read_timeout=10,
            write_timeout=10,
        )

    def _acquire(self) -> Connection:
        try:
            conn = self._pool.get_nowait()
        except queue.Empty:
            return self._new_connection()

        try:
            conn.ping(reconnect=True)
            return conn
        except Exception:
            _close_quietly(conn)
            return self._new_connection()

    def _release(self, conn: Connection, broken: bool) -> None:
        if broken or not conn.open:
            _close_quietly(conn)
            try:
                conn = self._new_connection()
            except Exception:
                # MySQL 不可用时不保留死连接，下次取用时再尝试建连
                return
        try:
            self._pool.put_nowait(conn)
        except queue.Full:
            _close_quietly(conn)

    @contextmanager
    def connection(self) -> Iterator[Connection]:
        """提供事务边界：正常退出提交，异常回滚，最后始终释放连接。"""
        conn = self._acquire()
        broken = False
        try:
            yield conn
            conn.commit()
        except Exception:
            broken = True
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            self._release(conn, broken)

    @contextmanager
    def cursor(self) -> Iterator[DictCursor]:
        with self.connection() as conn:
            cur = conn.cursor()
            try:
                yield cur
            finally:
                cur.close()

    def ping(self) -> bool:
        try:
            with self.cursor() as cur:
                cur.execute("SELECT 1 AS ok")
                return cur.fetchone()["ok"] == 1
        except Exception:
            return False
