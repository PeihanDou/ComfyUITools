"""
ComfyUI 批量任务管理工具 —— 网页服务器入口
===========================================
启动基于 Python 标准库 http.server 的轻量网页服务器，
为 WebUI 前端提供静态文件服务 + REST API 后端。

用法：
    python webui.py [--port 8000] [--host 127.0.0.1]

依赖：
    仅标准库（http.server / urllib / json），无需第三方包。

页面地址：
    打开浏览器访问 http://127.0.0.1:8000/
"""

import argparse
import json
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# 确保可以导入同目录的 webui_backend
BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

import webui_backend
from webui_backend import process_req

FRONTEND_DIR = BASE_DIR / "webui_frontend"


class ApiHandler(BaseHTTPRequestHandler):
    """统一处理静态文件与 /api 路由。"""

    def _send_json(self, obj: dict, status: int = 200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_static(self, path_str: str):
        """
        提供前端静态文件服务。
        将 URL 路径映射到 FRONTEND_DIR 下的文件；默认返回 index.html。
        """
        rel = path_str
        if rel.startswith("/"):
            rel = rel[1:]
        rel = rel.split("?")[0]
        resolved = (FRONTEND_DIR / rel).resolve()
        if not str(resolved).startswith(str(FRONTEND_DIR.resolve())):
            self._send_json({"error": "非法路径"}, 403)
            return

        if resolved.is_dir() or not resolved.exists():
            if rel in ("", "index.html"):
                resolved = FRONTEND_DIR / "index.html"
            else:
                self._send_json({"error": f"文件不存在: {rel}"}, 404)
                return

        ext = resolved.suffix.lower()
        mime_map = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".gif": "image/gif",
            ".svg": "image/svg+xml",
            ".ico": "image/x-icon",
            ".woff": "font/woff",
            ".woff2": "font/woff2",
            ".ttf": "font/ttf",
        }
        content_type = mime_map.get(ext, "application/octet-stream")

        try:
            with open(resolved, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except FileNotFoundError:
            self._send_json({"error": f"文件不存在: {rel}"}, 404)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0) or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {}

    def _dispatch_api(self, method: str, path: str):
        body = self._read_json_body() if method in ("POST", "PUT") else None
        try:
            resp, status = process_req(method, path, body)
        except Exception as e:
            resp = {"error": f"内部错误: {e}"}
            status = 500
        self._send_json(resp, status)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/api/"):
            api_path = path[len("/api/"):]
            self._dispatch_api("GET", api_path)
        else:
            self._send_static(path)

    def do_POST(self):
        path = self.path.split("?")[0]
        if path.startswith("/api/"):
            api_path = path[len("/api/"):]
            self._dispatch_api("POST", api_path)
        else:
            self._send_json({"error": "POST 仅支持 /api 路由"}, 404)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def log_message(self, format, *args):
        sys.stderr.write(f"[{self.log_date_time_string()}] {format % args}\n")


def ensure_frontend():
    """检查前端目录是否存在；若不存在则给出友好提示。"""
    if not FRONTEND_DIR.exists():
        print(f"[警告] 前端目录不存在: {FRONTEND_DIR}")
        print("        请确认 webui_frontend/index.html 等文件存在。")
        return False
    return True


def main():
    parser = argparse.ArgumentParser(description="ComfyUI 批量任务管理 WebUI")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=8000, help="监听端口（默认 8000）")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    args = parser.parse_args()

    ensure_frontend()

    server = ThreadingHTTPServer((args.host, args.port), ApiHandler)
    print("=" * 60)
    print("  ComfyUI 批量任务管理工具 WebUI")
    print("=" * 60)
    print(f"  服务地址:   http://{args.host}:{args.port}/")
    print(f"  ComfyUI地址: {webui_backend.COMFYUI_HOST}")
    print(f"  前端目录:   {FRONTEND_DIR}")
    print("  按 Ctrl+C 停止服务")
    print("=" * 60)

    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(f"http://{args.host}:{args.port}/")).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止服务...")
        server.server_close()


if __name__ == "__main__":
    main()

