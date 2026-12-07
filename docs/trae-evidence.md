# Trae 过程证据与答辩记录

> 本文件用于登记实训过程中的截图与 AI 对话记录编号，答辩前按顺序补齐。
> 截图统一放在 `docs/evidence/` 目录，按 `编号-内容.png` 命名。

## 0. 已采集的真实截图

| 编号 | 内容 | 文件 | 采集说明 |
| --- | --- | --- | --- |
| E1 | Trae 集成终端显示 chatroom 的提交记录（截图时为 12 条） | [01-trae-terminal.png](evidence/01-trae-terminal.png) | 2026-12-07 在本机 Trae CN 中真实截取；终端位于 `chatroom` 目录，执行 `git log --oneline -12`；截图后又追加了文档提交，当前提交数以 `git log` 为准 |
| E2 | GitHub 仓库首页 | [02-github-repo.png](evidence/02-github-repo.png) | 2026-12-07 推送成功后在 Microsoft Edge 中真实截取；可见仓库名 `2024103051121-zwb-chatroom`、Public、`main` 分支、`docs/scripts/sql/src`、README |
| E3 | GitHub Commits 提交列表 | [03-github-commits.png](evidence/03-github-commits.png) | 2026-12-07 真实截取 `commits/main`；可见 `docs:` / `fix:` / `feat:` 前缀提交，数量满足 ≥6 次要求 |

> 说明：E1~E3 均为真实运行截图，未做内容拼接或修改；图中出现本机路径与浏览器标签页属于正常现象。

## 00. GitHub 推送记录（已完成）

- 仓库地址：https://github.com/zwb123-spec/2024103051121-zwb-chatroom
- 2026-12-07 已执行 `git push -u origin main`，输出 `* [new branch] main -> main`，并通过 `git ls-remote origin` 确认远程 `refs/heads/main` 与本地 HEAD 一致。
- 本机因访问 GitHub 需要代理，仓库本地配置为 `http.proxy=http://127.0.0.1:10808`；该配置只写入 `.git/config`，不影响提交内容，换机时按自身网络环境调整。
- E2、E3 已采集；E4（终端推送输出）可在答辩前于 Trae 终端再执行一次 `git push`（显示 `Everything up-to-date`）并截图为 `evidence/04-github-push.png`。

![GitHub 仓库首页](evidence/02-github-repo.png)

![GitHub 提交列表](evidence/03-github-commits.png)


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
| 17 | GitHub | 仓库首页、提交列表、最后一次推送截图 | `evidence/02-github-repo.png`、`evidence/03-github-commits.png`（E4 推送输出可选补） |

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
