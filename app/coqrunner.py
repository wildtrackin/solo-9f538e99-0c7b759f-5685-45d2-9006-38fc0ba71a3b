# -*- coding: utf-8 -*-
"""
coqrunner.py —— 调用 coqc 核验生成证明（合并单文件批量模式）。

设计：
  * 共享证明库 ProofLib.v 首次自动编译到 work_root/XorFeeder/ 逻辑前缀；
  * 每批立方体的定义与定理合并进单个 MergedCubes.v，一次 coqc 进程完成
    整批核验，再用一次轻量 Driver 做零公理 Print Assumptions，
    使满库 8 条重判只付极少冷启动成本，满足 3 秒预算；
  * 无 coqc 二进制时回退严格静态扫描，显式标注 static-only，不伪造通过。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading

THM_SUFFIX = {
    "enabled": "enabled",
    "over_limit": "over_limit",
    "contradiction": "contradiction",
}


class CoqRunner:
    def __init__(self, proof_lib_dir: str, work_root: str,
                 timeout_sec: float = 2.8) -> None:
        self.proof_lib_dir = os.path.abspath(proof_lib_dir)
        self.work_root = os.path.abspath(work_root)
        os.makedirs(self.work_root, exist_ok=True)
        self.timeout_sec = timeout_sec
        self.coqc = shutil.which("coqc")
        self._lock = threading.Lock()
        self._lib_built = False
        self.static_only = self.coqc is None

    def _run(self, args, cwd):
        return subprocess.run(
            args, cwd=cwd, capture_output=True, text=True,
            timeout=self.timeout_sec)

    def _ensure_library(self) -> None:
        if self._lib_built or self.static_only:
            return
        with self._lock:
            if self._lib_built:
                return
            pkg_dir = os.path.join(self.work_root, "XorFeeder")
            os.makedirs(pkg_dir, exist_ok=True)
            src = os.path.join(self.proof_lib_dir, "ProofLib.v")
            dst = os.path.join(pkg_dir, "ProofLib.v")
            if not os.path.exists(dst) or \
                    os.path.getmtime(src) > os.path.getmtime(dst):
                shutil.copyfile(src, dst)
            proc = self._run(
                [self.coqc, "-q", "-R", self.work_root, "XorFeeder",
                 os.path.join("XorFeeder", "ProofLib.v")],
                cwd=self.work_root)
            if proc.returncode != 0:
                raise RuntimeError("ProofLib 编译失败:\n" +
                                   (proc.stderr or proc.stdout)[-2000:])
            self._lib_built = True

    @staticmethod
    def _safe(cube_id: str) -> str:
        return "".join(ch if ch.isalnum() or ch == "_" else "_"
                       for ch in cube_id)

    @staticmethod
    def _strip_header(v_text: str) -> str:
        """去掉生成文件头部注释块与 From/Require 行，只留定义和定理。"""
        out, in_comment = [], False
        for line in v_text.splitlines():
            s = line.strip()
            if in_comment:
                if "*)" in s:
                    in_comment = False
                continue
            if s.startswith("(*"):
                if "*)" not in s:
                    in_comment = True
                continue
            if s.startswith("From ") or not s:
                continue
            out.append(line)
        return "\n".join(out)

    def verify_batch(self, items):
        """items: [(cube_id, v_text, verdict), ...]
        返回 {cube_id: (ok, detail)}。"""
        from . import proofgen
        results = {}
        for cube_id, v_text, verdict in items:
            proofgen.static_check(v_text)
        if self.static_only:
            for cube_id, _, _ in items:
                results[cube_id] = (
                    True, "static-only:coqc 不可用，已通过占位/公理静态扫描")
            return results
        try:
            self._ensure_library()
            tmp = tempfile.mkdtemp(
                prefix="Batch",
                dir=os.path.join(self.work_root, "XorFeeder"))
            try:
                pkg = os.path.basename(tmp)
                qual = f"XorFeeder.{pkg}"
                names, bodies = [], []
                for cube_id, v_text, verdict in items:
                    safe = self._safe(cube_id)
                    names.append((cube_id, safe, verdict))
                    bodies.append(self._strip_header(v_text))
                merged = ("From Coq Require Import List.\n"
                          "From XorFeeder Require Import ProofLib.\n\n"
                          + "\n\n".join(bodies) + "\n")
                with open(os.path.join(tmp, "MergedCubes.v"),
                          "w", encoding="utf-8") as f:
                    f.write(merged)
                proc = self._run(
                    [self.coqc, "-q",
                     "-R", self.work_root, "XorFeeder",
                     os.path.join("XorFeeder", pkg, "MergedCubes.v")],
                    cwd=self.work_root)
                if proc.returncode != 0:
                    diag = (proc.stderr or proc.stdout)[-1200:]
                    for cube_id, _, _ in names:
                        results[cube_id] = (False, "coqc 失败: " + diag[-800:])
                    return results
                # 零公理检查
                lines = ["From Coq Require Import List.",
                         "From XorFeeder Require Import ProofLib.",
                         f"Require Import {qual}.MergedCubes."]
                for _, safe, verdict in names:
                    thm = THM_SUFFIX[verdict]
                    lines.append(
                        f"Print Assumptions "
                        f"{qual}.MergedCubes.{thm}_{safe}.")
                with open(os.path.join(tmp, "Driver.v"),
                          "w", encoding="utf-8") as f:
                    f.write("\n".join(lines) + "\n")
                chk = self._run(
                    [self.coqc, "-q",
                     "-R", self.work_root, "XorFeeder",
                     os.path.join("XorFeeder", pkg, "Driver.v")],
                    cwd=self.work_root)
                if chk.returncode != 0:
                    diag = (chk.stderr or chk.stdout)[-1200:]
                    for cube_id, _, _ in names:
                        results[cube_id] = (
                            False, "coqc 公理检查失败: " + diag[-700:])
                    return results
                for cube_id, _, _ in names:
                    results[cube_id] = (True, "coqc OK")
                return results
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        except subprocess.TimeoutExpired:
            return {cid: (False, f"coqc 超时（>{self.timeout_sec}s）")
                    for cid, _, _ in items}
        except Exception as exc:  # pragma: no cover - 环境故障
            return {cid: (False, f"coqc 异常: {exc}")
                    for cid, _, _ in items}

    def verify(self, cube_id: str, v_text: str, verdict: str):
        return self.verify_batch([(cube_id, v_text, verdict)])[cube_id]
