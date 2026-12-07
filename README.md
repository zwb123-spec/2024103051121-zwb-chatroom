# 酒店卡口聊天室（Redis + MySQL）

> 计算机学院 2026-2027-1 本科《酒店卡口基于 NoSQL 数据库检索技术项目实践》项目一
> 班级：24 卓越大数据工程师本科 1 班　姓名：`<填写姓名>`　学号：`<填写学号>`

## 1. 项目简介

50 人以内的内部聊天室：输入昵称即可进入，页面展示最近消息与在线人数；同一昵称同一时刻只允许一个会话，相同内容 120 秒内不能重复发送；内存中的热消息窗口固定为 200 条，更早的消息仍可分页翻查；Redis 或服务重启后，历史消息不会丢失。

项目同时面对“毫秒级实时读写”和“不可丢失的持久事实”两种需求，因此采用 MySQL 8.0 + Redis 5.0 双库协作。

## 2. 架构类型

**分层单体（Layered Monolith）+ 旁路缓存（Cache-Aside）+ 热冷分层存储（Hot-Cold Tiering）**

- Flask 视图层只做渲染与参数收集，不直接连接任何存储；
- 实时服务层把会话、热窗口、在线状态、限流标记放在 Redis；
- 持久服务层把账号、历史消息、审计写入 MySQL；
- 归档 Worker 把 Redis 新增消息批量、幂等地写进 MySQL；
- Redis 是可从 MySQL 重建的加速层，MySQL 是不可替代的持久层。

```mermaid
flowchart LR
    A[浏览器] --> V[Flask 视图层]
    V --> R1[实时服务层]
    V --> R2[持久服务层]
    R1 --> Redis[(Redis 热区)]
    R2 --> MySQL[(MySQL 冷区)]
    Redis --> W[归档 Worker] --> MySQL
    MySQL -->|重建脚本| Redis
```

完整的架构图、六条数据流向、表与 key 清单、一致性与恢复策略见 [docs/architecture.md](docs/architecture.md)。

## 3. 数据架构说明（摘要）

MySQL 三张表：

| 表 | 关键约束 | 作用 |
| --- | --- | --- |
| `accounts` | 昵称主键唯一 | 账号归属的最终裁决 |
| `messages` | 幂等键唯一、seq 唯一、发送时间索引、昵称+seq 复合索引 | 历史消息、游标分页 |
| `audit_logs` | 昵称+时间复合索引、动作 CHECK | 登录/登出审计 |

Redis key（统一前缀 `chat:`）：昵称集合、会话令牌、单点会话、热消息窗口、待归档队列、处理中队列、在线集合、活跃时间哈希、刷屏标记、消息序号、降级告警、归档锁。每个 key 的类型、过期策略、能否重建均在 [docs/architecture.md](docs/architecture.md) 第 4 节登记。

核心边界：最近 200 条消息只在 Redis；更早消息只在 MySQL；消息幂等键在两个库中共用同一值；两库只用昵称做逻辑关联，不建外键、不做跨库 JOIN。

## 4. 目录结构

```
chatroom/
├── README.md                 # 本文件
├── .env.example              # 环境变量模板（复制为 .env）
├── .gitignore                # 忽略 venv、.env、日志、rdb 等
├── requirements.txt          # Python 依赖
├── run.py                    # 本地启动入口
├── sql/
│   └── schema.sql            # 建库建表脚本，可直接执行
├── docs/
│   ├── architecture.md       # 架构与数据架构说明（含六条数据流向）
│   ├── test-results.md       # 自动生成的验收结果
│   └── test-results.json     # 同上的机器可读版本
├── scripts/
│   ├── init_db.py            # 初始化数据库
│   ├── rebuild_redis.py      # 从 MySQL 重建 Redis 并自动对账
│   ├── reconcile.py          # 两库对账
│   └── e2e_acceptance.py     # F1~F7、N1~N4 端到端验收脚本
└── src/
    ├── app.py                # Flask 应用工厂
    ├── container.py          # 依赖装配
    ├── config.py             # 集中配置
    ├── infra/                # Redis / MySQL 连接池、key 常量
    ├── repository/           # MySQL 读写（账号、消息、审计）
    ├── service/              # 实时服务 + 持久服务 + 维护能力
    ├── worker/               # 归档线程、在线清理线程
    └── web/                  # 路由、模板、静态资源
```

