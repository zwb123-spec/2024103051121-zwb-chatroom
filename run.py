"""本地启动入口：直接运行 python run.py。生产环境请使用 WSGI 服务器并只保留一个 Worker 进程内的归档线程。"""
from src.app import create_app

# 本地启动与 WSGI 部署共用同一个应用工厂，保证依赖装配方式一致
app = create_app()

if __name__ == "__main__":
    settings = app.extensions["container"].settings
    app.run(
        host=settings.app_host,
        port=settings.app_port,
        debug=settings.debug,
        threaded=True,
        use_reloader=False,  # 避免 reloader 重复启动归档线程
    )
