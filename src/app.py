"""Flask 应用工厂：装配容器、注册蓝图与统一异常处理。"""
import atexit
import logging
from pathlib import Path
from typing import Optional

from flask import Flask, jsonify, render_template, request

from src.config import Settings, load_settings
from src.container import Container
from src.service.errors import FloodLimited, ServiceError


def create_app(settings: Optional[Settings] = None) -> Flask:
    """创建并装配 Flask 应用，让路由只通过容器访问业务服务。"""
    settings = settings or load_settings()
    base_dir = Path(__file__).resolve().parent

    app = Flask(
        "chatroom",
        template_folder=str(base_dir / "web" / "templates"),
        static_folder=str(base_dir / "web" / "static"),
        static_url_path="/static",
    )
    app.config["SECRET_KEY"] = settings.secret_key
    app.json.ensure_ascii = False

    container = Container(settings)
    app.extensions["container"] = container

    from src.web.views import bp

    app.register_blueprint(bp)

    @app.errorhandler(ServiceError)
    def handle_service_error(exc: ServiceError):
        """视图层不感知存储细节，只把服务异常翻译成页面或 JSON。"""
        if request.path.startswith("/api/"):
            payload = {"error": exc.message, "code": exc.code}
            if isinstance(exc, FloodLimited):
                payload["retry_after"] = exc.retry_after
            return jsonify(payload), exc.http_status
        return (
            render_template("error.html", status=exc.http_status, message=exc.message),
            exc.http_status,
        )

    @app.errorhandler(404)
    def handle_not_found(_):
        if request.path.startswith("/api/"):
            return jsonify({"error": "接口不存在", "code": "not_found"}), 404
        return render_template("error.html", status=404, message="页面不存在"), 404

    if settings.enable_workers:
        container.start_workers()
        atexit.register(container.stop_workers)

    return app
