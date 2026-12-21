"""实时测算：改几个关键参数，立刻看投资收益怎么变；需要时再重新优化。

两种算法，别混：
  推算（秒级）：沿用已算好的方案，只把电价、气价、水价、投资额和节约兑现率改掉，再过一遍财务模型。
              方案不变，所以会略低估“价格变了以后换个更合适的方案”能多赚的钱。
  重新优化（10 秒到 1 分钟）：把价格改进案例，现状和方案各求解一次，再过财务模型。
"""
from __future__ import annotations

import copy
from dataclasses import replace

from .finance import FinanceInputs, evaluate
from .model import SCENARIOS, Options, run
from .sensitivity import scaled

PRICE_COSTS = {"电费": "elec", "燃气费": "gas", "水费": "water"}
# 滑块 -> 重新优化时调的因素（sensitivity.FACTORS 的名字）
FACTOR = {"elec": "电价（分时+上网）", "gas": "天然气价格", "water": "自来水价", "pv": "光伏单价", "bess": "储能单价"}
GRADE_RANK = {"C": 3, "B": 2, "A": 1}


def quick(case, base: dict, plan: dict, inp: FinanceInputs, elec=0.0, gas=0.0, water=0.0, capex=0.0, realise=1.0) -> dict:
    """各项变动用小数（0.1 = +10%）。realise：方案实际兑现多少比例的节约。返回 finance.evaluate 的结果。"""
    mult = {"电费": 1 + elec, "燃气费": 1 + gas, "水费": 1 + water}
    cats = [*mult, "污水厂运行"]
    b, p = copy.copy(base), copy.copy(plan)
    bc, pc = dict(base["costs"]), dict(plan["costs"])
    for k in cats:
        m = mult.get(k, 1.0)
        bc[k] = base["costs"][k] * m
        pc[k] = (base["costs"][k] - realise * (base["costs"][k] - plan["costs"][k])) * m
    b["costs"], p["costs"] = bc, pc
    b["cash_cost"] = base["cash_cost"] + sum(bc[k] - base["costs"][k] for k in cats)
    p["cash_cost"] = plan["cash_cost"] + sum(pc[k] - plan["costs"][k] for k in cats)
    p["capex_by_tech"] = {k: v * (1 + capex) for k, v in plan["capex_by_tech"].items()}
    return evaluate(case, b, p, inp)


def summary(f: dict) -> dict:
    return {"投资 万元": f["capex"] / 1e4, "年节约 万元": (f["saving_gross"] - f["om"]) / 1e4,
            "税后收益率 %": None if f["irr_post"] is None else f["irr_post"] * 100,
            "税后回收期 年": f["payback_post"] if f["payback_post"] < 100 else None, "净现值 万元": f["npv_post"] / 1e4}


def reoptimise(case, moves: dict, cp: float, inp: FinanceInputs, progress=None) -> dict:
    """moves: {"elec": 0.1, ...}（小数）。现状和全部措施各求解一次。"""
    c = case
    for k, v in moves.items():
        if v:
            c = scaled(c, FACTOR[k], 1 + v)
    s0 = run(c, opt=replace(SCENARIOS["S0 现状（不投资）"], carbon_price=cp))
    if progress:
        progress(0.5, "现状已求解，正在求解全部措施…")
    s3 = run(c, opt=replace(list(SCENARIOS.values())[-1], carbon_price=cp))
    if not (s0["ok"] and s3["ok"]):
        raise RuntimeError(f"求解失败：{s0['status']} / {s3['status']}")
    return {"base": s0, "plan": s3, "fin": evaluate(c, s0, s3, inp), "case": c}


def grade(case, kind: str) -> str:
    """滑块旁的可信度标签：该参数在案例里的最差等级（A 已核实 / B 可信二手 / C 假设）。"""
    pat = {"elec": ("profile", "price_elec"), "gas": ("info", "price_ng_per_Nm3"), "water": ("info", "price_tap_water_per_m3"),
           "pv": ("tech", "pv"), "bess": ("tech", "bess")}[kind]
    if pat[0] == "profile":
        d = case.profiles[(case.profiles["carrier"] == pat[1])]
        qs = d["quality"] if "quality" in d else []
    elif pat[0] == "info":
        d = case.info_df[case.info_df["key"] == pat[1]]
        qs = d["quality"] if "quality" in d else []
    else:
        d = case.tech_df[(case.tech_df["tech_id"] == pat[1]) & case.tech_df["param"].astype(str).str.contains("capex")]
        qs = d["quality"] if "quality" in d else []
    qs = [str(q) for q in qs if str(q) in GRADE_RANK]
    return max(qs, key=GRADE_RANK.get) if qs else "—"
