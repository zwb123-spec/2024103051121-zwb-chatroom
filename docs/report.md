# 项目一实训报告：用 Redis 开发一个聊天室网站

- 课程：《酒店卡口基于 NoSQL 数据库检索技术项目实践》
- 班级：24 卓越大数据工程师本科 1 班
- 姓名 / 学号：`<填写>` / `<填写>`
- 数据存储组合：MySQL 8.0（权威持久层）+ Redis 5.0（实时缓存与状态层）
- 架构类型：分层单体 + 旁路缓存 + 热冷分层

## 一、需求与验收对照表

### 1.1 功能需求

| 编号 | 需求 | 实现方式 | 验收结果 |
| --- | --- | --- | --- |
| F1 | 昵称登录，1~32 位，重复昵称拒绝 | `SADD chat:nicknames` 原子占位 + `SET chat:session NX` 单点会话 + `accounts` 唯一约束 | 并发 10 次仅 1 次成功，账号表 1 行 |
| F2 | 会话保持，30 分钟无操作重新登录 | 随机令牌存 Redis，Cookie 只存令牌，滑动续期 1800 秒 | 删除令牌后访问 `/chat` 返回 302 到 `/login` |
| F3 | 首屏显示最近 20 条（昵称、内容、时间） | `LRANGE chat:hot 0 19`，前端反转后正序渲染 | 返回 20 条，字段完整、序号递增 |
| F4 | 单条 ≤500 字；120 秒内重复内容拒绝并提示秒数 | `SET chat:flood:<昵称>:<指纹> NX EX 120`，失败读 `TTL` | 首次 201，重复 429（剩余 120s），501 字 400 |
| F5 | 在线人数与列表，登出消失，10 分钟无活动离线 | `online` 集合 + `active` 哈希心跳，后台每 30 秒清理 | 双人在线、登出消失、超时清理均通过 |
| F6 | 历史每页 20 条，到最早页有提示 | MySQL `WHERE seq < ? ORDER BY seq DESC LIMIT 21` | 4 页 64 条，不重不漏，末页 `has_more=false` |
| F7 | 热窗口 ≤200，更早消息只能查 MySQL | `LTRIM chat:hot 0 199`，历史只读冷区 | 热窗口 200 条，MySQL 376 条，存在更早历史 |

### 1.2 非功能需求

| 编号 | 需求 | 验收结果 |
| --- | --- | --- |
| N1 | 并发下昵称唯一、限流准确 | 10 线程 × 10 轮：昵称 10/10 轮仅 1 人成功；限流 10/10 轮仅 1 次成功 |
| N2 | 发送 P95 ≤100ms，不随历史量增长 | 384 条时 17.68ms，1019 条时 17.92ms |
| N3 | 发送到落 MySQL ≤3 秒 | 抽样 300 条：P50=118ms，P95=188ms |
| N4 | 清空 Redis 后可脚本重建，差异为 0 | 重建后差异 0，热窗口 200 条，昵称 16 个 |

### 1.3 交付物

| 编号 | 要求 | 完成情况 |
| --- | --- | --- |
| D1 | GitHub 仓库、README、.gitignore、≥6 次提交 | 已推送至 https://github.com/zwb123-spec/2024103051121-zwb-chatroom ；本地与远程 `main` 一致，13 次有意义提交，README/.gitignore 齐全 |
| D2 | 建库建表脚本可直接执行 | `sql/schema.sql` + `scripts/init_db.py` |
| D3 | 架构图、六条数据流向、表与 key 清单、一致性策略 | `docs/architecture.md` |
| D4 | Trae 过程证据 | 已真实采集 Trae 集成终端提交记录（`docs/evidence/01-trae-terminal.png`）、GitHub 仓库首页（`02-github-repo.png`）与 Commits 列表（`03-github-commits.png`）；其余操作过程截图按 `docs/trae-evidence.md` 编号补齐 |

