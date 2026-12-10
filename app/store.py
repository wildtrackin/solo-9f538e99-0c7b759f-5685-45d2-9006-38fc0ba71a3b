# -*- coding: utf-8 -*-
"""
store.py —— 网络配置、通道态、P 与立方体库的持久化状态管理。

规则（对应题目）：
  * 重配（reconfigure）必须给出合法 M/N/P/通道态/单元接线，成功后清空立方体库；
  * 新提交立方体使用唯一名；仅“启用”判定入库，库上限 8 条；
    未配网、越界、重名或满库一律拒收且保持原态；
  * 修改通道态或 P 不清库，对库存立方体重新判定；
  * 状态落盘 data/state.json，重启后可继续读取；
  * 每次提交/重判计时，超过 3 秒标记超时。
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from . import solver as S
from . import proofgen

LIBRARY_LIMIT = 8
TIME_BUDGET_SEC = 3.0
STATE_VERSION = 1


class Reject(Exception):
    """业务拒收（保持原态）。"""


@dataclass
class CubeRecord:
    name: str
    selected: List[int]
    targets: List[int]
    verdict: str = ""
    ones: List[int] = field(default_factory=list)
    weight: int = -1
    proof_file: str = ""
    coq_ok: bool = False
    coq_detail: str = ""
    elapsed_ms: float = 0.0
    result: Optional[dict] = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "selected": self.selected,
            "targets": self.targets,
            "verdict": self.verdict,
            "ones": self.ones,
            "weight": self.weight,
            "proof_file": self.proof_file,
            "coq_ok": self.coq_ok,
            "coq_detail": self.coq_detail,
            "elapsed_ms": self.elapsed_ms,
            "result": self.result,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CubeRecord":
        return cls(**{k: d.get(k) for k in
                      ("name", "selected", "targets", "verdict", "ones",
                       "weight", "proof_file", "coq_ok", "coq_detail",
                       "elapsed_ms", "result") if k in d})


class Store:
    def __init__(self, data_dir: str, proof_dir: str,
                 coq_runner=None, coq_runner_obj=None) -> None:
        self.data_dir = data_dir
        self.proof_dir = proof_dir
        os.makedirs(data_dir, exist_ok=True)
        os.makedirs(proof_dir, exist_ok=True)
        self.state_path = os.path.join(data_dir, "state.json")
        self.lock = threading.RLock()
        self.network: Optional[S.Network] = None
        self.cubes: Dict[str, CubeRecord] = {}
        self.order: List[str] = []
        # coq_runner(cube_id, v_text, verdict) -> (ok, detail)
        self.coq_runner = coq_runner
        self.coq_runner_obj = coq_runner_obj
        self._load()

    # ---------------- 持久化 ----------------
    def _load(self) -> None:
        if not os.path.exists(self.state_path):
            return
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                blob = json.load(f)
            if blob.get("version") != STATE_VERSION:
                return
            net = blob.get("network")
            if net:
                self.network = S.make_network(
                    net["m"], net["n"], net["p"],
                    net["channel_states"], net["units"])
            self.cubes = {}
            self.order = []
            for d in blob.get("cubes", []):
                rec = CubeRecord.from_dict(d)
                self.cubes[rec.name] = rec
                self.order.append(rec.name)
        except (ValueError, KeyError, S.SpecError):
            # 落盘损坏不阻断启动，但拒绝半份状态
            self.network = None
            self.cubes = {}
            self.order = []

    def _persist_locked(self) -> None:
        blob = {
            "version": STATE_VERSION,
            "network": None if self.network is None else {
                "m": self.network.m,
                "n": self.network.n,
                "p": self.network.p,
                "channel_states": list(self.network.channel_states),
                "units": [list(u) for u in self.network.units],
            },
            "cubes": [self.cubes[name].to_dict() for name in self.order],
        }
        tmp = self.state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(blob, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.state_path)

    # ---------------- 查询 ----------------
    def snapshot(self) -> dict:
        with self.lock:
            return {
                "configured": self.network is not None,
                "network": None if self.network is None else {
                    "m": self.network.m,
                    "n": self.network.n,
                    "p": self.network.p,
                    "channel_states": list(self.network.channel_states),
                    "units": [list(u) for u in self.network.units],
                },
                "library_limit": LIBRARY_LIMIT,
                "library_size": len(self.order),
                "cubes": [self.cubes[name].to_dict() for name in self.order],
            }

    def get_cube(self, name: str) -> CubeRecord:
        with self.lock:
            if name not in self.cubes:
                raise Reject(f"立方体 {name!r} 不存在")
            return self.cubes[name]

    # ---------------- 配置变更 ----------------
    def reconfigure(self, m: int, n: int, p: int,
                    channel_states: List[str],
                    units: List[List[int]]) -> dict:
        # 先校验，成功才整体替换并清库（失败保持原态）
        net = S.make_network(m, n, p, channel_states, units)
        with self.lock:
            self.network = net
            self.cubes = {}
            self.order = []
            self._persist_locked()
        return self.snapshot()

    def change_channel(self, channel: int, state: str) -> dict:
        with self.lock:
            if self.network is None:
                raise Reject("尚未配置网络")
            if not isinstance(channel, int) or not 0 <= channel < self.network.m:
                raise Reject("通道号越界")
            if state not in S.VALID_STATES:
                raise Reject("通道态只能为 F/0/1")
            states = list(self.network.channel_states)
            if states[channel] == state:
                return self.snapshot()
            states[channel] = state
            self.network = S.Network(
                self.network.m, self.network.n, self.network.p,
                tuple(states), self.network.units)
            self._rejudge_locked()
            self._persist_locked()
            return self.snapshot()

    def change_p(self, p: int) -> dict:
        with self.lock:
            if self.network is None:
                raise Reject("尚未配置网络")
            if not isinstance(p, int) or not S.P_MIN <= p <= S.P_MAX:
                raise Reject(f"P 须在 [{S.P_MIN},{S.P_MAX}]")
            if p == self.network.p:
                return self.snapshot()
            self.network = S.Network(
                self.network.m, self.network.n, p,
                self.network.channel_states, self.network.units)
            self._rejudge_locked()
            self._persist_locked()
            return self.snapshot()

    # ---------------- 立方体提交 ----------------
    def submit_cube(self, payload: dict) -> CubeRecord:
        with self.lock:
            if self.network is None:
                raise Reject("尚未配置网络，拒收立方体")
            name = payload.get("name") if isinstance(payload, dict) else None
            if not isinstance(name, str) or not name.strip():
                raise Reject("立方体须提供唯一名 name")
            name = name.strip()
            if name in self.cubes:
                raise Reject(f"立方体名 {name!r} 已存在，拒收")
            if len(self.order) >= LIBRARY_LIMIT:
                raise Reject(f"库已满（{LIBRARY_LIMIT} 条），拒收")
            sel, tgt = S.normalize_cube_payload(payload, self.network)

            rec, timed_out = self._judge_locked(name, list(sel), list(tgt))
            if timed_out:
                raise Reject("判定超过 3 秒预算，拒收且保持原态")
            if rec.verdict != S.VERDICT_ENABLED:
                # 仅启用入库；其余判定结果随响应返回但不落库
                return rec
            self.cubes[name] = rec
            self.order.append(name)
            self._persist_locked()
            return rec

    def _solve_to_record_locked(self, name: str, selected: List[int],
                                targets: List[int]):
        """纯 Python：求解、生成证明文本并落盘，不调用 coqc。"""
        assert self.network is not None
        result = S.solve(self.network, selected, targets)
        v_text = proofgen.render_proof(name, result)
        proofgen.static_check(v_text)
        proof_path = os.path.join(self.proof_dir, f"{name}.v")
        with open(proof_path, "w", encoding="utf-8") as f:
            f.write(v_text)
        rec = CubeRecord(
            name=name, selected=selected, targets=targets,
            verdict=result.verdict, ones=list(result.ones),
            weight=result.weight, proof_file=proof_path,
            coq_ok=False, coq_detail="pending",
            elapsed_ms=0.0, result=result.to_dict())
        return rec, v_text

    def _judge_locked(self, name: str, selected: List[int],
                      targets: List[int]):
        start = time.perf_counter()
        rec, v_text = self._solve_to_record_locked(name, selected, targets)
        if self.coq_runner is not None:
            rec.coq_ok, rec.coq_detail = self.coq_runner(
                name, v_text, rec.verdict)
        else:
            rec.coq_ok, rec.coq_detail = True, "skipped:no-runner"
        rec.elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        timed_out = (time.perf_counter() - start) > TIME_BUDGET_SEC
        return rec, timed_out

    def _rejudge_locked(self) -> None:
        assert self.network is not None
        start = time.perf_counter()
        # 第一步：纯 Python 重解全部库存（毫秒级）
        pending = []
        texts = {}
        for name in self.order:
            old = self.cubes[name]
            rec, v_text = self._solve_to_record_locked(
                name, old.selected, old.targets)
            self.cubes[name] = rec
            pending.append((name, rec.verdict))
            texts[name] = v_text
        # 第二步：单次 coqc 批量核验，控制在预算内
        if self.coq_runner_obj is not None:
            items = [(n, texts[n], v) for n, v in pending]
            batch_res = self.coq_runner_obj.verify_batch(items)
            for n, (ok, detail) in batch_res.items():
                self.cubes[n].coq_ok = ok
                self.cubes[n].coq_detail = detail
        else:
            for n, _ in pending:
                self.cubes[n].coq_ok = True
                self.cubes[n].coq_detail = "skipped:no-runner"
        elapsed = time.perf_counter() - start
        for name in self.order:
            rec = self.cubes[name]
            rec.elapsed_ms = round(elapsed * 1000.0, 2)
            if elapsed > TIME_BUDGET_SEC:
                rec.coq_detail = (rec.coq_detail or "") + " | REJUDGE>3s"

    def proof_text(self, name: str) -> str:
        rec = self.get_cube(name)
        with open(rec.proof_file, "r", encoding="utf-8") as f:
            return f.read()
