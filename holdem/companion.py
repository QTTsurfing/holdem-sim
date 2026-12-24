"""Local static server for the offline-first Mobile PWA companion (docs/)."""
import functools
import os
import socket
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

DOCS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "docs"))


def _lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return None


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def serve_companion(host="0.0.0.0", port=8765):
    """Serve docs/ as a local HTTP server for desktop or mobile LAN access."""
    if not os.path.isdir(DOCS_DIR):
        raise FileNotFoundError(f"Companion assets not found at {DOCS_DIR}")
    handler = functools.partial(_QuietHandler, directory=DOCS_DIR)
    httpd = ThreadingHTTPServer((host, port), handler)
    httpd.daemon_threads = True
    print(f"德州理性副驾已启动（离线纯前端引擎，零 API 延迟）：", flush=True)
    print(f"  本机访问：http://127.0.0.1:{port}", flush=True)
    if host in ("0.0.0.0", "::"):
        ip = _lan_ip()
        if ip:
            print(f"  手机同 Wi-Fi 访问：http://{ip}:{port}", flush=True)
    print("按 Ctrl+C 停止服务。", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。", flush=True)
    finally:
        httpd.server_close()
