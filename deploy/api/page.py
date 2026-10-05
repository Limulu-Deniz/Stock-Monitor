"""实时整页（Vercel Python Function）：每次请求用最新行情重新分析并渲染整个页面。

失败（上游限流、超时、任何异常）时退回部署时附带的静态快照，并在响应头 X-Live 里说明，保证页面永远打得开。
"""
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


class handler(BaseHTTPRequestHandler):
    def _send(self, status, body, live, cache):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", cache)
        self.send_header("X-Live", live)
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        try:
            from stockmonitor import livepage
            html = livepage.render_live(ROOT)
            self._send(200, html, "ok", "public, s-maxage=15, stale-while-revalidate=45")
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            snap = None
            try:
                from stockmonitor import livepage
                snap = livepage.read_snapshot(ROOT)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            if snap:
                self._send(200, snap, "fallback-snapshot", "no-store")
            else:
                self._send(500, "<h1>实时页面暂时不可用</h1><p>请稍后刷新。</p>", "error", "no-store")
