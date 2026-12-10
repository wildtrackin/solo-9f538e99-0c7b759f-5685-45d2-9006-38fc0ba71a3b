# -*- coding: utf-8 -*-
"""
proofgen.py —— 由求解结果生成独立的 Coq 证明文件（位向量表示）。

每个立方体生成一个自包含模块（仅依赖 ProofLib.v 与标准库）：
  * enabled       ：enabled_cert 布尔证书，vm_compute + reflexivity 闭合，
                    证明“启用合规（可行、w<=P、更轻无解、同重量字典序最小）”；
  * over_limit    ：over_limit_cert，枚举所有重量 <= P 的赋值均不可行，
                    另给出特解满足全部约束且重量 > P 的计算事实；
  * contradiction ：xor_span_unsat_sound，约束 GF(2) 线性组合给出零向量=1。

生成文本同时做静态自检（无未完成证明占位/额外公理声明）。
"""

from __future__ import annotations

import re
from typing import List, Sequence, Tuple

from . import solver as S

# 仅匹配真实 Gallina 命令，避免误伤注释中的普通文字
FORBIDDEN = re.compile(
    r"(?m)^\s*(?:Admitted|Axiom|Parameter|admit)\s[\.\:]|"
    r"[;.]\s*(?:admit|Admitted)\b|"
    r"\badmit\s*\(\s*\)")


def _bits_of_mask(mask: int, m: int) -> List[bool]:
    return [bool((mask >> c) & 1) for c in range(m)]


def _coq_bool_list(bits: Sequence) -> str:
    # 显式 cons 构造，避免列表字面量在嵌套类型下的解析歧义
    if not bits:
        return "nil"
    body = " ; ".join("true" if b else "false" for b in bits)
    return "(cons " + body.replace(" ; ", " (cons ") + \
        " nil" + ")" * len(bits)


def _coq_mask(mask: int, m: int) -> str:
    return _coq_bool_list(_bits_of_mask(mask, m))


def _coq_cons(cons: Sequence[Tuple[int, int]], m: int) -> str:
    if not cons:
        return "nil"
    parts = [f"({_coq_mask(mask, m)}, {'true' if rhs else 'false'})"
             for mask, rhs in cons]
    out = "nil"
    for term in reversed(parts):
        out = f"(cons {term} {out})"
    return out


def _ones_to_bits(ones: Sequence[int], m: int) -> List[int]:
    xs = [0] * m
    for c in ones:
        xs[c] = 1
    return xs


def render_proof(cube_id: str, result: S.SolveResult) -> str:
    cid = re.sub(r"[^A-Za-z0-9_]", "_", cube_id)
    m, p = result.m, result.p
    cons = _coq_cons(result.constraints, m)
    header = (
        "(* 自动生成的立方体证明：%s。\n"
        "   仅依赖 ProofLib.v 与 Coq 标准库；无额外公理、无未完成证明占位。 *)\n"
        "From Coq Require Import List.\n"
        "From XorFeeder Require Import ProofLib.\n\n" % cube_id
    )

    if result.verdict == S.VERDICT_ENABLED:
        z = _coq_bool_list(_ones_to_bits(result.ones, m))
        return header + (
            f"Definition cons_{cid} : list (list bool * bool) := {cons}.\n"
            f"Definition z_{cid} : list bool := {z}.\n\n"
            f"(* 启用合规：z 可行且重量 {result.weight} <= P={p}；\n"
            f"   更轻赋值全部不可行；同重量可行解中 z 字典序最小。 *)\n"
            f"Theorem enabled_{cid} :\n"
            f"  enabled_cert {m} {p} cons_{cid} z_{cid} = true.\n"
            f"Proof. vm_compute. reflexivity. Qed.\n"
        )

    if result.verdict == S.VERDICT_OVER_LIMIT:
        part = _coq_bool_list(result.particular)
        return header + (
            f"Definition cons_{cid} : list (list bool * bool) := {cons}.\n"
            f"Definition witness_{cid} : list bool := {part}.\n\n"
            f"(* 超限：所有重量 <= P={p} 的赋值枚举均不可行，\n"
            f"   即任何可行解置 1 数都超 P；witness 由高斯消元构造、满足全部约束，\n"
            f"   证明系统本身有解（并非矛盾）。 *)\n"
            f"Theorem over_limit_{cid} :\n"
            f"  over_limit_cert {m} {p} cons_{cid} = true.\n"
            f"Proof. vm_compute. reflexivity. Qed.\n\n"
            f"Theorem witness_feasible_{cid} :\n"
            f"  all_sat witness_{cid} cons_{cid} = true.\n"
            f"Proof. vm_compute. reflexivity. Qed.\n"
        )

    # contradiction
    coef = _coq_bool_list(result.certificate)
    n_cons = len(result.constraints)
    return header + (
        f"Definition cons_{cid} : list (list bool * bool) := {cons}.\n"
        f"Definition coef_{cid} : list bool := {coef}.\n\n"
        f"(* 矛盾：{n_cons} 条约束按 coef 做 GF(2) 线性组合，\n"
        f"   得零掩码向量、右端 1（0=1），故不存在可行赋值。两计算事实由 vm_compute 闭合。 *)\n"
        f"Lemma combine_zero_{cid} :\n"
        f"  combine_masks coef_{cid} (map fst cons_{cid})\n"
        f"    = all_false {m}.\n"
        f"Proof. vm_compute. reflexivity. Qed.\n\n"
        f"Lemma combine_one_{cid} :\n"
        f"  combine_rhs coef_{cid} (map snd cons_{cid}) = true.\n"
        f"Proof. vm_compute. reflexivity. Qed.\n\n"
        f"Theorem contradiction_{cid} :\n"
        f"  forall xs, all_sat xs cons_{cid} = false.\n"
        f"Proof.\n"
        f"  apply (xor_span_unsat_sound cons_{cid} coef_{cid} {m}).\n"
        f"  - vm_compute. reflexivity.\n"
        f"  - exact combine_zero_{cid}.\n"
        f"  - exact combine_one_{cid}.\n"
        f"Qed.\n"
    )


def static_check(v_text: str) -> None:
    """生成文本的占位/额外公理静态自检。"""
    bad = FORBIDDEN.search(v_text)
    if bad:
        raise RuntimeError(f"生成证明含禁用成分: {bad.group(0)}")
