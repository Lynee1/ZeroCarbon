"""敏感性分析：关键参数变动后重新优化，看节约额、减排量和所选技术是否改变。

每个点都重新求解"现状"和"优化方案"，所以结果回答的是"如果当初参数就是这样，最优方案会怎样"，
不是"方案建成后参数变化会亏多少"。
"""
from __future__ import annotations

from dataclasses import replace

import pandas as pd

from .case import Case
from .model import SCENARIOS, Options, run

# 显示名 -> [(表, 键, 参数), ...]；同一行里的参数一起按比例变动
FACTORS: dict[str, list[tuple]] = {
    "电价（分时+上网）": [("profile", "price_elec", None), ("info", "price_pv_export", None)],
    "天然气价格": [("info", "price_ng_per_Nm3", None)],
    "自来水价": [("info", "price_tap_water_per_m3", None)],
    "需量电价": [("info", "demand_charge_per_kW_month", None)],
    "光伏单价": [("tech", "pv", "capex_per_kWp")],
    "储能单价": [("tech", "bess", "capex_per_kWh")],
    "热泵单价": [("tech", "hp", "capex_per_kW"), ("tech", "hp", "capex_fixed")],
    "厌氧系统投资": [("tech", "anaerobic", "capex_per_kgCODd"), ("tech", "anaerobic", "capex_fixed")],
    "折现率": [("info", "discount_rate", None)],
    "电网排放因子": [("info", "ef_grid_tCO2_per_MWh", None)],
}


def scaled(case: Case, factor: str, mult: float) -> Case:
    """返回某个因素按 mult 倍变动后的新案例，原案例不变。"""
    info, tech, prof = case.info_df.copy(), case.tech_df.copy(), case.profiles.copy()
    for df in (info, tech, prof):
        df["value"] = df["value"].astype(float)
    for kind, key, param in FACTORS[factor]:
        if kind == "info":
            df, mask = info, info["key"] == key
        elif kind == "tech":
            df, mask = tech, (tech["tech_id"] == key) & (tech["param"] == param)
        else:
            df, mask = prof, (prof["site_id"] == "_park") & (prof["carrier"] == key)
        df.loc[mask, "value"] *= mult
    return replace(case, info_df=info, tech_df=tech, profiles=prof, _cache={})


def _techs(r: dict) -> set[str]:
    return {k for k, v in r["capex_by_tech"].items() if v > 1.0}


def _point(case: Case, opt: Options) -> dict:
    s0 = run(case, opt=replace(SCENARIOS["S0 现状（不投资）"], carbon_price=opt.carbon_price))
    s3 = run(case, opt=opt)
    if not (s0["ok"] and s3["ok"]):
        raise RuntimeError(f"敏感性分析求解失败：{s0['status']} / {s3['status']}")
    return {"年净节约 万元": (s0["cost"] - s3["cost"]) / 1e4, "减排 tCO2e": s0["emis"] - s3["emis"],
            "总投资 万元": s3["capex"] / 1e4, "_techs": _techs(s3)}


def _change(base: set[str], now: set[str]) -> str:
    parts = [f"+{t}" for t in sorted(now - base)] + [f"−{t}" for t in sorted(base - now)]
    return "、".join(parts) or "不变"


def tornado(case: Case, opt: Options | None = None, pct: float = 0.3, factors: list[str] | None = None,
            progress=None) -> dict:
    """每个因素单独 ±pct。返回 base（基准点）和 table（每个因素高、低两行）。"""
    opt = opt or Options()
    factors = factors or list(FACTORS)
    base = _point(case, opt)
    rows = []
    n = 2 * len(factors)
    for k, f in enumerate(factors):
        for j, mult in enumerate((1 - pct, 1 + pct)):
            p = _point(scaled(case, f, mult), opt)
            rows.append({"因素": f, "变动": f"{mult - 1:+.0%}", "倍数": mult,
                         **{c: v for c, v in p.items() if c != "_techs"},
                         "节约变化 万元": p["年净节约 万元"] - base["年净节约 万元"],
                         "技术组合变化": _change(base["_techs"], p["_techs"])})
            if progress:
                progress((2 * k + j + 1) / n, f)
    return {"base": base, "table": pd.DataFrame(rows)}


def sweep(case: Case, factor: str, mults: list[float], opt: Options | None = None, progress=None) -> pd.DataFrame:
    """单因素扫描，用来找技术被选中或被淘汰的临界点。"""
    opt = opt or Options()
    base = _point(case, opt)["_techs"]
    rows = []
    for k, mult in enumerate(mults):
        p = _point(scaled(case, factor, mult), opt)
        rows.append({"倍数": mult, **{c: v for c, v in p.items() if c != "_techs"},
                     "所选技术": "、".join(sorted(p["_techs"])) or "无", "技术组合变化": _change(base, p["_techs"])})
        if progress:
            progress((k + 1) / len(mults), f"{factor} ×{mult:g}")
    return pd.DataFrame(rows)