完整的自动验收记录（终端输出与 JSON）见 `docs/test-results.md`、`docs/test-results.json`。

## 二、架构说明

采用**分层单体 + 旁路缓存 + 热冷分层**：

- 视图层（`src/web`）：页面渲染、Cookie、参数收集，不直接连接 Redis/MySQL；
- 实时服务层（`auth_service`、`chat_service`、`presence_service`）：昵称占位、令牌、热窗口读写、限流、在线心跳；
- 持久服务层（`repository`、`history_service`）：账号、历史分页、审计；
- 归档 Worker（`archiver`）：把 Redis 新增消息批量、幂等写入 MySQL；
- Redis 热区：会话、最近 200 条、在线状态、限流标记；
- MySQL 冷区：账号、历史消息、审计。

架构硬性约束落实：

| 约束 | 落实 |
| --- | --- |
| A1 视图层不直连存储 | 视图只调用 service；Redis/MySQL 客户端集中在 infra/repository |
| A2 判断加写入必须单条命令 | `SADD`、`SET NX`、`SET NX EX` |
| A3 Redis 不是唯一数据源 | key 清单标注可重建/易失；重建与对账脚本 |
| A4 说明为什么不能只用 Redis | 唯一性无持久保证、历史内存成本、淘汰策略会删业务事实（详见架构文档第 6 节） |

## 三、数据架构说明

### 3.1 MySQL 表

- `accounts`：昵称主键，`created_at`、`last_login_at`、`status`；昵称唯一约束是账号归属的最终裁决。
- `messages`：`idempotency_key` 唯一、`seq` 唯一、`sent_at` 索引、`(nickname, seq)` 复合索引；`archived_at` 用于统计归档时延。
- `audit_logs`：昵称 + 时间复合索引，动作限定 `login/logout`。

### 3.2 Redis key

昵称集合、会话令牌、单点会话、热消息窗口、待归档队列、处理中队列、在线集合、活跃时间哈希、刷屏标记、消息序号、降级告警、待补写账号集合、归档锁。每个 key 的类型、过期策略、能否重建均在 `docs/architecture.md` 第 4 节登记。

### 3.3 六条数据流向（摘要）

1. **登录**：`SADD` 占位 → `SET NX` 单点会话 → 写令牌与在线状态 → MySQL 账号/审计；MySQL 失败时进入待补写集合。
2. **发送**：校验 → `SET NX EX` 限流 → `INCR seq` → 管道 `LPUSH hot + LTRIM + LPUSH pending` → 立即返回；Worker 异步落库。
3. **读热消息**：`LRANGE hot 0 19`；为空且无积压时用 Lua 原子回填最近 200 条。
4. **读历史**：只读 MySQL，`seq` 游标分页，不把冷数据灌回内存。
5. **在线与登出**：每次请求刷新 `online/active`；后台清理 10 分钟无活动成员；登出清理令牌、会话、在线状态并写审计。
6. **故障**：MySQL 停机时实时聊天不受影响、历史接口明确 503；Redis 清空后脚本重建并以对账差异 0 验收。

## 四、测试与结果

### 4.1 测试环境

| 项目 | 配置 |
| --- | --- |
| 操作系统 | Windows |
| Python / Flask | 3.12.10 / 2.3.3 |
| MySQL | 8.0.44（InnoDB，utf8mb4） |
| Redis | 5.0.14.1（默认 RDB，`appendonly no`） |
| 测试工具 | `scripts/e2e_acceptance.py`（requests + 多线程） |

### 4.2 结果

`python scripts/e2e_acceptance.py --reset --write` 结果为 **11/11 通过**，关键指标：

| 指标 | 数值 |
| --- | --- |
| 发送 P95（约 384 条历史） | 17.68 ms |
| 发送 P95（1019 条历史） | 17.92 ms |
| 归档时延 P50 / P95 | 118 ms / 188 ms |
| 重建后两库差异 | 0 |
| 热窗口长度 | 200 |

