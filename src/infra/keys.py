"""Redis key 统一登记处：所有 key 必须在此定义，禁止在业务代码里拼接裸字符串。

命名前缀统一为 ``chat:``，详细用途与过期策略见 docs/architecture.md 的 key 清单。
"""

PREFIX = "chat"

# 1. 昵称占用集合（SET）：昵称原子去重，不过期，可从 accounts 表全量重建
NICKNAMES = f"{PREFIX}:nicknames"

# 2. 会话令牌（STRING）：token -> nickname，必须有过期时间，不可重建
TOKEN = PREFIX + ":token:{}"

# 3. 单点会话（STRING）：nickname -> token，保证同一昵称同一时刻只有一个活动会话
SESSION = PREFIX + ":session:{}"

# 4. 热消息窗口（LIST）：最近 200 条消息，最新在表头，靠 LTRIM 控长
HOT = f"{PREFIX}:hot"

# 5. 待归档队列（LIST）：写后异步落库的缓冲，最新在表头
PENDING = f"{PREFIX}:pending"

# 6. 归档处理中队列（LIST）：已认领但未确认落库，失败可回滚重试
PROCESSING = f"{PREFIX}:processing"

# 7. 在线集合（SET）：在线昵称，靠定时清理，属易失状态
ONLINE = f"{PREFIX}:online"

# 8. 活跃时间映射（HASH）：nickname -> 最近活跃时间戳，靠定时清理
ACTIVE = f"{PREFIX}:active"

# 9. 刷屏限制标记（STRING）：同一昵称 + 相同内容的指纹，TTL 120 秒
FLOOD = PREFIX + ":flood:{}:{}"

# 10. 消息序号计数器（STRING）：全局单调递增，重建时对齐 MySQL 的 MAX(seq)
SEQ = f"{PREFIX}:seq"

# 11. MySQL 降级告警标记（STRING）：短 TTL，页面据此显示降级提示
ALERT_MYSQL = f"{PREFIX}:alert:mysql"

# 12. 待补写账号集合（SET）：MySQL 不可用时登录成功的昵称，恢复后由补偿线程补写
PENDING_ACCOUNTS = f"{PREFIX}:pending:accounts"
