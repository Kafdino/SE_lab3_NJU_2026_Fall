"""Start the hotel application on the loopback interface."""

import argparse
import os
import subprocess
import webbrowser
from pathlib import Path

from werkzeug.serving import make_server

from hotel import create_app
from hotel.demo import seed_demo


def main():
    parser = argparse.ArgumentParser(description="静潮 · 酒店预订")
    parser.add_argument("--db", type=Path, help="指定 SQLite 数据库路径")
    parser.add_argument("--port", type=int, default=5050)
    parser.add_argument("--desktop", action="store_true", help="在独立窗口打开本地应用")
    args = parser.parse_args()
    app = create_app(args.db)
    if seed_demo(app.config["DATABASE"]):
        print("已初始化本地演示账号与未来 90 天房态。", flush=True)
    with make_server("127.0.0.1", args.port, app, threaded=True) as server:     #允许并发请求。后续SQLite写锁的设计需要
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"{url}  (Ctrl+C 退出)", flush=True)
        if args.desktop:
            edge = (
                Path(os.environ.get("ProgramFiles(x86)", ""))
                / "Microsoft/Edge/Application/msedge.exe"
            )
            if edge.is_file():
                subprocess.Popen([str(edge), f"--app={url}"])
            else:
                webbrowser.open(url)
        server.serve_forever()


if __name__ == "__main__":
    main()
