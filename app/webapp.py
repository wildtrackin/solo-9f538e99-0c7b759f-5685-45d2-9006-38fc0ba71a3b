# -*- coding: utf-8 -*-
"""
webapp.py —— 异或馈线立方体工作台 HTTP 服务（仅 Python 标准库）。

路由：
  GET  /                      静态单页工作台
  GET  /api/state             当前网络与立方体库快照
  POST /api/reconfigure       重配网络（成功清库）
  POST /api/channel           修改单通道态（留库重判）
  POST /api/p                 修改 P（留库重判）
  POST /api/cubes             提交立方体（唯一名；仅启用入库，限 8 条）
  GET  /api/cubes/<name>      单条详情
  GET  /api/cubes/<name>/proof 查看生成的 Coq 证明文本
  GET  /api/health            健康检查与 coqc 可用性

所有错误以 HTTP 4xx + {"error": ...} 返回，拒收不改任何状态。
"""

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from . import solver as S
from .store import Store, Reject, LIBRARY_LIMIT
from .coqrunner import CoqRunner

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(BASE_DIR)
DATA_DIR = os.environ.get("XF_DATA_DIR", os.path.join(ROOT_DIR, "data"))
PROOF_DIR = os.environ.get("XF_PROOF_DIR",
                          os.path.join(ROOT_DIR, "proofs"))
COQ_WORK = os.environ.get("XF_COQ_WORK",
                          os.path.join(DATA_DIR, "coq-work"))
STATIC_DIR = os.path.join(BASE_DIR, "static")


def build_store() -> Store:
    runner = CoqRunner(os.path.join(BASE_DIR, "coq"), COQ_WORK)
    return Store(DATA_DIR, PROOF_DIR,
                 coq_runner=runner.verify, coq_runner_obj=runner)


class Handler(BaseHTTPRequestHandler):
    server_version = "XorFeeder/1.0"

    # ---------- 工具 ----------
    def _send_json(self, obj, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0 or length > 1_000_000:
            raise Reject("请求体为空或过大")
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise Reject(f"JSON 解析失败: {exc}")
        if not isinstance(payload, dict):
            raise Reject("请求体必须是 JSON 对象")
        return payload

    def log_message(self, fmt, *args):  # 静默默认访问日志
        return

    # ---------- GET ----------
    def do_GET(self) -> None:
        path = urlparse(self.path).path
        store: Store = self.server.store  # type: ignore
        try:
            if path == "/api/health":
                runner = self.server.coq_runner_obj  # type: ignore
                return self._send_json({
                    "status": "ok",
                    "coqc_available": not runner.static_only,
                    "library_limit": LIBRARY_LIMIT,
                    "time_budget_sec": 3,
                    "memory_limit_mib": 384,
                })
            if path == "/api/state":
                return self._send_json(store.snapshot())
            if path.startswith("/api/cubes/"):
                rest = path[len("/api/cubes/"):]
                if rest.endswith("/proof"):
                    name = rest[: -len("/proof")]
                    return self._send_json(
                        {"name": name, "proof": store.proof_text(name)})
                return self._send_json(store.get_cube(rest).to_dict())
            if path == "/" or path == "/index.html":
                return self._serve_static("index.html",
                                          "text/html; charset=utf-8")
            if path == "/app.js":
                return self._serve_static("app.js",
                                          "application/javascript; charset=utf-8")
            if path == "/styles.css":
                return self._serve_static("styles.css", "text/css; charset=utf-8")
            self._send_json({"error": "未找到路径"}, 404)
        except Reject as exc:
            self._send_json({"error": str(exc)}, 404)
        except FileNotFoundError:
            self._send_json({"error": "资源不存在"}, 404)

    def _serve_static(self, name: str, ctype: str) -> None:
        full = os.path.normpath(os.path.join(STATIC_DIR, name))
        if not full.startswith(STATIC_DIR):
            return self._send_json({"error": "非法路径"}, 400)
        with open(full, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---------- POST ----------
    def do_POST(self) -> None:
        path = urlparse(self.path).path
        store: Store = self.server.store  # type: ignore
        try:
            payload = self._read_json()
            if path == "/api/reconfigure":
                snap = store.reconfigure(
                    self._need_int(payload, "m"),
                    self._need_int(payload, "n"),
                    self._need_int(payload, "p"),
                    self._need_states(payload),
                    self._need_units(payload),
                )
                return self._send_json(
                    {"ok": True, "message": "重配成功，库已清空",
                     "state": snap})
            if path == "/api/channel":
                snap = store.change_channel(
                    self._need_int(payload, "channel"),
                    str(payload.get("state")))
                return self._send_json(
                    {"ok": True, "message": "通道态已更新并完成重判",
                     "state": snap})
            if path == "/api/p":
                snap = store.change_p(self._need_int(payload, "p"))
                return self._send_json(
                    {"ok": True, "message": "P 已更新并完成重判",
                     "state": snap})
            if path == "/api/cubes":
                rec = store.submit_cube(payload)
                status = 200 if rec.verdict == S.VERDICT_ENABLED else 200
                return self._send_json(
                    {"ok": rec.verdict == S.VERDICT_ENABLED,
                     "stored": rec.verdict == S.VERDICT_ENABLED,
                     "message": {
                         S.VERDICT_ENABLED: "启用，已入库",
                         S.VERDICT_OVER_LIMIT: "超限：有解但置 1 数均超 P，未入库",
                         S.VERDICT_CONTRADICTION: "矛盾：无可行解，未入库",
                     }[rec.verdict],
                     "cube": rec.to_dict()}, status)
            self._send_json({"error": "未找到路径"}, 404)
        except Reject as exc:
            self._send_json({"error": str(exc)}, 400)
        except S.SpecError as exc:
            self._send_json({"error": f"输入越界，拒收保原态: {exc}"}, 400)

    @staticmethod
    def _need_int(payload: dict, key: str) -> int:
        v = payload.get(key)
        if isinstance(v, bool) or not isinstance(v, int):
            raise Reject(f"字段 {key} 必须是整数")
        return v

    @staticmethod
    def _need_states(payload: dict) -> list:
        states = payload.get("channel_states")
        if not isinstance(states, list) or not states:
            raise Reject("channel_states 必须是非空字符串数组")
        if any(s not in S.VALID_STATES for s in states):
            raise Reject("通道态取值只能为 F/0/1")
        return list(states)

    @staticmethod
    def _need_units(payload: dict) -> list:
        units = payload.get("units")
        if not isinstance(units, list) or not units:
            raise Reject("units 必须是非空二维数组")
        clean = []
        for u in units:
            if not isinstance(u, list) or not u:
                raise Reject("每个单元至少接 1 个通道")
            if any(not isinstance(c, int) or isinstance(c, bool) for c in u):
                raise Reject("通道号必须是整数")
            clean.append(list(u))
        return clean


def main() -> None:
    store = build_store()
    host = os.environ.get("XF_HOST", "0.0.0.0")
    port = int(os.environ.get("XF_PORT", "8080"))
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.store = store          # type: ignore[attr-defined]
    httpd.coq_runner_obj = store.coq_runner_obj  # type: ignore[attr-defined]
    print(f"XorFeeder workbench listening on http://{host}:{port}")
    print(f"coqc available: {not store.coq_runner_obj.static_only}")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