## 5. 运行步骤

### 5.1 准备环境

- Python 3.8+、MySQL 8.0+、Redis 5.0+
- 在项目根目录执行：

```bash
python -m venv venv
# Windows
venv\Scripts\activate
# Linux / macOS
source venv/bin/activate

pip install -r requirements.txt
```

### 5.2 配置

```bash
# Windows
copy .env.example .env
# Linux / macOS
cp .env.example .env
```

按本机情况修改 `.env` 中的 MySQL 账号、密码、端口与 Redis 地址。`.env` 已被 `.gitignore` 忽略，**不要提交真实口令**。

### 5.3 初始化数据库

```bash
# 方式一：命令行执行建库脚本
mysql -u root -p < sql/schema.sql

# 方式二：使用 Python 脚本（读取 .env 配置）
python scripts/init_db.py
```

### 5.4 启动

先确保 MySQL 与 Redis 已启动，然后：

```bash
python run.py
```

浏览器访问 `http://127.0.0.1:5000`（端口由 `.env` 的 `APP_PORT` 决定）。打开两个窗口用不同昵称登录，可验证在线人数、消息互通与登出。

> 若 5000 端口被占用，修改 `APP_PORT` 即可；Redis 若与其它项目共用实例，请修改 `REDIS_DB` 使用独立库。

### 5.5 验收与维护命令

```bash
# 端到端验收：F1~F7、N1~N4，自动写 docs/test-results.md
python scripts/e2e_acceptance.py --base-url http://127.0.0.1:5000 --write

# 清空测试库后重新验收（仅测试环境使用）
python scripts/e2e_acceptance.py --reset --write

# 两库对账（差异为 0 时退出码 0）
python scripts/reconcile.py

# 清空 Redis 后从 MySQL 重建，并自动对账
python scripts/rebuild_redis.py
```

## 6. 功能与接口

| 功能 | 路由 | 说明 |
| --- | --- | --- |
| 登录页 | `GET /login` | 昵称 1~32 位，支持中文/字母/数字/_/- |
| 登录提交 | `POST /login` | 原子占位 + 单点会话，令牌写入 HttpOnly Cookie |
| 聊天室 | `GET /chat` | 首屏最近 20 条 + 在线列表 |
| 拉取热消息 | `GET /api/messages` | 读 Redis 热窗口，同时刷新在线心跳 |
| 发送消息 | `POST /api/messages` | ≤500 字，120 秒重复内容限流 |
| 历史分页 | `GET /api/history?before_seq=&limit=` | 只读 MySQL，seq 游标 |
| 登出 | `POST /logout` | 清理令牌、会话、在线状态并写审计 |
| 健康检查 | `GET /healthz` | 返回 Redis/MySQL 可用性与降级标记 |

## 7. 测试与验收结果

验收脚本于 2026-12-07 实际执行，结果 **11/11 通过**，完整记录见 [docs/test-results.md](docs/test-results.md)。

| 编号 | 验收判据 | 实测结果 |
| --- | --- | --- |
| F1 | 并发 10 次登录同一昵称仅 1 次成功，账号表 1 行 | 成功 1 次（1×302、9×409），账号表 1 行 |
| F2 | 删除令牌后访问聊天室跳回登录页 | 删除前 200，删除后 302 → `/login` |
| F3 | 造 30 条后首屏显示 20 条 | 返回 20 条，字段完整 |
| F4 | 重复内容被拒并提示剩余秒数；≤500 字 | 首次 201，重复 429（剩余 120s），501 字 400 |
| F5 | 在线进出正确，10 分钟无活动离线 | 双人在线、登出消失、超时清理均通过 |
| F6 | 连续翻页不重不漏，到最早页有提示 | 4 页 64 条，无重复，末页 `has_more=false` |
| F7 | 热窗口 ≤200，更早消息可从 MySQL 查 | 热窗口 200 条，MySQL 376 条，存在更早历史 |
| N1 | 10 线程 × 10 轮：昵称唯一、限流准确 | 昵称 10/10 轮仅 1 人成功；限流 10/10 轮仅 1 次成功 |
| N2 | 发送 P95 ≤100ms，不随历史量增长 | 384 条时 17.68ms；1019 条时 17.92ms |
| N3 | 发送到落 MySQL ≤3s | 抽样 300 条：P50=118ms，P95=188ms |
| N4 | 清空 Redis 重建后差异为 0 | 差异 0，热窗口 200 条，昵称 16 个 |

