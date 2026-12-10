# -*- coding: utf-8 -*-
"""
端到端测试：在私有临时目录中启动真实 HTTP 服务，走完整 HTTP API 验证：
  1) 题给四场景（全1启用[0,4]、4钳零超限、2钳一3钳零矛盾、释3改P=3启用[1,2,3]）；
  2) 拒收规则（未配网、越界、重名、满库8条、非法JSON）；
  3) 持久化（重启可读）；
  4) 判定计时 < 3 秒。
默认输出到 mktemp -d 的私有目录，可用 --out 指定；结束自动清理。
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNITS = [[0, 1], [0, 2], [0, 3], [1, 4]]
ALL_ONE = {"pairs": [[0, 1], [1, 1], [2, 1], [3, 1]]}
PASS, FAIL = 0, 0


def call(base, method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


def check(tag, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {tag}")
    else:
        FAIL += 1
        print(f"  [FAIL] {tag} {extra}")


def wait_health(base, deadline):
    while time.time() < deadline:
        try:
            st, _ = call(base, "GET", "/api/health")
            if st == 200:
                return True
        except OSError:
            time.sleep(0.15)
    return False


def start_server(out_dir, port):
    env = dict(os.environ)
    env.update({
        "XF_DATA_DIR": os.path.join(out_dir, "data"),
        "XF_PROOF_DIR": os.path.join(out_dir, "proofs"),
        "XF_COQ_WORK": os.path.join(out_dir, "coq-work"),
        "XF_PORT": str(port),
    })
    log = open(os.path.join(out_dir, "server.log"), "w", encoding="utf-8")
    # -I 隔离模式：入口脚本自行把仓库根加入 sys.path，不依赖 cwd/PYTHONPATH
    proc = subprocess.Popen(
        [sys.executable, "-I", os.path.join(ROOT, "run_server.py")],
        cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    if not wait_health(base, time.time() + 10):
        proc.kill()
        raise RuntimeError("服务启动失败，见 " + log.name)
    return proc, base, log


def run_flow(base):
    print("[1] 未配网拒收立方体")
    st, r = call(base, "POST", "/api/cubes",
                 {"name": "x", **ALL_ONE})
    check("未配网拒收", st == 400 and "尚未配置" in r["error"], r)

    print("[2] 重配 5x4 P=2")
    cfg = {"m": 5, "n": 4, "p": 2,
           "channel_states": ["F"] * 5, "units": UNITS}
    st, r = call(base, "POST", "/api/reconfigure", cfg)
    check("重配成功", st == 200 and r["state"]["library_size"] == 0, r)

    print("[3] 越界重配被拒且保原态")
    bad = dict(cfg, m=3)
    st, r = call(base, "POST", "/api/reconfigure", bad)
    check("M 越界拒收", st == 400, r)
    st, r = call(base, "GET", "/api/state")
    check("拒收后原态保留 M=5", r["network"]["m"] == 5, r)
    bad2 = dict(cfg, units=[[0], [0], [0], [99]])
    st, r = call(base, "POST", "/api/reconfigure", bad2)
    check("单元通道越界拒收", st == 400 and "越界" in r["error"], r)
    bad3 = dict(cfg, units=[[0, 0], [0], [0], [0]])
    st, r = call(base, "POST", "/api/reconfigure", bad3)
    check("重复通道拒收", st == 400 and "互异" in r["error"], r)

    print("[4] 全1 立方体 -> 启用 [0,4]")
    st, r = call(base, "POST", "/api/cubes",
                 {"name": "c1", **ALL_ONE})
    check("启用判定", st == 200 and r["cube"]["verdict"] == "enabled", r)
    check("最少置1=[0,4]", r["cube"]["ones"] == [0, 4], r["cube"])
    check("w=2 <= P", r["cube"]["weight"] == 2, r["cube"])
    check("耗时<3s", r["cube"]["elapsed_ms"] < 3000, r["cube"])
    check("证明已生成且无占位",
          "ProofLib" in open(r["cube"]["proof_file"], encoding="utf-8").read()
          and "Admitted" not in open(
              r["cube"]["proof_file"], encoding="utf-8").read())

    print("[5] 重名拒收")
    st, r = call(base, "POST", "/api/cubes",
                 {"name": "c1", **ALL_ONE})
    check("重名拒收保原态", st == 400 and "已存在" in r["error"], r)

    print("[6] 通道4钳零 -> 超限（留库重判）")
    st, r = call(base, "POST", "/api/channel",
                 {"channel": 4, "state": "0"})
    check("重判 200", st == 200, r)
    c1 = next(c for c in r["state"]["cubes"] if c["name"] == "c1")
    check("超限判定", c1["verdict"] == "over_limit", c1)
    st, r2 = call(base, "POST", "/api/cubes",
                  {"name": "ol1", **ALL_ONE})
    check("超限立方体不入库", st == 200 and r2["stored"] is False
          and r2["cube"]["verdict"] == "over_limit", r2)
    st, r3 = call(base, "GET", "/api/state")
    check("库仍只 1 条", r3["library_size"] == 1, r3)

    print("[7] 复4（重配同网）并 2钳一、3钳零 -> 矛盾，清库后重新提交")
    cfg3 = {"m": 5, "n": 4, "p": 2,
            "channel_states": ["F", "F", "1", "0", "F"], "units": UNITS}
    st, r = call(base, "POST", "/api/reconfigure", cfg3)
    check("重配清库", st == 200 and r["state"]["library_size"] == 0, r)
    st, r = call(base, "POST", "/api/cubes",
                 {"name": "k1", **ALL_ONE})
    check("矛盾判定不入库", st == 200 and r["stored"] is False
          and r["cube"]["verdict"] == "contradiction", r)
    check("含线性组合证书", sum(r["cube"]["result"]["certificate"]) >= 1,
          r["cube"])
    st, r3 = call(base, "GET", "/api/state")
    check("矛盾后库为空", r3["library_size"] == 0, r3)

    print("[8] 释放通道3，改 P=3 -> 启用 [1,2,3]")
    st, r = call(base, "POST", "/api/channel",
                 {"channel": 3, "state": "F"})
    check("通道态更新", st == 200, r)
    st, r = call(base, "POST", "/api/p", {"p": 3})
    check("P 更新", st == 200 and r["state"]["network"]["p"] == 3, r)
    st, r = call(base, "POST", "/api/cubes",
                 {"name": "c4", **ALL_ONE})
    check("启用 [1,2,3]", st == 200
          and r["cube"]["verdict"] == "enabled"
          and r["cube"]["ones"] == [1, 2, 3], r)

    print("[9] 满库 8 条拒收")
    for i in range(7):
        st, r = call(base, "POST", "/api/cubes",
                     {"name": f"fill{i}",
                      "pairs": [[i % 4, i % 2]]})
        check(f"填充 {i} 入库", st == 200 and r["stored"], r)
    st, r = call(base, "GET", "/api/state")
    check("库达 8 条", r["library_size"] == 8, r)
    st, r = call(base, "POST", "/api/cubes",
                 {"name": "ninth", "pairs": [[0, 0]]})
    check("满库拒收保原态", st == 400 and "库已满" in r["error"], r)

    print("[10] 证明文本接口")
    st, r = call(base, "GET", "/api/cubes/c4/proof")
    check("证明可读", st == 200 and "enabled_c4" in r["proof"], r)
    check("证明无 Admitted/Axiom",
          "Admitted" not in r["proof"] and "Axiom" not in r["proof"], r)

    print("[11] 非法 JSON / 坏负载")
    req = urllib.request.Request(base + "/api/p",
                                 data=b"{not json", method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=5)
        check("非法 JSON 拒收", False)
    except urllib.error.HTTPError as e:
        check("非法 JSON 拒收", e.code == 400)

    print("[12] 紧凑 targets 与 selected 两种写法等价")
    call(base, "POST", "/api/reconfigure",
         {"m": 5, "n": 4, "p": 4,
          "channel_states": ["F"] * 5, "units": UNITS})
    st, ra = call(base, "POST", "/api/cubes",
                  {"name": "fmt1", "selected": [0, 1], "targets": [1, 0]})
    st, rb = call(base, "POST", "/api/cubes",
                  {"name": "fmt2",
                   "targets": [1, 0, None, None]})
    check("两种提交写法判定一致",
          ra["cube"]["verdict"] == rb["cube"]["verdict"]
          and ra["cube"]["ones"] == rb["cube"]["ones"], (ra, rb))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None,
                    help="输出目录（默认 mktemp 私有目录，结束清理）")
    ap.add_argument("--port", type=int, default=18080)
    args = ap.parse_args()
    out_dir = args.out or tempfile.mkdtemp(prefix="solo-check.")
    created = args.out is None
    # 测试隔离：启动前清空输出目录，保证“未配网”等初始态用例确定
    shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir, exist_ok=True)
    print(f"输出目录: {out_dir}")
    proc = None
    try:
        proc, base, log = start_server(out_dir, args.port)
        run_flow(base)

        print("[13] 重启可读持久化")
        proc.terminate()
        proc.wait(timeout=10)
        proc, base, log = start_server(out_dir, args.port)
        st, r = call(base, "GET", "/api/state")
        check("重启后网络仍在", st == 200 and r["configured"]
              and r["network"]["p"] == 4, r)
        names = [c["name"] for c in r["cubes"]]
        check("重启后立方体可读", "fmt1" in names and "fmt2" in names, names)
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        if created:
            shutil.rmtree(out_dir, ignore_errors=True)
            print(f"已清理临时目录 {out_dir}")
    print(f"\n结果: PASS={PASS} FAIL={FAIL}")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
