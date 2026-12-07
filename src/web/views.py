"""路由层：只做参数收集、调用服务、渲染页面或返回 JSON。"""
from flask import Blueprint, g, jsonify, redirect, render_template, request, url_for

from src.service.errors import ValidationError
from src.web import COOKIE_NAME, current_nickname, get_container, login_required

bp = Blueprint("web", __name__)


@bp.get("/")
def index():
    target = "web.chat" if current_nickname() else "web.login"
    return redirect(url_for(target))


@bp.route("/login", methods=["GET", "POST"])
def login():
    container = get_container()
    if request.method == "GET":
        if current_nickname():
            return redirect(url_for("web.chat"))
        return render_template("login.html")

    nickname = request.form.get("nickname", "")
    try:
        token, _ = container.auth.login(nickname, request.remote_addr)
    except Exception as exc:  # 统一转成页面提示
        status = getattr(exc, "http_status", 400)
        return render_template("login.html", error=str(exc), nickname=nickname), status

    response = redirect(url_for("web.chat"))
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=container.settings.session_ttl,
        httponly=True,
        samesite="Lax",
        path="/",
    )
    return response


@bp.get("/chat")
@login_required
def chat():
    container = get_container()
    messages = list(reversed(container.chat.latest(container.settings.first_screen)))
    online = container.presence.snapshot()
    return render_template(
        "chat.html",
        nickname=g.nickname,
        messages=messages,
        online=online,
        degraded=container.status.mysql_degraded(),
    )


@bp.post("/logout")
@login_required
def logout():
    container = get_container()
    container.auth.logout(request.cookies.get(COOKIE_NAME), request.remote_addr)
    response = redirect(url_for("web.login"))
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@bp.get("/api/messages")
@login_required
def api_messages():
    """读热消息：先读 Redis 热窗口，为空才回源 MySQL 最近 200 条。"""
    container = get_container()
    messages = list(reversed(container.chat.latest(container.settings.first_screen)))
    online = container.presence.snapshot()
    return jsonify(
        {
            "messages": messages,
            "online": online["users"],
            "online_count": online["count"],
            "degraded": container.status.mysql_degraded(),
        }
    )


@bp.post("/api/messages")
@login_required
def api_send_message():
    """发送走 Redis 实时层，接口无需等待 MySQL 异步归档完成。"""
    container = get_container()
    data = request.get_json(silent=True) or {}
    content = data.get("content", request.form.get("content", ""))
    message = container.chat.send(g.nickname, content)
    payload = {"message": message, "degraded": container.status.mysql_degraded()}
    return jsonify(payload), 201


@bp.get("/api/history")
@login_required
def api_history():
    """读历史：直接走 MySQL，按 seq 游标向前翻页。"""
    container = get_container()
    raw_before = request.args.get("before_seq")
    try:
        before_seq = int(raw_before) if raw_before not in (None, "") else None
        limit = int(request.args.get("limit", container.settings.page_size))
    except (TypeError, ValueError):
        raise ValidationError("before_seq 与 limit 必须为整数")
    page = container.history.page(before_seq, limit)
    page["degraded"] = container.status.mysql_degraded()
    return jsonify(page)


@bp.get("/healthz")
def healthz():
    """Redis 故障使实时服务不可用；MySQL 故障单独通过 degraded 暴露。"""
    container = get_container()
    try:
        redis_ok = bool(container.redis.ping())
    except Exception:
        redis_ok = False
    mysql_ok = container.mysql_pool.ping()
    payload = {
        "redis": redis_ok,
        "mysql": mysql_ok,
        "degraded": container.status.mysql_degraded(),
    }
    status = 200 if redis_ok else 503
    return jsonify(payload), status
