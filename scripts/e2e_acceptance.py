"""端到端验收集：覆盖指导书 F1~F7、N1~N4。

用法（在项目根目录执行，先启动 Redis、MySQL 与 Flask 服务）：
    python scripts/e2e_acceptance.py
    python scripts/e2e_acceptance.py --base-url http://127.0.0.1:5050 --write

执行完成后在终端打印验收表；加 --write 时同时生成 docs/test-results.md 与
docs/test-results.json，可直接作为实训报告的“测试与结果”素材。
"""
import argparse
import json
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config import load_settings  # noqa: E402
from src.container import Container  # noqa: E402
from src.infra import keys  # noqa: E402

BASE = "http://127.0.0.1:5050"
RESULTS = []
METRICS = {}


# ---------------------------------------------------------------- 基础工具
def record(case: str, requirement: str, actual: str, passed: bool) -> None:
    RESULTS.append({"case": case, "requirement": requirement, "actual": actual, "passed": passed})
    flag = "PASS" if passed else "FAIL"
    print(f"[{flag}] {case} | {actual}")


def unique(prefix: str) -> str:
    return f"{prefix}_{int(time.time() * 1000) % 10_000_000}_{threading.get_ident() % 1000}"


def new_session() -> requests.Session:
    return requests.Session()


def login(session, nickname: str) -> requests.Response:
    return session.post(f"{BASE}/login", data={"nickname": nickname}, allow_redirects=False, timeout=15)


def logout(session) -> requests.Response:
    return session.post(f"{BASE}/logout", allow_redirects=False, timeout=15)


def send(session, content: str) -> requests.Response:
    return session.post(f"{BASE}/api/messages", json={"content": content}, timeout=15)


def api_messages(session) -> requests.Response:
    return session.get(f"{BASE}/api/messages", timeout=15)


def percentile(values, pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100) * (len(ordered) - 1)))))
    return ordered[idx]


def force_offline(container: Container, nickname: str) -> None:
    """测试辅助：绕过页面直接清理某个昵称的会话与在线状态。"""
    token = container.redis.get(keys.SESSION.format(nickname))
    if token:
        container.redis.delete(keys.TOKEN.format(token))
    container.redis.delete(keys.SESSION.format(nickname))
    container.redis.srem(keys.ONLINE, nickname)
    container.redis.hdel(keys.ACTIVE, nickname)


def send_unique(session, prefix: str, count: int) -> int:
    ok = 0
    for i in range(count):
        resp = send(session, f"{prefix}-{i}-{time.time_ns()}")
        if resp.status_code == 201:
            ok += 1
    return ok