分析：

- 发送路径只有 3 次 Redis 往返（限流、序号、管道写），P95 在 18ms 左右，且历史量从 384 条增至 1019 条时基本不变，说明热窗口容量固定、读路径不受历史量影响；
- 归档时延 P95 为 188ms，远低于 3 秒要求；正常运行时 `pending + processing` 为 0，异步落库的丢失窗口接近 0；
- 清空 Redis 后重建，昵称集合、热窗口消息与顺序、积压数量全部一致，差异为 0。

### 4.3 MySQL 故障注入（手工验证）

| 步骤 | 实测结果 |
| --- | --- |
| 停止 MySQL 后登录 | 302，登录成功（降级放行） |
| 停止 MySQL 后发送消息 | 201，响应 `degraded=true` |
| 停止 MySQL 后查询历史 | 503 `storage_unavailable`，有明确中文提示 |
| 停止 MySQL 后健康检查 | `mysql=false`、`redis=true` |
| 重启 MySQL 后 | 健康检查恢复，归档补写，账号补偿线程补写昵称，对账差异 0 |

## 五、问题与改进

| 问题 | 现象 | 原因 | 处理 |
| --- | --- | --- | --- |
| 热窗口重建顺序错误 | 重建后首条不是最新消息，对账 `order_mismatch=true` | `RPUSH` 与 `ORDER BY seq DESC` 组合方向理解错误 | 改为按 seq 倒序依次 `RPUSH`，对账差异归零 |
| 归档锁饥饿 | 重建脚本等待 10 秒仍拿不到锁 | Worker 持锁执行阻塞式 `BRPOPLPUSH` 1 秒，锁几乎一直被占用 | 等待改为非阻塞轮询 + 短休眠，锁只在批量归档期间持有 |
| 降级登录账号缺失 | MySQL 恢复后 `nickname_only_in_redis` 非空 | 登录降级放行后账号落库失败，没有补偿 | 增加 `chat:pending:accounts` 与账号补偿线程，启动时全量核对 |
| `BRPOPLPUSH timeout=0` 触发 socket 超时 | 对账脚本读取队列时报 `TimeoutError` | 0 表示永久阻塞，与 2 秒 socket 超时冲突 | 非阻塞场景改用 `RPOPLPUSH` |
| 本地 Redis 共用实例 key 冲突 | 热窗口混入其它项目的消息结构 | 多个项目共用 DB 0 且前缀相同 | 通过 `REDIS_DB` 使用独立数据库隔离 |

后续改进：

1. 轮询改为 WebSocket/SSE，降低 2 秒延迟与无效请求；
2. Redis 开启 AOF（everysec），把进程级丢失窗口压到 1 秒内；
3. 开发服务器替换为 Waitress/Gunicorn，并把归档 Worker 拆为独立进程；
4. 增加归档积压、同步延迟、在线人数的监控指标与告警；
5. 历史分页支持按昵称过滤，利用 `(nickname, seq)` 复合索引。

## 六、Trae 使用记录

- 使用 Trae 打开项目根目录，在内置终端完成虚拟环境创建、依赖安装、建表、启动与验收脚本执行；
- 使用 Trae 的 AI 对话分析报错（归档锁超时、`BRPOPLPUSH` 超时、热窗口顺序错误），按建议修改后重新运行验收；
- 使用源代码管理面板按功能拆分提交，提交信息采用 `feat:` / `fix:` / `docs:` 前缀；
- 过程截图按 `docs/trae-evidence.md` 的编号补齐，包括编辑器、终端、源代码管理面板、GitHub 仓库页与 AI 对话记录。

## 附：复现命令

```bash
pip install -r requirements.txt
python scripts/init_db.py
python run.py

# 另开终端
python scripts/e2e_acceptance.py --reset --write
python scripts/reconcile.py
python scripts/rebuild_redis.py
```
