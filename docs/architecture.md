# 架构与数据架构说明

> 项目一：用 Redis 开发一个聊天室网站
> 存储组合：MySQL 8.0（权威持久层）+ Redis 5.0（实时缓存与状态层）
> 架构类型：分层单体（Layered Monolith）+ 旁路缓存（Cache-Aside）+ 热冷分层（Hot-Cold Tiering）

## 1. 总体架构

```mermaid
flowchart TB
    B[浏览器<br/>Jinja2 页面 + 轮询] --> V[视图层<br/>Flask Blueprint]
    V --> S1[实时服务层<br/>登录/会话/在线/限流/热消息]
    V --> S2[持久服务层<br/>账号/历史分页/审计]
    S1 --> R[(Redis 热区<br/>会话·最近200条·在线·限流)]
    S2 --> M[(MySQL 冷区<br/>账号·历史消息·审计)]
    R -->|写后异步| W[归档 Worker<br/>批量·幂等·可重试]
    W --> M
    M -->|重建脚本| R
```

- 请求先到 Flask 视图层，视图层只做参数收集与页面渲染，不直接连接任何数据库。
- 实时状态（令牌、热窗口、在线集合、限流标记）全部在 Redis 完成，毫秒级返回。
- 持久事实（账号、历史消息、审计）落到 MySQL，Redis 可从 MySQL 重建。
- 归档 Worker 从 Redis 待归档队列批量写 MySQL，不修改热窗口；重建脚本方向相反。

### 1.1 分层职责与禁止事项

| 层 / 组件 | 必须承担的职责 | 禁止事项 | 对应代码 |
| --- | --- | --- | --- |
| 视图层 | 页面渲染、Cookie 下发/读取、表单校验提示 | 不直连 Redis / MySQL | `src/web/views.py`、`src/web/templates/` |
| 实时服务层 | 昵称占位、令牌签发校验、热消息读写、刷屏判定、在线集合与心跳 | 不落库、不做历史分页 | `src/service/auth_service.py`、`chat_service.py`、`presence_service.py` |
| 持久服务层 | 账号落库、消息归档、登录审计、历史分页查询 | 不参与毫秒级限流判定 | `src/repository/*.py`、`src/service/history_service.py` |
| 归档机制 | 把 Redis 新增消息批量、幂等写入 MySQL | 不修改热窗口内容 | `src/worker/archiver.py` |
| Redis 热区 | 当前会话、最近 200 条消息、在线状态、限流标记 | 不作唯一数据源 | `src/infra/keys.py` |
| MySQL 冷区 | 历史消息、账号、审计日志 | 不承担实时判定 | `sql/schema.sql` |

## 2. 六条数据流向

### 路径 1 登录

- 触发：`POST /login`，表单提交昵称。
- 经过组件：视图层 → `AuthService.login` → Redis → MySQL。
- 存储动作：
  1. `SADD chat:nicknames <昵称>`：一条命令完成“昵称是否首次占用”的判定与写入；
  2. `SET chat:session:<昵称> <token> NX EX 1800`：单条命令保证并发下同一昵称只有 1 个会话成功；
  3. `SET chat:token:<token> <昵称> EX 1800`，`HSET chat:active`、`SADD chat:online`；
  4. MySQL `INSERT ... ON DUPLICATE KEY UPDATE last_login_at` 写入账号（昵称唯一约束是最终裁决），并写 `audit_logs`。
- Cookie：只存随机令牌 `chat_token`（HttpOnly、SameSite=Lax、30 分钟），不存昵称明文。
- 失败分支：
  - `SET NX` 失败 → 409“该昵称已有会话在线”；
  - Redis 不可用 → 503；
  - MySQL 不可用 → **降级放行**：Redis 内照常聊天，页面显示降级提示，账号补写由后续登录重试。

### 路径 2 发送消息

- 触发：`POST /api/messages`，JSON/表单提交 `content`。
- 经过组件：视图层 → `ChatService.send` → Redis（同步）→ 归档 Worker → MySQL（异步）。
- 存储动作与顺序：
  1. 校验：去空白后非空、≤500 字符；
  2. 限流：`SET chat:flood:<昵称>:<sha1(内容)> 1 NX EX 120`，一条命令完成判定与写入；失败返回 429 + `TTL` 剩余秒数；
  3. `INCR chat:seq` 分配全局序号；
  4. 事务管道：`LPUSH chat:hot` + `LTRIM chat:hot 0 199` + `LPUSH chat:pending`；
  5. 立即返回 201（写后异步落库），归档 Worker 以 50 条为一批 `INSERT IGNORE` 进 MySQL。
