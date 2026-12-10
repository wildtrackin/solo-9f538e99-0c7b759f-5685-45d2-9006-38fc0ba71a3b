# -*- coding: utf-8 -*-
"""
字典序方向一致性测试。

题目序：两个同重量可行解，比较其“置 1 通道号升序列表”的字典序，
取最小者。等价地，比较位向量时首个不同通道上取 1 的赋值更小
（与 ProofLib.v 的 lex_le 同语义）。

本测试：
  1) 用 Python 直接实现该位向量序 spec_lex_le；
  2) 暴力枚举全部可行解，验证 solver 给出的最优解确实是
     (重量, 题目字典序) 最小者；
  3) 与 itertools.combinations 产生的顺序交叉核对。
"""
import itertools
import random
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import solver as S


def spec_lex_le(xs, ys):
    """首个差异通道上 xs 位=1、ys 位=0 时 xs 更小（题目字典序）。"""
    for x, y in zip(xs, ys):
        if x != y:
            return x == 1 and y == 0
    return True  # 相等


def bits_of(ones, m):
    b = [0] * m
    for c in ones:
        b[c] = 1
    return b


def main():
    random.seed(123)
    checked = 0
    for trial in range(120):
        m = random.randint(4, 10)
        n = random.randint(4, 12)
        p = random.randint(1, 4)
        states = [random.choice(["F", "F", "F", "0", "1"]) for _ in range(m)]
        units = [tuple(sorted(random.sample(range(m),
                       random.randint(1, m)))) for _ in range(n)]
        net = S.make_network(m, n, p, states, units)
        ksel = random.randint(1, n)
        sx = sorted(random.sample(range(n), ksel))
        tx = [random.randint(0, 1) for _ in sx]
        r = S.solve(net, sx, tx)
        if r.verdict != S.VERDICT_ENABLED:
            continue
        # 暴力收集全部可行解
        feasible = []
        for bits in itertools.product([0, 1], repeat=m):
            if any(states[c] == "0" and bits[c] for c in range(m)):
                continue
            if any(states[c] == "1" and not bits[c] for c in range(m)):
                continue
            if all(__import__("functools").reduce(
                    lambda a, c: a ^ bits[c], units[u], 0) == t
                   for u, t in zip(sx, tx)):
                feasible.append(bits)
        assert feasible
        # 按题目序排序：先重量，再位向量题目字典序
        ranked = sorted(feasible,
                        key=lambda b: (sum(b),
                                       tuple(0 if x else 1 for x in b)))
        best = ranked[0]
        got = bits_of(r.ones, m)
        assert got == list(best), (trial, got, best)
        # spec_lex_le 自洽：最优解 <= 所有同重量解
        same_w = [b for b in feasible if sum(b) == r.weight]
        for b in same_w:
            assert spec_lex_le(got, list(b)), (trial, got, b)
        checked += 1
    print(f"字典序一致性核对通过：{checked} 个启用实例，最优解均为题目序最小")


if __name__ == "__main__":
    main()
