"""多目标：ε-约束法画 成本—碳排放 Pareto 前沿（也可对新鲜水）。"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd

from .case import Case
from .model import Options, run


def pareto(case: Case, n_points: int = 6, base: Options | None = None, metric: str = "emissions") -> pd.DataFrame:
    """metric = emissions 或 water。返回各点的成本、排放、用水、投资。"""
    base = base or Options()
    key, cap_field = ("emis", "emis_cap") if metric == "emissions" else ("water", "water_cap")
    r_cost = run(case, opt=base)                                   # 成本最优端
    r_min = run(case, opt=replace(base, objective=metric))         # 排放（或用水）最小端
    if not (r_cost["ok"] and r_min["ok"]):
        raise RuntimeError("端点求解失败")
    hi, lo = r_cost[key], r_min[key]
    rows = []
    for k, eps in enumerate(np.linspace(hi, lo, n_points)):
        r = r_cost if k == 0 else run(case, opt=replace(base, **{cap_field: float(eps) * (1 + 1e-6)}))
        if not r["ok"]:
            continue
        rows.append({"点": k, "年化总成本 万元": r["cost"] / 1e4, "碳排放 tCO2e": r["emis"],
                     "新鲜水 万m3": r["water"] / 1e4, "总投资 万元": r["capex"] / 1e4,
                     "所选技术": "、".join(sorted(set(r["capacities"]["技术"]))) if len(r["capacities"]) else "无"})
    df = pd.DataFrame(rows)
    if len(df) > 1:
        # 边际减排成本：相邻两点 成本增量 / 减排量（元/tCO2e 或 元/m3）
        dc = df["年化总成本 万元"].diff() * 1e4
        de = -df["碳排放 tCO2e" if metric == "emissions" else "新鲜水 万m3"].diff()
        if metric == "water":
            de = de * 1e4
        df["边际成本 元/单位"] = (dc / de).round(1)
    return df
