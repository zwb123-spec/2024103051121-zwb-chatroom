"""依赖装配：一处创建连接、仓储、服务与后台线程，供 Web 与脚本共用。"""
import logging

from src.config import Settings
from src.infra.mysql_pool import MySQLPool
from src.infra.redis_client import create_redis
from src.repository.account_repo import AccountRepository
from src.repository.audit_repo import AuditRepository
from src.repository.message_repo import MessageRepository
from src.service.auth_service import AuthService
from src.service.chat_service import ChatService
from src.service.history_service import HistoryService
from src.service.maintenance_service import MaintenanceService
from src.service.presence_service import PresenceService
from src.service.status_service import StatusService
from src.worker.account_repair import AccountRepairWorker
from src.worker.archiver import Archiver
from src.worker.presence_cleaner import PresenceCleaner

logger = logging.getLogger(__name__)


class Container:
    """统一持有 Redis 实时层、MySQL 权威持久层及其上层业务服务。"""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.redis = create_redis(settings)
        self.mysql_pool = MySQLPool(settings)

        self.accounts = AccountRepository(self.mysql_pool)
        self.messages = MessageRepository(self.mysql_pool)
        self.audits = AuditRepository(self.mysql_pool)

        self.status = StatusService(self.redis)
        self.presence = PresenceService(self.redis, settings)
        self.auth = AuthService(
            self.redis, self.accounts, self.audits, self.presence, self.status, settings
        )
        self.chat = ChatService(self.redis, self.messages, self.status, settings)
        self.history = HistoryService(self.messages, self.status, settings)
        self.archiver = Archiver(self.redis, self.messages, self.status, settings)
        self.maintenance = MaintenanceService(
            self.redis, self.accounts, self.messages, self.archiver, settings
        )
        self.presence_cleaner = PresenceCleaner(self.presence)
        self.account_repair = AccountRepairWorker(self.auth)

    def start_workers(self) -> None:
        """统一启动归档、在线清理和账号补偿三个后台线程。"""
        self.archiver.start()
        self.presence_cleaner.start()
        self.account_repair.start()
        logger.info("归档 Worker、在线清理与账号补偿线程已启动")

    def stop_workers(self) -> None:
        self.archiver.stop()
        self.presence_cleaner.stop()
        self.account_repair.stop()
