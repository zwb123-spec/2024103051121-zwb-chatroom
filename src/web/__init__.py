"""视图层公共能力：Cookie 读取与登录校验，不直接触碰任何存储客户端。"""
from functools import wraps

from flask import current_app, g, jsonify, redirect, request, url_for

from src.container import Container

COOKIE_NAME = "chat_token"


def get_container() -> Container:
    return current_app.extensions["container"]


def current_nickname():
    token = request.cookies.get(COOKIE_NAME)
    return get_container().auth.verify(token)


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        nickname = current_nickname()
        if not nickname:
            if request.path.startswith("/api/"):
                return jsonify({"error": "登录已过期，请重新登录", "code": "unauthorized"}), 401
            return redirect(url_for("web.login"))
        g.nickname = nickname
        # 每次访问都刷新在线心跳与令牌滑动过期时间
        get_container().presence.touch(nickname)
        return view(*args, **kwargs)

    return wrapper
