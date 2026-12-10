# -*- coding: utf-8 -*-
"""
异或馈线立方体求解核心（GF(2) 线性方程 + 最小重量枚举）。

问题模型
--------
通道 0..M-1，每通道状态为自由('F')、钳零('0')或钳一('1')。
单元 0..N-1，每单元接 1..M 个互异通道；其“馈线”为所接通道值的异或。
一个立方体给出 1..N 个互异单元各自的目标值 0/1，即方程：
    xor(x_c for c in unit[u]) = target[u]          （每个入选单元一条）
另加钳位方程 x_c = v。要求全部方程同时成立。
可行解为通道赋值；重量 w = 置 1 通道总数（含被钳一的通道）。
    * 存在 w <= P 的可行解：启用(enabled)，取 w 最小，
      再取置 1 通道号升序字典序最小者，ones 为全部置 1 通道号升序。
    * 可行但所有解 w > P：超限(over_limit)。
    * 无可行解：矛盾(contradiction)。

模块仅依赖 Python 标准库；所有输入都做严格校验，校验失败抛 SpecError。
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

M_MIN, M_MAX = 4, 24
N_MIN, N_MAX = 4, 48
P_MIN, P_MAX = 1, 4
STATE_FREE, STATE_ZERO, STATE_ONE = "F", "0", "1"
VALID_STATES = (STATE_FREE, STATE_ZERO, STATE_ONE)
VERDICT_ENABLED = "enabled"
VERDICT_OVER_LIMIT = "over_limit"
VERDICT_CONTRADICTION = "contradiction"


class SpecError(ValueError):
    """输入越界或不符合题目约定。"""


@dataclass(frozen=True)
class Network:
    m: int
    n: int
    p: int
    channel_states: Tuple[str, ...]
    # 每单元的通道元组（升序、互异、非空）
    units: Tuple[Tuple[int, ...], ...]

    def check(self) -> None:
        validate_network(self.m, self.n, self.p,
                         self.channel_states, self.units)


@dataclass
class SolveResult:
    verdict: str
    # 启用时：最优置 1 通道号升序；其余情况为空元组
    ones: Tuple[int, ...] = ()
    weight: int = -1
    # 高斯消元得到的一个可行特解（仅 verdict != contradiction 时）
    particular: Tuple[int, ...] = ()
    # 矛盾证书：对全部约束（先钳位后单元）选取的 0/1 系数
    certificate: Tuple[int, ...] = ()
    constraints: Tuple[Tuple[int, int], ...] = ()
    free_channels: Tuple[int, ...] = ()
    p: int = 0
    m: int = 0

    def to_dict(self) -> dict:
        return {
            "verdict": self.verdict,
            "ones": list(self.ones),
            "weight": self.weight,
            "particular": list(self.particular),
            "certificate": list(self.certificate),
            "constraints": [[mask, rhs] for mask, rhs in self.constraints],
            "free_channels": list(self.free_channels),
            "p": self.p,
            "m": self.m,
        }


# --------------------------------------------------------------------------
# 校验
# --------------------------------------------------------------------------

def validate_network(m: int, n: int, p: int,
                     channel_states: Sequence[str],
                     units: Sequence[Sequence[int]]) -> None:
    if not isinstance(m, int) or not M_MIN <= m <= M_MAX:
        raise SpecError(f"M 必须是 [{M_MIN},{M_MAX}] 内整数，收到 {m!r}")
    if not isinstance(n, int) or not N_MIN <= n <= N_MAX:
        raise SpecError(f"N 必须是 [{N_MIN},{N_MAX}] 内整数，收到 {n!r}")
    if not isinstance(p, int) or not P_MIN <= p <= P_MAX:
        raise SpecError(f"P 必须是 [{P_MIN},{P_MAX}] 内整数，收到 {p!r}")
    if len(channel_states) != m or any(s not in VALID_STATES
                                       for s in channel_states):
        raise SpecError("通道状态长度须为 M 且取值仅 F/0/1")
    if len(units) != n:
        raise SpecError("单元数量须为 N")
    for u, chans in enumerate(units):
        if not chans:
            raise SpecError(f"单元 {u} 至少接 1 个通道")
        if len(set(chans)) != len(chans):
            raise SpecError(f"单元 {u} 所接通道必须互异")
        if any(not isinstance(c, int) or not 0 <= c < m for c in chans):
            raise SpecError(f"单元 {u} 含越界通道号")


def make_network(m: int, n: int, p: int,
                 channel_states: Sequence[str],
                 units: Sequence[Sequence[int]]) -> Network:
    validate_network(m, n, p, channel_states, units)
    return Network(m=m, n=n, p=p,
                   channel_states=tuple(channel_states),
                   units=tuple(tuple(sorted(set(ch))) for ch in units))


def validate_cube(network: Network,
                  selected: Sequence[int],
                  targets: Sequence[int]) -> Tuple[Tuple[int, ...],
                                                   Tuple[int, ...]]:
    """校验并规整立方体：入选单元互异、非空，目标为 0/1。"""
    n = network.n
    sel = list(selected)
    if not sel:
        raise SpecError("立方体须至少选择 1 个单元")
    if len(set(sel)) != len(sel):
        raise SpecError("立方体所选单元必须互异")
    if any(not isinstance(u, int) or not 0 <= u < n for u in sel):
        raise SpecError("立方体含越界单元号")
    if len(targets) != len(sel):
        raise SpecError("目标值数量须与所选单元数量一致")
    if any(t not in (0, 1) for t in targets):
        raise SpecError("目标值只能为 0 或 1")
    order = sorted(range(len(sel)), key=lambda i: sel[i])
    sel_s = tuple(sel[i] for i in order)
    tgt_s = tuple(int(targets[i]) for i in order)
    return sel_s, tgt_s


def normalize_cube_payload(payload: dict, network: Network
                           ) -> Tuple[Tuple[int, ...], Tuple[int, ...]]:
    """
    支持三种提交写法：
      1) {"targets": [null,1,0,...]} 长度 N，null 表示未选；
      2) {"selected": [u,...], "targets": [t,...]}；
      3) {"pairs": [[u,t],...]}。
    """
    if not isinstance(payload, dict):
        raise SpecError("立方体负载必须是对象")
    if "pairs" in payload:
        pairs = payload["pairs"]
        if not isinstance(pairs, list):
            raise SpecError("pairs 必须是数组")
        sel = [pair[0] for pair in pairs]
        tgt = [pair[1] for pair in pairs]
    elif "selected" in payload:
        sel, tgt = payload.get("selected"), payload.get("targets", [])
        if not isinstance(sel, list) or not isinstance(tgt, list):
            raise SpecError("selected/targets 必须是数组")
    elif "targets" in payload:
        arr = payload["targets"]
        if not isinstance(arr, list) or len(arr) != network.n:
            raise SpecError("紧凑 targets 数组长度须为 N")
        sel, tgt = [], []
        for u, t in enumerate(arr):
            if t is None:
                continue
            if t not in (0, 1):
                raise SpecError("targets 元素只能为 0/1/null")
            sel.append(u)
            tgt.append(t)
    else:
        raise SpecError("立方体须提供 pairs、selected 或 targets 字段")
    return validate_cube(network, sel, tgt)


# --------------------------------------------------------------------------
# GF(2) 高斯-若尔当消元
# --------------------------------------------------------------------------

def _build_constraints(network: Network,
                       selected: Sequence[int],
                       targets: Sequence[int]
                       ) -> List[Tuple[int, int]]:
    """约束顺序固定：先钳位，再单元方程；返回 (位掩码, 右端 0/1)。"""
    cons: List[Tuple[int, int]] = []
    for c, st in enumerate(network.channel_states):
        if st == STATE_ZERO:
            cons.append((1 << c, 0))
        elif st == STATE_ONE:
            cons.append((1 << c, 1))
    for u, t in zip(selected, targets):
        mask = 0
        for c in network.units[u]:
            mask |= 1 << c
        cons.append((mask, int(t)))
    return cons


def gauss_jordan(cons: Sequence[Tuple[int, int]], m: int
                 ) -> Tuple[List[Tuple[int, int]], List[List[int]], int]:
    """
    返回 (消元后的行, 每行的来源系数列表, 主元列数)。
    若出现 0 = 1 矛盾行，该行掩码为 0、右端为 1，来源系数即矛盾证书。
    """
    rows = [(mask, rhs) for mask, rhs in cons]
    lineage = [[0] * len(cons) for _ in cons]
    for i in range(len(cons)):
        lineage[i][i] = 1
    pivot_row = 0
    pivot_cols = 0
    for col in range(m):
        bit = 1 << col
        cand = next((r for r in range(pivot_row, len(rows))
                     if rows[r][0] & bit), -1)
        if cand < 0:
            continue
        if cand != pivot_row:
            rows[pivot_row], rows[cand] = rows[cand], rows[pivot_row]
            lineage[pivot_row], lineage[cand] = lineage[cand], lineage[pivot_row]
        for r in range(len(rows)):
            if r != pivot_row and (rows[r][0] & bit):
                m0, r0 = rows[r]
                m1, r1 = rows[pivot_row]
                rows[r] = (m0 ^ m1, r0 ^ r1)
                lr, lp = lineage[r], lineage[pivot_row]
                lineage[r] = [a ^ b for a, b in zip(lr, lp)]
        pivot_row += 1
        pivot_cols += 1
    return rows, lineage, pivot_cols


def _particular_solution(rows: Sequence[Tuple[int, int]],
                         pivot_of: Sequence[int], m: int) -> Tuple[int, ...]:
    """由行阶梯构造一个可行特解（自由变量取 0）。"""
    xs = [0] * m
    for mask, rhs in rows:
        if mask == 0:
            continue
        pivot = next(c for c in range(m) if mask & (1 << c))
        s = rhs
        for c in range(pivot + 1, m):
            if mask & (1 << c):
                s ^= xs[c]
        xs[pivot] = s
    return tuple(xs)


# --------------------------------------------------------------------------
# 求解
# --------------------------------------------------------------------------

def _assignment_satisfies(xs_mask: int,
                          cons: Sequence[Tuple[int, int]]) -> bool:
    return all(((xs_mask & mask).bit_count() & 1) == rhs
               for mask, rhs in cons)


def solve(network: Network,
          selected: Sequence[int],
          targets: Sequence[int]) -> SolveResult:
    sel, tgt = validate_cube(network, selected, targets)
    m, p = network.m, network.p
    cons = _build_constraints(network, sel, tgt)
    rows, lineage, _ = gauss_jordan(cons, m)

    # 矛盾：存在 0 = 1 行
    bad = next((i for i, (mask, rhs) in enumerate(rows)
                if mask == 0 and rhs == 1), -1)
    if bad >= 0:
        return SolveResult(
            verdict=VERDICT_CONTRADICTION,
            certificate=tuple(lineage[bad]),
            constraints=tuple(cons),
            free_channels=tuple(c for c in range(m)
                                if network.channel_states[c] == STATE_FREE),
            p=p, m=m,
        )

    pivot_cols = {next(c for c in range(m) if mask & (1 << c))
                  for mask, _ in rows if mask}
    pivot_of = [-1] * m
    for mask, _ in rows:
        if mask:
            pc = next(c for c in range(m) if mask & (1 << c))
            pivot_of[pc] = pc
    particular = _particular_solution(rows, pivot_of, m)

    free_ch = tuple(c for c in range(m)
                    if network.channel_states[c] == STATE_FREE
                    and c not in pivot_cols)

    # 直接按总重量升序、同重量按置 1 号升序字典序枚举候选赋值。
    # 钳一通道在任何解中恒为 1；钳零通道恒为 0，不参与子集枚举。
    clamped_one_mask = sum(1 << c for c, s in
                           enumerate(network.channel_states)
                           if s == STATE_ONE)
    k1 = clamped_one_mask.bit_count()
    variable_ch = tuple(c for c in range(m)
                        if network.channel_states[c] != STATE_ONE)

    def first_feasible_up_to(max_weight: int):
        """返回重量 <= max_weight 的题目序最小可行解（置1号元组），无则 None。"""
        for w in range(k1, max_weight + 1):
            k = w - k1
            if k < 0 or k > len(variable_ch):
                continue
            for combo in itertools.combinations(variable_ch, k):
                xs_mask = clamped_one_mask
                for c in combo:
                    xs_mask |= 1 << c
                if _assignment_satisfies(xs_mask, cons):
                    return tuple(c for c in range(m)
                                 if xs_mask & (1 << c))
        return None

    best = first_feasible_up_to(p)
    if best is not None:
        return SolveResult(
            verdict=VERDICT_ENABLED,
            ones=best,
            weight=len(best),
            particular=particular,
            constraints=tuple(cons),
            free_channels=free_ch,
            p=p, m=m,
        )

    # 无 w<=P 解但高斯消元已确认系统不矛盾 -> 超限。
    # 关键：仅枚举到 P 即可判定（P<=4，候选数有界），不向高重量枚举以免超预算。
    # 特解由 RREF 构造，必然可行；其重量仅作参考下界，不声称是最小可行重量。
    return SolveResult(
        verdict=VERDICT_OVER_LIMIT,
        particular=particular,
        weight=sum(particular),
        constraints=tuple(cons),
        free_channels=free_ch,
        p=p, m=m,
    )