- 失败分支：Redis 失败 → 503，消息不返回成功；MySQL 失败 → 发送仍成功，`processing` 保留消息并指数退避重试，页面提示归档延迟。

### 路径 3 读热消息

- 触发：`GET /api/messages` 或打开 `/chat`。
- 存储：`LRANGE chat:hot 0 19`，最新在前，前端反转后按时间正序渲染。
- 回源：热窗口为空且待归档队列为空时，执行 Lua 脚本（`EXISTS` 判定 + 回填，单脚本原子），从 MySQL 取最近 200 条，按 seq 倒序 `RPUSH` 回填，保证表头仍是最新一条；**只回填 200 条，不灌全量历史**。
- 失败分支：MySQL 不可用且热窗口为空 → 返回空列表 + 页面降级提示，不阻断页面。

### 路径 4 读历史消息

- 触发：`GET /api/history?before_seq=<最小已加载 seq>&limit=20`。
- 存储：只走 MySQL，`WHERE seq < before_seq ORDER BY seq DESC LIMIT 21`，多取 1 条判断 `has_more`。
- 分页：主键/序号游标分页，不依赖 OFFSET，翻页不重不漏；到最早一页返回 `has_more=false`，前端提示“已经到最早一页了”。
- 为什么不走缓存：历史是冷数据、量随使用增长，放进 Redis 会造成内存不可控；游标分页对数据一致性要求高，直接读权威库最稳。

### 路径 5 在线用户与登出

- 在线状态：每次认证请求 `SADD chat:online` + `HSET chat:active <昵称> <时间戳>`，即心跳。
- 超时判定：后台清理线程每 30 秒扫描 `chat:active`，超过 600 秒无活动的成员从 `online` 与 `active` 中删除；页面显示前也会做一次惰性清理。
- 登出：`POST /logout` 删除 `token`；仅当 `chat:session:<昵称>` 仍等于当前 token 时，删除会话、在线集合与活跃时间，避免误踢后登录的新会话；同时写 `audit_logs`。
- 失败分支：Redis 异常 → 登出返回 503，Cookie 由浏览器过期兜底。

### 路径 6 故障分支

| 故障 | 现象 | 降级与恢复 |
| --- | --- | --- |
| 停掉 MySQL | 登录仍可用但页面显示“历史消息与归档会延迟”；历史分页 503；归档重试 | 恢复 MySQL 后 Worker 自动补写 `pending/processing`，`scripts/reconcile.py` 验证差异为 0 |
| 清空 Redis | 所有会话失效需重新登录；热窗口、昵称集合、序号计数丢失 | 执行 `python scripts/rebuild_redis.py`：昵称集合从 `accounts` 重建、热窗口取最近 200 条、`seq` 对齐 `MAX(seq)`，对账差异 0 |
| Redis 不可用 | 全站 503（实时层是入口） | 恢复 Redis 后执行重建脚本；MySQL 中的历史消息不受影响 |
| 发送后进程被杀 | 已返回成功的消息可能只在 Redis | 只要 Redis 进程存活，Worker 重启会把 `processing` 回滚到 `pending` 继续归档；若 Redis 也丢失，未归档部分不可恢复（见第 5 节丢失窗口） |

## 3. 核心表（MySQL）

```mermaid
erDiagram
    accounts ||..o{ messages : "昵称逻辑关联（不建外键）"
    accounts {
        varchar nickname PK
        datetime created_at
        datetime last_login_at
        tinyint status
    }
    messages {
        bigint id PK
        char idempotency_key UK
        varchar nickname
        varchar content
        bigint seq UK
        datetime sent_at
        datetime archived_at
    }
    audit_logs {
        bigint id PK
        varchar nickname
        varchar action
        varchar ip
        datetime created_at
    }
```

