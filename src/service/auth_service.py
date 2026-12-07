"""登录与会话：昵称原子占位、令牌签发/校验、单点会话与登出清理。"""
import logging
import re
import secrets
from datetime import datetime
from typing import Callable, Optional, Tuple

import redis

from src.config import Settings
from src.infra import keys
from src.repository.account_repo import AccountRepository
from src.repository.audit_repo import AuditRepository
from src.service.errors import NicknameInUse, RedisUnavailable, ValidationError
from src.service.presence_service import PresenceService
from src.service.status_service import StatusService

logger = logging.getLogger(__name__)

# 中文、字母、数字、下划线、连字符；长度 1~32 个字符
_NICKNAME_RE = re.compile(r"^[\w\-\u4e00-\u9fff]{1,32}$", re.UNICODE)


def normalize_nickname(raw: Optional[str]) -> str:
    """统一清理并校验昵称，避免非法身份进入实时层与权威库。"""
    nickname = (raw or "").strip()
    if not nickname:
        raise ValidationError("昵称不能为空")
    if len(nickname) > 32:
        raise ValidationError("昵称长度不能超过 32 个字符")
    if not _NICKNAME_RE.match(nickname):
        raise ValidationError("昵称仅支持中文、字母、数字、下划线和连字符")
    return nickname


class AuthService:
    def __init__(
        self,
        redis_client: redis.Redis,
        accounts: AccountRepository,
        audits: AuditRepository,
        presence: PresenceService,
        status: StatusService,
        settings: Settings,
    ) -> None:
        self._redis = redis_client
        self._accounts = accounts
        self._audits = audits
        self._presence = presence
        self._status = status
        self._settings = settings

    def login(self, raw_nickname: Optional[str], ip: Optional[str]) -> Tuple[str, str]:
        """昵称即身份：SADD 原子占位 + SET NX 单点会话，两者都是单条命令完成判定与写入。"""
        nickname = normalize_nickname(raw_nickname)
        token = secrets.token_urlsafe(32)
        token_key = keys.TOKEN.format(token)
        session_key = keys.SESSION.format(nickname)
        try:
            # 昵称占用：SADD 返回 1 表示首次占用，0 表示已存在（老用户可继续登录）
            self._redis.sadd(keys.NICKNAMES, nickname)
            # 单点会话：NX 保证并发登录同一昵称只有一个成功
            if not self._redis.set(session_key, token, nx=True, ex=self._settings.session_ttl):
                raise NicknameInUse("该昵称已有会话在线，请更换昵称或先退出")
            pipe = self._redis.pipeline(transaction=True)
            pipe.set(token_key, nickname, ex=self._settings.session_ttl)
            pipe.expire(session_key, self._settings.session_ttl)
            pipe.execute()
        except redis.RedisError as exc:
            logger.exception("登录时 Redis 不可用")
            raise RedisUnavailable("实时缓存暂不可用，请稍后重试") from exc

        self._presence.touch(nickname)
        # 账号落库失败不阻断登录：Redis 内存中仍可聊天，页面提示降级；
        # 昵称写入待补写集合，MySQL 恢复后由后台线程补写，保证最终一致。
        self._persist_account(nickname)
        self._safe_db(
            lambda: self._audits.add(nickname, "login", ip or "", datetime.now()),
            "登录审计",
        )
        return token, nickname

    def verify(self, token: Optional[str]) -> Optional[str]:
        """校验令牌并滑动续期；30 分钟无操作令牌自然过期。"""
        if not token:
            return None
        token_key = keys.TOKEN.format(token)
        try:
            nickname = self._redis.get(token_key)
            if not nickname:
                return None
            session_key = keys.SESSION.format(nickname)
            if self._redis.get(session_key) != token:
                return None
            pipe = self._redis.pipeline(transaction=False)
            pipe.expire(token_key, self._settings.session_ttl)
            pipe.expire(session_key, self._settings.session_ttl)
            pipe.execute()
            return nickname
        except redis.RedisError as exc:
            raise RedisUnavailable("实时缓存暂不可用，请稍后重试") from exc

    def logout(self, token: Optional[str], ip: Optional[str] = None) -> Optional[str]:
        """登出：删除令牌、单点会话、在线集合与活跃时间，并写审计。"""
        if not token:
            return None
        token_key = keys.TOKEN.format(token)
        try:
            nickname = self._redis.get(token_key)
            if not nickname:
                return None
            session_key = keys.SESSION.format(nickname)
            pipe = self._redis.pipeline(transaction=True)
            pipe.delete(token_key)
            if self._redis.get(session_key) == token:
                pipe.delete(session_key)
                pipe.srem(keys.ONLINE, nickname)
                pipe.hdel(keys.ACTIVE, nickname)
            pipe.execute()
        except redis.RedisError as exc:
            raise RedisUnavailable("实时缓存暂不可用，请稍后重试") from exc
        self._safe_db(
            lambda: self._audits.add(nickname, "logout", ip or "", datetime.now()),
            "登出审计",
        )
        return nickname

    def repair_pending_accounts(self) -> int:
        """MySQL 恢复后补写降级期间登录的账号，返回本批补写成功的条数。"""
        try:
            pending = list(self._redis.smembers(keys.PENDING_ACCOUNTS))
        except redis.RedisError:
            return 0
        repaired = 0
        for nickname in pending:
            try:
                self._upsert_account(nickname)
                repaired += 1
            except Exception:
                logger.exception("补写账号失败：%s", nickname)
                self._status.mark_mysql_down()
                break
        if repaired:
            self._status.mark_mysql_ok()
        return repaired

    def ensure_claimed_accounts(self) -> int:
        """启动时做一次全量核对：Redis 已占用的昵称必须都能在 accounts 中找到。

        覆盖“SADD 成功但进程在落库前崩溃”等极端情况，保证昵称归属最终落到权威库。
        """
        try:
            claimed = set(self._redis.smembers(keys.NICKNAMES))
            existing = set(self._accounts.all_nicknames())
        except Exception:
            self._status.mark_mysql_down()
            return 0
        missing = sorted(claimed - existing)
        fixed = 0
        for nickname in missing:
            try:
                self._upsert_account(nickname)
                fixed += 1
            except Exception:
                logger.exception("全量核对补写账号失败：%s", nickname)
                self._status.mark_mysql_down()
                break
        if fixed:
            self._status.mark_mysql_ok()
            logger.info("启动核对：补写 %d 个仅在 Redis 中占用的昵称", fixed)
        return fixed

    def _upsert_account(self, nickname: str) -> None:
        """写入权威账号，成功后清除待补写标记。"""
        self._accounts.upsert_login(nickname, datetime.now())
        self._redis.srem(keys.PENDING_ACCOUNTS, nickname)

    def _persist_account(self, nickname: str) -> None:
        """优先写 MySQL 权威账号；故障时保留 Redis 会话并登记后续补偿。"""
        try:
            self._upsert_account(nickname)
            self._status.mark_mysql_ok()
        except Exception:
            logger.exception("账号落库失败，加入待补写集合：%s", nickname)
            self._status.mark_mysql_down()
            try:
                self._redis.sadd(keys.PENDING_ACCOUNTS, nickname)
            except redis.RedisError:
                pass

    def _safe_db(self, action: Callable[[], None], scene: str) -> None:
        """审计失败仅记录降级状态，不让非关键 MySQL 写入阻断登录或登出。"""
        try:
            action()
            self._status.mark_mysql_ok()
        except Exception:
            logger.exception("%s失败，进入降级状态", scene)
            self._status.mark_mysql_down()
