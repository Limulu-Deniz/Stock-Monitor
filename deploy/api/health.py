"""自检：Python 版本、数据包是否在、实时模块能否导入。部署后的冒烟测试会访问它。"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        info = {"python": sys.version.split()[0], "root_files": sorted(os.listdir(ROOT))[:30]}
        try:
            from stockmonitor import bundle, livepage  # noqa: F401
            p = os.path.join(ROOT, "_live", "bundle.json.gz")
            info["bundle_mb"] = round(os.path.getsize(p) / 1e6, 2) if os.path.exists(p) else None
            info["import"] = "ok"
        except Exception as exc:  # noqa: BLE001
            info["import"] = f"{type(exc).__name__}: {exc}"
        data = json.dumps(info, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)