| 表 | 字段 | 约束 / 索引 | 作用 |
| --- | --- | --- | --- |
| `accounts` | 昵称、创建时间、最近登录时间、状态 | 主键 `nickname`（唯一约束的最终裁决） | 账号归属 |
| `messages` | 幂等键、昵称、内容、序号、发送时间、落库时间 | `uk_messages_idem` 唯一、`uk_messages_seq` 唯一、`idx_messages_sent_at` 时间索引、`idx_messages_nick_seq(nickname, seq)` | 历史消息 |
| `audit_logs` | 昵称、动作、来源 IP、时间 | `idx_audit_nick_time(nickname, created_at)`、`CHECK action in ('login','logout')` | 登录审计 |

两库用昵称做**逻辑关联**，不建跨库外键、不做跨库 JOIN；消息表冗余昵称，查历史不需要关联账号表。

## 4. Redis key 清单

统一前缀 `chat:`，全部在 `src/infra/keys.py` 登记。

| key | 类型 | 用途 | 过期策略 | 能否重建 |
| --- | --- | --- | --- | --- |
| `chat:nicknames` | SET | 昵称原子去重 | 不过期 | 能，从 `accounts` 全量重建 |
| `chat:token:<token>` | STRING | 登录态校验（token → 昵称） | 1800 秒，滑动续期 | 不能，需重新登录 |
| `chat:session:<昵称>` | STRING | 单点会话（昵称 → 当前 token） | 1800 秒，滑动续期 | 不能，需重新登录 |
| `chat:hot` | LIST | 最近 200 条消息，最新在表头 | 靠 `LTRIM` 控长，不设过期 | 能，从消息表最近 200 条重建 |
| `chat:pending` | LIST | 待归档队列 | 无过期，落库后消费 | 不能，属未落库增量 |
| `chat:processing` | LIST | 已认领未确认的消息 | 无过期，成功落库后移除 | 不能，进程重启自动回滚到 pending |
| `chat:online` | SET | 在线成员 | 靠定时清理 | 不能，属易失状态 |
| `chat:active` | HASH | 昵称 → 最近活跃时间 | 靠定时清理 | 不能，属易失状态 |
| `chat:flood:<昵称>:<指纹>` | STRING | 重复内容判定 | 120 秒 | 不需要 |
| `chat:seq` | STRING | 全局消息序号计数器 | 不过期 | 能，对齐 `MAX(seq)` |
| `chat:alert:mysql` | STRING | MySQL 降级告警标记 | 10 秒 | 不需要 |
| `chat:pending:accounts` | SET | MySQL 不可用时登录成功的昵称，恢复后补写 | 补写成功后移除 | 不需要 |
| `chat:lock:archiver` | STRING | 归档/重建互斥锁（SET NX EX） | 30 秒 | 不需要 |

## 5. 一致性与恢复

### 5.1 旁路缓存会读到旧数据的条件

- 读热消息只读 Redis：Redis 被清空且回填尚未完成时，首屏可能短暂为空（实测回填在一次 Lua 脚本内完成，耗时毫秒级）。
- 写后异步落库：消息已返回成功但尚未归档时，历史分页（读 MySQL）看不到最新几条，最大延迟由归档批量与重试决定。实测 P50=118ms、P95=188ms，低于指导书 3 秒要求。
- 量化结论：正常运行时 `pending + processing ≈ 0`；延迟上限 = 一次批量归档的间隔 + MySQL 写入耗时。

### 5.2 写后异步落库的丢失窗口

- 允许丢失的时间窗：**未落库的增量**。正常运行下实测积压为 0，丢失窗口 ≈ 0。
- 进程被杀：消息仍在 Redis 的 `pending/processing`，Redis 独立进程不随 Flask 退出；Worker 重启时把 `processing` 回滚到 `pending` 后继续补写，不丢。
- Redis 进程被杀且未开启持久化：内存中的热窗口与待归档增量全部丢失。本次演示环境 Redis 使用默认 RDB（`appendonly no`），因此：
  - 已归档进 MySQL 的历史消息不受影响；
  - 未归档增量的上限 = 杀死瞬间 `pending + processing` 的条数（实测通常为 0~50 条）；
  - 生产建议开启 `appendonly yes`（everysec），最多丢 1 秒。
