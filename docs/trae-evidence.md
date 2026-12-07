# Trae 过程证据与答辩记录

> 本文件用于登记实训过程中的截图与 AI 对话记录编号，答辩前按顺序补齐。
> 截图统一放在 `docs/evidence/` 目录，按 `编号-内容.png` 命名。

## 0. 已采集的真实截图

| 编号 | 内容 | 文件 | 采集说明 |
| --- | --- | --- | --- |
| E1 | Trae 集成终端显示 chatroom 的提交记录（截图时为 12 条） | [01-trae-terminal.png](evidence/01-trae-terminal.png) | 2026-12-07 在本机 Trae CN 中真实截取；终端位于 `chatroom` 目录，执行 `git log --oneline -12`；截图后又追加了文档提交，当前提交数以 `git log` 为准 |

> 说明：E1 是真实运行截图，未做内容拼接或修改；图中出现本机路径属于正常现象。

## 00. GitHub 截图待办（需要本人推送后补）

当前本地仓库 **尚未关联远程仓库**（`git remote -v` 输出为空），因此还没有可截取的 GitHub 页面。不能用 AI 生成或伪造 GitHub 页面，否则报告过程证据按 0 分处理。

先确认自己是否已有仓库：

1. 在本机打开 GitHub，点击右上角头像 → **Your repositories**，查找是否存在 `班级-学号-姓名-chatroom` 仓库；
2. 或在项目根目录执行 `git remote -v`，有 `origin` 才说明已关联远程仓库。

还没有仓库时，按 README 第 9 节执行：

```bash
git remote add origin https://github.com/<你的账号>/<班级-学号-姓名-chatroom>.git
git branch -M main
git push -u origin main
```

推送成功后补三张截图，放入 `docs/evidence/`：

| 编号 | 内容 | 建议文件名 |
| --- | --- | --- |
| E2 | 仓库首页（能看到仓库名、README、目录） | `02-github-repo.png` |
| E3 | 提交列表（Commits 页面，≥6 条提交） | `03-github-commits.png` |
| E4 | 本地 `git remote -v` 与 `git push` 成功输出（终端截图即可） | `04-github-push.png` |


## 1. 环境搭建（4 课时）

| 序号 | 证据 | 说明 | 文件 |
| --- | --- | --- | --- |
| 1 | 项目目录 | Trae 中打开项目根目录，显示 `src/sql/docs` |  |
| 2 | 虚拟环境 | 内置终端 `python -m venv venv` 与激活 |  |
| 3 | 依赖安装 | `pip install -r requirements.txt` 成功 |  |
| 4 | 建库建表 | `python scripts/init_db.py` 输出初始化完成 |  |
| 5 | 双库启动 | MySQL、Redis 客户端连接成功 |  |

## 2. 登录、在线与限流（8 课时）

| 序号 | 证据 | 说明 | 文件 |
| --- | --- | --- | --- |
| 6 | 登录页 | 昵称校验、错误提示 |  |
| 7 | 双窗口在线 | 两个昵称同时在线，人数正确 |  |
| 8 | 并发登录 | 10 线程登录同一昵称，仅 1 次成功 |  |
| 9 | 重复消息 | 120 秒内相同内容被拒，提示剩余秒数 |  |
| 10 | AI 调试记录 | 把报错贴给 Trae AI，按建议修复 |  |

## 3. 聊天、归档与提交（8 课时）

| 序号 | 证据 | 说明 | 文件 |
| --- | --- | --- | --- |
| 11 | 聊天页 | 最近 20 条、历史翻页、到最早页提示 |  |
| 12 | 热窗口 | `LLEN chat:hot` 为 200 |  |
| 13 | 归档时延 | `SELECT ... archived_at - sent_at` 抽样 |  |
| 14 | 清空重建 | `rebuild_redis.py` 输出差异 0 |  |
| 15 | 对账 | `reconcile.py` 输出差异 0 |  |
| 16 | 源码管理 | Trae 源代码管理面板提交记录（≥6 次） | `evidence/01-trae-terminal.png`（终端提交记录已采集，源代码管理面板可再补一张） |
| 17 | GitHub | 仓库首页、提交列表、最后一次推送截图 | 待推送后按第 00 节补 E2~E4 |

## 4. 答辩自述提纲（5 分钟）

1. 场景与矛盾：实时性 vs 持久性，为什么引入双库；
2. 架构：分层单体 + 旁路缓存 + 热冷分层，各层职责与禁止事项；
3. 关键实现：SADD 原子占位、SET NX 单点会话、SET NX EX 限流、LTRIM 控长、RPOPLPUSH + 幂等键归档；
4. 故障与恢复：MySQL 停机降级、Redis 清空重建、差异为 0；
5. 数据：F1~F7、N1~N4 实测结果（引用 `docs/test-results.md`）；
6. 反思：同步写 Redis 的边界、归档丢失窗口、后续可改进点（WebSocket、AOF、监控）。

## 5. 现场演示清单（2~3 项）

- [ ] 两个浏览器窗口用不同昵称登录，展示在线人数与消息互通；
- [ ] 120 秒内重复发送相同内容，展示 429 与剩余秒数；
- [ ] 连续翻页到最早一页，展示提示；
- [ ] 执行 `python scripts/reconcile.py`，展示差异为 0。
