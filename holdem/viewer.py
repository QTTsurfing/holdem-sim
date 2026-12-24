"""Live table viewer: stdlib HTTP server + Server-Sent Events (no extra deps).

Viewer(host, port).start() runs in a daemon thread. Call viewer.publish(snapshot_dict)
from the game loop; every connected browser receives it immediately via /events.
"""
import json
import os
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HTML_PATH = os.path.join(os.path.dirname(__file__), "viewer.html")


class Viewer:
    def __init__(self, host="127.0.0.1", port=8765):
        self.host, self.port = host, port
        self.latest = None
        self.clients = []
        self.lock = threading.Lock()

    def publish(self, snapshot):
        data = json.dumps(snapshot, ensure_ascii=False)
        with self.lock:
            self.latest = data
            for q in list(self.clients):
                try:
                    q.put_nowait(data)
                except queue.Full:
                    pass

    def start(self):
        viewer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, ctype, body):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.path = self.path.split("?", 1)[0]
                if self.path in ("/", "/index.html"):
                    with open(HTML_PATH, "rb") as f:
                        self._send(200, "text/html; charset=utf-8", f.read())
                elif self.path == "/state":
                    self._send(200, "application/json; charset=utf-8", (viewer.latest or "{}").encode())
                elif self.path == "/events":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "keep-alive")
                    self.end_headers()
                    q = queue.Queue(maxsize=500)
                    with viewer.lock:
                        viewer.clients.append(q)
                        if viewer.latest:
                            q.put_nowait(viewer.latest)
                    try:
                        while True:
                            try:
                                data = q.get(timeout=15)
                                self.wfile.write(f"data: {data}\n\n".encode())
                            except queue.Empty:
                                self.wfile.write(b": ping\n\n")
                            self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    finally:
                        with viewer.lock:
                            if q in viewer.clients:
                                viewer.clients.remove(q)
                else:
                    self._send(404, "text/plain", b"not found")

        self.httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    @property
    def url(self):
        return f"http://{self.host}:{self.port}"


def build_snapshot(table, kind, info, hero_seat, t0_elapsed, start_stack, hero_decisions, log,
                   time_limit, status="running"):
    """Snapshot of the table for the browser. Opponent hole cards hidden unless revealed at showdown."""
    seats = []
    for s in table.seats:
        show = s.idx == hero_seat or s.idx in table.revealed
        seats.append({
            "seat": s.idx, "name": s.player.name, "stack": s.stack, "bet": s.street_commit,
            "position": _pos(table, s.idx), "folded": s.folded, "all_in": s.stack == 0 and bool(s.hole) and not s.folded,
            "in_hand": bool(s.hole), "is_hero": s.idx == hero_seat,
            "cards": s.hole if show else (["??", "??"] if s.hole else []),
            "rebuys": s.rebuys, "style": type(s.player).__name__,
        })
    hero = table.seats[hero_seat]
    snap = {
        "kind": kind, "status": status, "hand_id": getattr(table, "current_hand_id", 0),
        "button": table.button, "board": table.board, "pot": sum(s.total_commit for s in table.seats),
        "to_act": table.to_act, "seats": seats, "log": log[-14:],
        "hero": {"seat": hero_seat, "name": hero.player.name, "stack": hero.stack,
                 "net": hero.stack - start_stack, "decisions": hero_decisions[-6:]},
        "elapsed_s": round(t0_elapsed, 1), "time_limit_s": time_limit,
        "hands_done": table.hand_counter - (0 if kind == "hand_end" else 1),
        "blinds": [table.sb, table.bb],
    }
    if kind == "hand_end":
        rec = info["record"]
        snap["result"] = {
            "winnings": rec["winnings"], "showdown": rec["showdown"],
            "hands": {str(k): v["hand"] for k, v in rec.get("showdown_hands", {}).items()},
        }
    return snap


def _pos(table, idx):
    from .engine import position_name
    return position_name(idx, table.button, table.n)