- 恢复验证：`scripts/e2e_acceptance.py` 的 N4 用例会清空 Redis 后重建，输出差异 0。

### 5.3 Redis 清空后的重建流程

1. 停止写入（低峰期执行，避免重建期间新消息与重建快照交叉）；
2. `python scripts/rebuild_redis.py`：
   - 先把 `processing` 回滚、把 `pending` 全部落库；
   - `DEL chat:nicknames` 后按 `accounts` 全量 `SADD`；
   - `DEL chat:hot` 后按 `messages` 最近 200 条（seq 倒序）`RPUSH`；
   - `SET chat:seq = MAX(seq)`；
   - 立即对账：昵称集合、热窗口消息键与顺序、积压数量，全部为 0 差异才算成功；
3. 用户重新登录（token 不可重建，这是设计选择而非缺陷）。

### 5.4 MySQL 不可用

- 登录：昵称占位与会话在 Redis 完成，账号落库失败不阻断登录，昵称进入 `chat:pending:accounts`；
- 发送：完全不受影响（只写 Redis），归档进入重试；
- 历史：返回 503 与明确提示，不返回伪造数据；
- 恢复：账号补偿线程每 5 秒重试补写待修复昵称，Worker 重试归档；启动时还会全量核对「Redis 已占用的昵称必须存在于 accounts」，覆盖进程在落库前崩溃的极端情况；最后 `reconcile.py` 差异清单为空。

实测故障注入：停止 MySQL 后登录返回 302、发送返回 201 且 `degraded=true`、历史接口返回 503、`/healthz` 显示 `mysql=false`；重启 MySQL 后健康检查恢复，补偿线程补写账号，对账差异为 0。

## 6. 为什么不能只用 Redis

1. **唯一性约束**：Redis 的 `SADD` 能保证昵称在内存中唯一，但 Redis 不保证持久与强一致。一旦宕机或误清空，昵称归属、账号身份无法恢复；MySQL 的 `PRIMARY KEY/UNIQUE` 才是可审计、可回滚的最终裁决。
2. **历史翻查**：Redis 是内存数据库，把全量聊天记录留在内存，内存成本随消息量线性增长；本项目只保留最近 200 条热数据，更早消息落 MySQL，用 `seq` 游标分页翻查，成本可控。
3. **内存成本与淘汰风险**：Redis 设置内存上限后必然触发淘汰策略，历史消息可能被无声淘汰；聊天记录属于业务事实，不能被缓存淘汰规则删除。MySQL 磁盘存储 + 索引查询能长期保存。

补充：Redis 适合做“可重建的加速层”，MySQL 适合做“不可替代的事实层”。两者边界一旦划清，故障时的降级与恢复才有明确路径。

## 7. 架构硬性约束对照

| 约束 | 落实方式 | 位置 |
| --- | --- | --- |
| A1 视图层不出现存储客户端调用 | 视图只调用 service，仓储与 Redis 客户端均在 service/infra | `src/web/views.py` |
| A2 判断加写入必须单条命令 | 昵称 `SADD`、会话 `SET NX`、限流 `SET NX EX` | `auth_service.py`、`chat_service.py` |
| A3 Redis 不是唯一数据源 | key 清单标注可重建/可丢弃；重建脚本 + 对账脚本 | 本文第 4、5 节 |
| A4 给出“为什么不能只用 Redis” | 唯一性、历史翻查、内存成本三点 | 本文第 6 节 |

## 8. 关键实现细节

- **连接池**：`MySQLPool` 懒创建 + 取用前 `ping(reconnect=True)`；Redis 使用 `ConnectionPool`。
- **幂等归档**：`idempotency_key` 在 Redis 消息体与 MySQL 唯一索引中共用同一值，重复投递被 `INSERT IGNORE` 丢弃。
- **归档可靠性**：`RPOPLPUSH` 认领 + 成功后才 `LTRIM` + 启动时回滚 `processing` + 分布式锁避免 Web 进程与重建脚本并发消费。
- **游标分页**：`seq` 全局递增且唯一，`WHERE seq < ? ORDER BY seq DESC LIMIT ?`，无 OFFSET 漂移。
- **内存估算**：200 条消息 × 约 300 字节 ≈ 60KB；50 个会话与在线集合可忽略不计，远低于单机 Redis 内存。
