"""成本分摊：合作博弈。

c(S) = 联盟 S 的企业一起优化（共享园区设施只服务 S）时的最小年化成本。
联合节约 v(S) = Σ_{i∈S} c({i}) − c(S)。按 Shapley 值分节约，
再检验"核心"稳定性：任何子联盟都不会因为单干/小团体更划算而退出。
企业数 n ≤ 8 时直接枚举 2^n − 1 个联盟。
"""
from __future__ import annotations

from itertools import combinations
from math import factorial

import pandas as pd

from .case import Case
from .model import Options, run, SCENARIOS


def coalition_costs(case: Case, opt: Options | None = None, progress=None) -> dict[frozenset, float]:
    E = case.enterprises
    if len(E) > 8:
        raise ValueError("企业超过 8 家，请改用抽样近似 Shapley")
    opt = opt or Options()
    costs = {}
    coalitions = [frozenset(c) for k in range(1, len(E) + 1) for c in combinations(E, k)]
    for n, S in enumerate(coalitions):
        r = run(case, members=sorted(S), opt=opt)
        if not r["ok"]:
            raise RuntimeError(f"联盟 {sorted(S)} 求解失败：{r['status']}")
        costs[S] = r["cost"]
        if progress:
            progress((n + 1) / len(coalitions), sorted(S))
    return costs


def shapley(players: list[str], v: dict[frozenset, float]) -> dict[str, float]:
    n = len(players)
    phi = {}
    for i in players:
        others = [p for p in players if p != i]
        total = 0.0
        for k in range(n):
            for S in combinations(others, k):
                S = frozenset(S)
                w = factorial(k) * factorial(n - k - 1) / factorial(n)
                total += w * (v.get(S | {i}, 0.0) - v.get(S, 0.0))
        phi[i] = total
    return phi


def allocate(case: Case, opt: Options | None = None, progress=None) -> dict:
    E = case.enterprises
    c = coalition_costs(case, opt, progress)
    v = {S: sum(c[frozenset([i])] for i in S) - c[S] for S in c}   # 节约
    v[frozenset()] = 0.0
    phi = shapley(E, v)
    base = {s: run(case, members=[s], opt=SCENARIOS["S0 现状（不投资）"])["cost"] for s in E}
    rows = []
    for s in E:
        alone = c[frozenset([s])]
        alloc = alone - phi[s]
        rows.append({"企业": s, "现状年成本 万元": base[s] / 1e4, "单干最优 万元": alone / 1e4,
                     "联合后分摊 万元": alloc / 1e4, "分到的联合节约 万元": phi[s] / 1e4,
                     "相对现状节约 万元": (base[s] - alloc) / 1e4})
    table = pd.DataFrame(rows)
    # 核心检验：每个联盟分摊之和 ≤ 该联盟自行合作成本
    alloc = {s: c[frozenset([s])] - phi[s] for s in E}
    viol = []
    for S, cs in c.items():
        excess = sum(alloc[i] for i in S) - cs
        if excess > 1e-4 * max(1.0, abs(cs)):
            viol.append({"联盟": "、".join(sorted(S)), "超出 万元": excess / 1e4})
    coal = pd.DataFrame([{"联盟": "、".join(sorted(S)), "企业数": len(S), "合作成本 万元": c[S] / 1e4,
                          "联合节约 万元": v[S] / 1e4} for S in c]).sort_values(["企业数", "联盟"])
    return {"table": table, "coalitions": coal, "core_violations": pd.DataFrame(viol),
            "in_core": len(viol) == 0, "grand_saving": v[frozenset(E)] / 1e4}
