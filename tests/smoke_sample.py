# -*- coding: utf-8 -*-
"""题目示例场景的快速冒烟测试（纯标准库，python -I 可跑）。"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import solver as S

def show(tag, r):
    print(f"{tag}: {r.verdict} ones={list(r.ones)} w={r.weight} "
          f"part={list(r.particular)} cert={list(r.certificate)}")

# 5 通道 4 单元 P=2，单元接 (0,1),(0,2),(0,3),(1,4)
units = [(0, 1), (0, 2), (0, 3), (1, 4)]
net = S.make_network(5, 4, 2, ["F"] * 5, units)
# 全 1：四个单元目标都为 1
sel, tgt = [0, 1, 2, 3], [1, 1, 1, 1]
r = S.solve(net, sel, tgt)
show("case1 全1", r)
assert r.verdict == S.VERDICT_ENABLED and list(r.ones) == [0, 4], r
# 复核所有约束
for mask, rhs in r.constraints:
    xs = sum(1 << c for c in r.ones)
    assert ((xs & mask).bit_count() & 1) == rhs

# 通道 4 钳零 -> 超限
net2 = S.make_network(5, 4, 2, ["F", "F", "F", "F", "0"], units)
r2 = S.solve(net2, sel, tgt)
show("case2 4钳零", r2)
assert r2.verdict == S.VERDICT_OVER_LIMIT, r2
assert r2.particular and len(r2.particular) == 5
for mask, rhs in r2.constraints:
    xs = sum(1 << i for i, b in enumerate(r2.particular) if b)
    assert ((xs & mask).bit_count() & 1) == rhs

# 复 4（再配同网）且 2 钳一、3 钳零 -> 矛盾
net3 = S.make_network(5, 4, 2, ["F", "F", "1", "0", "F"], units)
r3 = S.solve(net3, sel, tgt)
show("case3 2钳一3钳零", r3)
assert r3.verdict == S.VERDICT_CONTRADICTION, r3
# 证书校验：约束异或应为 (0,1)
cm, cr = 0, 0
for coef, (mask, rhs) in zip(r3.certificate, r3.constraints):
    if coef:
        cm ^= mask
        cr ^= rhs
assert cm == 0 and cr == 1, (cm, cr)
# 且证书至少选一条
assert sum(r3.certificate) >= 1

# 释放 3，P=3 -> 启用 [1,2,3]
net4 = S.make_network(5, 4, 3, ["F", "F", "1", "F", "F"], units)
r4 = S.solve(net4, sel, tgt)
show("case4 释3 P=3", r4)
assert r4.verdict == S.VERDICT_ENABLED and list(r4.ones) == [1, 2, 3], r4

# 额外：最小重量/字典序与暴力枚举一致性
import itertools, random
random.seed(7)

# 边界：目标全 0 的最小重量解应为全 0（w=0 启用）
net0 = S.make_network(6, 4, 2, ["F"] * 6,
                      [(0, 1), (2, 3), (4, 5), (0, 5)])
r0 = S.solve(net0, [0, 1, 2], [0, 0, 0])
assert r0.verdict == S.VERDICT_ENABLED and r0.ones == () and r0.weight == 0, r0
print("zero-weight edge OK")

# 多解字典序：x0⊕x1=1 的重量1解有 [0] 和 [1]，题目序取 [0]
netL = S.make_network(5, 4, 2, ["F"] * 5,
                      [(0, 1), (0, 2), (1, 3), (2, 4)])
rL = S.solve(netL, [0], [1])
assert rL.verdict == S.VERDICT_ENABLED and list(rL.ones) == [0], rL
print("multi-solution lex-min OK")
for trial in range(60):
    m = random.randint(4, 10)
    n = random.randint(4, 12)
    p = random.randint(1, 4)
    states = [random.choice(["F", "F", "F", "0", "1"]) for _ in range(m)]
    us = []
    for _ in range(n):
        k = random.randint(1, m)
        us.append(tuple(sorted(random.sample(range(m), k))))
    netx = S.make_network(m, n, p, states, us)
    ksel = random.randint(1, n)
    sx = random.sample(range(n), ksel)
    tx = [random.randint(0, 1) for _ in sx]
    rx = S.solve(netx, sx, tx)
    feasible = []
    for bits in itertools.product([0, 1], repeat=m):
        ok = True
        for c, st in enumerate(states):
            if st == "0" and bits[c] != 0: ok = False; break
            if st == "1" and bits[c] != 1: ok = False; break
        if not ok: continue
        for u, t in zip(sx, tx):
            v = 0
            for c in us[u]: v ^= bits[c]
            if v != t: ok = False; break
        if ok:
            feasible.append(bits)
    if not feasible:
        assert rx.verdict == S.VERDICT_CONTRADICTION, (trial, rx.verdict)
        continue
    feas_ones = sorted((tuple(c for c in range(m) if b[c]) for b in feasible),
                       key=lambda o: (len(o), o))
    best = feas_ones[0]
    if len(best) <= p:
        assert rx.verdict == S.VERDICT_ENABLED, trial
        assert rx.ones == best, (trial, rx.ones, best)
    else:
        assert rx.verdict == S.VERDICT_OVER_LIMIT, trial
print("ALL SMOKE TESTS PASSED")
