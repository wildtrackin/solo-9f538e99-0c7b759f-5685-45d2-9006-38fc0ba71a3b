# -*- coding: utf-8 -*-
"""容器/本地启动入口：先确保 ProofLib 已编译，再启动 HTTP 服务。"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.webapp import build_store, DATA_DIR  # noqa: E402
from app import webapp  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402


def main() -> None:
    # 启动期预编译共享证明库，把 coqc 冷启动成本移出请求路径
    store = build_store()
    if not store.coq_runner_obj.static_only:
        store.coq_runner_obj._ensure_library()
        print("ProofLib precompiled for coqc verification")
    host = os.environ.get("XF_HOST", "0.0.0.0")
    port = int(os.environ.get("XF_PORT", "8080"))
    httpd = ThreadingHTTPServer((host, port), webapp.Handler)
    httpd.store = store
    httpd.coq_runner_obj = store.coq_runner_obj
    print(f"XorFeeder workbench listening on http://{host}:{port}")
    print(f"coqc available: {not store.coq_runner_obj.static_only}")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
