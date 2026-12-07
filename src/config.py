"""集中配置：所有可变参数从环境变量读取，便于本机与答辩现场切换。"""
import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return int(raw)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class Settings:
    """不可变运行参数；冻结配置可避免后台线程与请求读取到不同取值。"""

    # Flask
    app_host: str = "127.0.0.1"
    app_port: int = 5000
    secret_key: str = "dev-secret-key"
    debug: bool = False

    # MySQL
    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3306
    mysql_user: str = "root"
    mysql_password: str = ""
    mysql_db: str = "chatroom"
    mysql_pool_size: int = 8

    # Redis
    redis_host: str = "127.0.0.1"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: str = ""

    # 业务参数：默认会话 30 分钟滑动过期、空闲 10 分钟离线、热窗口 200 条、同内容限流 120 秒
    session_ttl: int = 1800
    idle_timeout: int = 600
    hot_window: int = 200
    flood_ttl: int = 120
    max_content: int = 500
    first_screen: int = 20
    page_size: int = 20

    # 归档
    archive_batch: int = 50
    enable_workers: bool = True


def load_settings() -> Settings:
    """把环境变量转换为类型明确的配置对象，缺省值只在此处集中定义。"""
    return Settings(
        app_host=os.getenv("APP_HOST", "127.0.0.1"),
        app_port=_env_int("APP_PORT", 5000),
        secret_key=os.getenv("SECRET_KEY", "dev-secret-key"),
        debug=_env_bool("APP_DEBUG", False),
        mysql_host=os.getenv("MYSQL_HOST", "127.0.0.1"),
        mysql_port=_env_int("MYSQL_PORT", 3306),
        mysql_user=os.getenv("MYSQL_USER", "root"),
        mysql_password=os.getenv("MYSQL_PASSWORD", ""),
        mysql_db=os.getenv("MYSQL_DB", "chatroom"),
        mysql_pool_size=_env_int("MYSQL_POOL_SIZE", 8),
        redis_host=os.getenv("REDIS_HOST", "127.0.0.1"),
        redis_port=_env_int("REDIS_PORT", 6379),
        redis_db=_env_int("REDIS_DB", 0),
        redis_password=os.getenv("REDIS_PASSWORD", ""),
        session_ttl=_env_int("SESSION_TTL", 1800),
        idle_timeout=_env_int("IDLE_TIMEOUT", 600),
        hot_window=_env_int("HOT_WINDOW", 200),
        flood_ttl=_env_int("FLOOD_TTL", 120),
        max_content=_env_int("MAX_CONTENT", 500),
        first_screen=_env_int("FIRST_SCREEN", 20),
        page_size=_env_int("PAGE_SIZE", 20),
        archive_batch=_env_int("ARCHIVE_BATCH", 50),
        enable_workers=_env_bool("ENABLE_WORKERS", True),
    )