## 8. Trae 使用说明与过程证据

### 8.1 全程在 Trae 内完成

1. 用 Trae 打开项目根目录；
2. 在内置终端创建虚拟环境、安装依赖、执行建表与启动命令；
3. 在编辑器内完成编码，允许使用 Trae 的 AI 对话与补全，但代码需能自行解释；
4. 用源代码管理面板完成暂存、提交与推送，提交信息采用 `feat:` / `fix:` / `docs:` / `refactor:` 前缀。

### 8.2 过程证据清单（答辩前补齐截图）

- [ ] Trae 编辑器内项目目录与关键源码截图；
- [ ] Trae 内置终端：创建 venv、安装依赖、`init_db.py`、`run.py` 启动截图；
- [x] Trae 内置终端：`git log --oneline -12` 与提交记录（截图时为 12 次，已采集：[01-trae-terminal.png](docs/evidence/01-trae-terminal.png)）；
- [ ] Trae 内置终端：`e2e_acceptance.py` 11/11 通过的截图；
- [ ] Trae 源代码管理面板：提交记录（不少于 6 次）截图；
- [x] GitHub 仓库首页与提交列表截图（已推送至 [2024103051121-zwb-chatroom](https://github.com/zwb123-spec/2024103051121-zwb-chatroom)，见 [02-github-repo.png](docs/evidence/02-github-repo.png)、[03-github-commits.png](docs/evidence/03-github-commits.png)）；
- [ ] 把报错交给 Trae AI 分析并修复的对话记录截图；
- [ ] 答辩现场双窗口演示：两个昵称在线、发送消息、重复发送被拒、登出后在线人数减少。

![Trae 集成终端与提交记录](docs/evidence/01-trae-terminal.png)

## 9. GitHub 交付要求

- 仓库命名：`班级-学号-姓名-chatroom`，例如 `24大数据1班-2024xxxxxx-张三-chatroom`；
- 目录包含 `README.md`、`src`、`sql`、`docs`、`.gitignore`；
- 提交历史不少于 6 次，信息带 `feat:` / `fix:` / `docs:` / `refactor:` 前缀；
- 推送使用 GitHub 个人访问令牌（PAT），令牌不得写入仓库；
- 已验证 `.gitignore` 忽略 `venv/`、`.env`、`__pycache__/`、日志与 `*.rdb`。

本地仓库已初始化并包含 10 次以上有意义提交（不少于 6 次），只需关联远程仓库并推送：

```bash
# 先把提交作者改成本人信息（可选，但建议）
git config user.name "你的姓名"
git config user.email "你的GitHub邮箱"

git remote add origin https://github.com/<你的账号>/<班级-学号-姓名-chatroom>.git
git branch -M main
git push -u origin main
```

若需要把已有提交的作者统一改为本人，可执行：

```bash
git rebase --root --exec "git commit --amend --no-edit --reset-author"
```

## 10. 设计说明与注意事项

- **为什么 Redis 不能作为唯一数据源**：唯一性需要持久且可审计的约束、历史消息需要低成本长期保存、Redis 内存有限且会触发淘汰。详见架构文档第 6 节。
- **重建时机**：`rebuild_redis.py` 会删除并重建热窗口，应低峰期执行，避免与大量实时写入交叉。
- **令牌不可重建**：清空 Redis 后所有用户需重新登录，这是安全设计，不是缺陷。
- **降级提示**：MySQL 不可用时页面顶部显示提示，实时聊天不受影响；恢复后归档自动追平。