# ---------------------------------------------------------------- F1 昵称登录
def test_f1(container, base_nick):
    nickname = f"f1_{base_nick}"
    barrier = threading.Barrier(10)
    codes = []

    def attempt():
        session = new_session()
        barrier.wait()
        resp = login(session, nickname)
        codes.append(resp.status_code)
        if resp.status_code == 302:
            session.close()

    threads = [threading.Thread(target=attempt) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    with container.mysql_pool.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM accounts WHERE nickname = %s", (nickname,))
        account_rows = int(cur.fetchone()["n"])

    success = codes.count(302)
    record(
        "F1 昵称登录",
        "并发 10 次登录同一昵称仅 1 次成功，账号表仅 1 行",
        f"并发 10 次成功 {success} 次，状态码分布 {sorted(codes)}，账号表 {account_rows} 行",
        success == 1 and account_rows == 1,
    )
    force_offline(container, nickname)


# ---------------------------------------------------------------- F2 会话保持
def test_f2(container, nickname):
    session = new_session()
    login(session, nickname)
    token = session.cookies.get("chat_token")
    page_before = session.get(f"{BASE}/chat", allow_redirects=False, timeout=15)
    container.redis.delete(keys.TOKEN.format(token))
    page_after = session.get(f"{BASE}/chat", allow_redirects=False, timeout=15)
    redirected = page_after.status_code == 302 and "/login" in page_after.headers.get("Location", "")
    record(
        "F2 会话保持",
        "删除令牌后访问聊天室应跳回登录页",
        f"删除前 {page_before.status_code}，删除后 {page_after.status_code} -> {page_after.headers.get('Location')}",
        page_before.status_code == 200 and redirected,
    )
    force_offline(container, nickname)
    session.close()


# ---------------------------------------------------------------- F3 首屏消息
def test_f3(session):
    send_unique(session, "f3", 30)
    resp = api_messages(session)
    data = resp.json()
    messages = data.get("messages", [])
    seqs = [m["seq"] for m in messages]
    fields_ok = all({"nickname", "content", "ts"} <= set(m) for m in messages)
    record(
        "F3 首屏消息",
        "进入聊天室显示最近 20 条（昵称、内容、时间）",
        f"接口返回 {len(messages)} 条，字段完整={fields_ok}，序号递增={seqs == sorted(seqs)}",
        resp.status_code == 200 and len(messages) == 20 and fields_ok,
    )


# ---------------------------------------------------------------- F4 发送与限流
def test_f4(session):
    content = f"f4-flood-{time.time_ns()}"
    first = send(session, content)
    second = send(session, content)
    payload = second.json() if second.status_code == 429 else {}
    retry_after = payload.get("retry_after", 0)
    too_long = send(session, "x" * 501)
    record(
        "F4 发送与限流",
        "≤500 字；同一昵称 120 秒内重复内容被拒并提示剩余秒数",
        f"首次 {first.status_code}，重复 {second.status_code}，剩余 {retry_after}s，超长 {too_long.status_code}",
        first.status_code == 201
        and second.status_code == 429
        and 1 <= retry_after <= 120
        and too_long.status_code == 400,
    )


# ---------------------------------------------------------------- F5 在线用户
def test_f5(container, nick_a, nick_b):
    session_a = new_session()
    session_b = new_session()
    login(session_a, nick_a)
    login(session_b, nick_b)
    api_messages(session_a)
    api_messages(session_b)
    data = api_messages(session_a).json()
    both_online = nick_a in data["online"] and nick_b in data["online"]
    count_before = data["online_count"]

    logout(session_b)
    data_after = api_messages(session_a).json()
    gone_after_logout = nick_b not in data_after["online"] and data_after["online_count"] < count_before

    # 模拟 B 重新登录后 10 分钟无活动，触发清理
    login(session_b, nick_b)
    api_messages(session_b)
    container.redis.hset(keys.ACTIVE, nick_b, time.time() - (container.settings.idle_timeout + 60))
    container.presence.cleanup()
    data_timeout = api_messages(session_a).json()
    gone_after_idle = nick_b not in data_timeout["online"]

    record(
        "F5 在线用户与登出",
        "在线人数/列表正确，登出消失，10 分钟无活动视为离线",
        f"双人在线={both_online}（{count_before} 人），登出后消失={gone_after_logout}，超时清理={gone_after_idle}",
        both_online and gone_after_logout and gone_after_idle,
    )
    logout(session_a)
    force_offline(container, nick_a)
    force_offline(container, nick_b)
    session_a.close()
    session_b.close()


# ---------------------------------------------------------------- F6 历史翻页
def test_f6(session):
    send_unique(session, "f6", 45)
    before = None
    seen = []
    pages = 0
    has_more_final = True
    ok = True
    while pages < 100:
        params = {"limit": 20}
        if before is not None:
            params["before_seq"] = before
        resp = session.get(f"{BASE}/api/history", params=params, timeout=15)
        if resp.status_code != 200:
            ok = False
            break
        data = resp.json()
        msgs = data["messages"]
        if len(msgs) > 20:
            ok = False
        seqs = [m["seq"] for m in msgs]
        if seqs != sorted(seqs):
            ok = False
        seen.extend(seqs)
        pages += 1
        before = data.get("next_before_seq")
        has_more_final = data["has_more"]
        if not data["has_more"]:
            break
    unique_seqs = len(seen) == len(set(seen))
    record(
        "F6 历史翻页",
        "每页 20 条，可向前翻，到最早一页有明确提示，不重不漏",
        f"共翻 {pages} 页、{len(seen)} 条，无重复={unique_seqs}，最后一页 has_more={has_more_final}",
        ok and unique_seqs and has_more_final is False and len(seen) >= 45,
    )


# ---------------------------------------------------------------- F7 容量控制
def test_f7(container, session):
    # 按验收要求先发 300 条，再检查热窗口容量与冷热边界
    send_unique(session, "f7", 300)
    container.maintenance.drain_archive()
    hot_size = container.redis.llen(keys.HOT)
    hot_raw = container.redis.lrange(keys.HOT, 0, -1)
    hot_seqs = [json.loads(item)["seq"] for item in hot_raw]
    oldest_hot = min(hot_seqs) if hot_seqs else 0
    with container.mysql_pool.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n, MIN(seq) AS min_seq FROM messages")
        row = cur.fetchone()
    db_count = int(row["n"])
    db_min = int(row["min_seq"] or 0)
    older_exists = db_min < oldest_hot
    record(
        "F7 容量控制",
        "热窗口不超过 200 条，更早消息只能从 MySQL 查",
        f"热窗口 {hot_size} 条，MySQL 共 {db_count} 条，存在早于热窗口的历史={older_exists}",
        hot_size == 200 and db_count > hot_size and older_exists,
    )


# ---------------------------------------------------------------- N1 并发正确性
def test_n1(container, base_nick):
    rounds = 10
    nick_ok_rounds = 0
    for r in range(rounds):
        nickname = f"n1_{base_nick}_{r}"
        barrier = threading.Barrier(10)
        codes = []

        def attempt():
            session = new_session()
            barrier.wait()
            resp = login(session, nickname)
            codes.append(resp.status_code)
            if resp.status_code == 302:
                session.close()

        threads = [threading.Thread(target=attempt) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        if codes.count(302) == 1:
            nick_ok_rounds += 1
        force_offline(container, nickname)

    session = new_session()
    login(session, f"n1_flood_{base_nick}")
    flood_ok_rounds = 0
    for r in range(rounds):
        content = f"n1-flood-{r}-{time.time_ns()}"
        barrier = threading.Barrier(10)
        codes = []

        def attempt():
            barrier.wait()
            resp = requests.post(
                f"{BASE}/api/messages",
                json={"content": content},
                cookies=session.cookies.get_dict(),
                timeout=15,
            )
            codes.append(resp.status_code)

        threads = [threading.Thread(target=attempt) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        if codes.count(201) == 1 and codes.count(429) == 9:
            flood_ok_rounds += 1

    logout(session)
    force_offline(container, f"n1_flood_{base_nick}")
    record(
        "N1 并发正确性",
        "10 线程 × 10 轮：昵称唯一、限流准确",
        f"昵称竞争 {nick_ok_rounds}/{rounds} 轮仅 1 人成功；限流 {flood_ok_rounds}/{rounds} 轮仅 1 次成功",
        nick_ok_rounds == rounds and flood_ok_rounds == rounds,
    )


# ---------------------------------------------------------------- N2 响应时间
def test_n2(container, session, nickname):
    baseline_total = container.messages.count()

    def measure(count: int):
        latencies = []
        for i in range(count):
            started = time.perf_counter()
            resp = send(session, f"n2-{i}-{time.time_ns()}")
            elapsed = (time.perf_counter() - started) * 1000
            if resp.status_code == 201:
                latencies.append(elapsed)
        return latencies

    early = measure(100)
    early_p95 = percentile(early, 95)

    total = container.messages.count()
    target = 1000
    if total < target:
        send_unique(session, "bulk", target - total)
    # 等待归档追平，使历史量真实达到 1000+
    deadline = time.time() + 20
    while time.time() < deadline:
        if container.redis.llen(keys.PENDING) == 0 and container.redis.llen(keys.PROCESSING) == 0:
            break
        time.sleep(0.2)
    total_after = container.messages.count()

    late = measure(200)
    late_p95 = percentile(late, 95)
    METRICS["n2_send_p95_early_ms"] = round(early_p95, 2)
    METRICS["n2_send_p95_after_1000_ms"] = round(late_p95, 2)
    METRICS["message_total_for_n2"] = total_after
    record(
        "N2 响应时间",
        "发送接口 P95 ≤ 100ms，且不随历史量增长",
        f"约 {baseline_total} 条时 P95={early_p95:.2f}ms；{total_after} 条时 P95={late_p95:.2f}ms",
        early_p95 <= 100 and late_p95 <= 100,
    )


# ---------------------------------------------------------------- N3 落地时延
def test_n3(container):
    deadline = time.time() + 20
    while time.time() < deadline:
        pending = container.redis.llen(keys.PENDING)
        processing = container.redis.llen(keys.PROCESSING)
        if pending == 0 and processing == 0:
            break
        time.sleep(0.2)
    lag = container.messages.archive_lag_ms(300)
    p50 = percentile(lag, 50)
    p95 = percentile(lag, 95)
    METRICS["n3_archive_lag_p50_ms"] = round(p50, 1)
    METRICS["n3_archive_lag_p95_ms"] = round(p95, 1)
    record(
        "N3 落地时延",
        "消息从发送到出现在 MySQL 不超过 3 秒",
        f"抽样 {len(lag)} 条：P50={p50:.1f}ms，P95={p95:.1f}ms",
        len(lag) > 0 and p95 <= 3000,
    )


# ---------------------------------------------------------------- N4 可恢复性
def test_n4(container):
    pending = container.redis.llen(keys.PENDING)
    container.maintenance.drain_archive()

    # 模拟 Redis 整体被清空，再用脚本重建
    container.redis.flushdb()
    report = container.maintenance.rebuild()
    METRICS["n4_rebuild_diff"] = report["diff_count"]
    METRICS["n4_hot_rebuilt"] = report["redis_hot_count"]
    METRICS["n4_nickname_rebuilt"] = report["redis_nickname_count"]
    record(
        "N4 可恢复性",
        "清空 Redis 后脚本重建，重建后与 MySQL 差异为 0",
        f"清空前积压 {pending} 条；重建后差异 {report['diff_count']}，热窗口 {report['redis_hot_count']} 条，昵称 {report['redis_nickname_count']} 个",
        report["consistent"],
    )


# ---------------------------------------------------------------- 报告输出
def print_summary(write: bool) -> None:
    total = len(RESULTS)
    passed = sum(1 for item in RESULTS if item["passed"])
    print("\n" + "=" * 78)
    print(f"验收结果：{passed}/{total} 通过")
    print("=" * 78)
    for item in RESULTS:
        print(f"{'PASS' if item['passed'] else 'FAIL'}  {item['case']:<14} {item['actual']}")

    if not write:
        return

    docs = ROOT / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "# 项目一 端到端验收结果",
        "",
        f"- 执行时间：{stamp}",
        f"- 服务地址：{BASE}",
        f"- 结论：{passed}/{total} 通过",
        "",
        "| 编号 / 验收点 | 验收判据 | 实测结果 | 结论 |",
        "| --- | --- | --- | --- |",
    ]
    for item in RESULTS:
        lines.append(
            f"| {item['case']} | {item['requirement']} | {item['actual']} | "
            f"{'通过' if item['passed'] else '未通过'} |"
        )
    if METRICS:
        lines += ["", "## 关键指标", "", "| 指标 | 数值 |", "| --- | --- |"]
        for key, value in METRICS.items():
            lines.append(f"| {key} | {value} |")
    lines += [
        "",
        "> 本文件由 `scripts/e2e_acceptance.py --write` 自动生成，数据来自真实运行，未人工修改。",
    ]
    (docs / "test-results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (docs / "test-results.json").write_text(
        json.dumps({"executed_at": stamp, "results": RESULTS, "metrics": METRICS}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\n已写入 {docs / 'test-results.md'}")


def main() -> int:
    global BASE
    parser = argparse.ArgumentParser(description="聊天室项目端到端验收")
    parser.add_argument("--base-url", default="http://127.0.0.1:5050")
    parser.add_argument("--write", action="store_true", help="生成 docs/test-results.md 与 json")
    parser.add_argument("--reset", action="store_true", help="清空测试库与 Redis 后再执行（仅测试环境使用）")
    args = parser.parse_args()
    BASE = args.base_url.rstrip("/")

    settings = load_settings()
    container = Container(settings)
    if args.reset:
        container.redis.flushdb()
        with container.mysql_pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SET FOREIGN_KEY_CHECKS = 0")
                for table in ("messages", "audit_logs", "accounts"):
                    cur.execute(f"TRUNCATE TABLE {table}")
                cur.execute("SET FOREIGN_KEY_CHECKS = 1")
        print("已清空 chatroom 表与 Redis 测试库")
    health = requests.get(f"{BASE}/healthz", timeout=10)
    if health.status_code != 200:
        print(f"服务健康检查失败：{health.status_code} {health.text}")
        return 2

    base_nick = str(int(time.time()))[-6:]
    session = new_session()
    login(session, f"main_{base_nick}")

    try:
        test_f1(container, base_nick)
        test_f2(container, f"f2_{base_nick}")
        test_f3(session)
        test_f4(session)
        test_f5(container, f"f5a_{base_nick}", f"f5b_{base_nick}")
        test_f6(session)
        test_f7(container, session)
        test_n1(container, base_nick)
        test_n2(container, session, f"main_{base_nick}")
        test_n3(container)
        test_n4(container)
    finally:
        try:
            logout(session)
        except Exception:
            pass
        session.close()
        container.stop_workers()

    print_summary(args.write)
    return 0 if all(item["passed"] for item in RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
