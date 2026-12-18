"""电费优化和绿电组合。都在同一个优化模型里算，和光伏、储能争同一份峰谷差价时不会重复计算。

电费优化三件事：
  错峰      同一天内把一部分用电挪到低价时段，总量不变
  基本电费  按变压器容量交，还是按最高功率（需量）交，每家各选便宜的；合同需量不低于容量的 40%（发改办价格〔2016〕1583 号）
  功率因数  标准 0.90，低了加收、高了减收（（83）水电财字第 215 号，表一）。在优化之后单独计算
绿电组合：给定绿电比例和直供比例，求屋顶光伏、车棚空地光伏、绿电交易、绿证的最低成本搭配。
"""
from __future__ import annotations

import math
from dataclasses import replace

import pandas as pd

from .model import Options, run, transformer_kva
from .zerocarbon import REF, account, params

OFF = dict(pv=False, bess=False, hp=False, cascade=False, reuse=False, anaerobic=False)
BASIC_ZH = {"demand": "按最高功率", "capacity": "按变压器容量"}


def cert_price() -> float:
    """绿证单独交易均价，元/MWh。"""
    d = pd.read_csv(REF / "prices_costs.csv", encoding="utf-8-sig").set_index("param_id")
    return float(d.at["gec_price_2026", "value"])


def pf_adjust(pf: float) -> float:
    """功率因数对应的电费增减比例（标准值 0.90）。正数为加收。"""
    x = math.floor(pf * 100 + 0.5 + 1e-9)            # 两数之间四舍五入到 0.01
    if x >= 90:
        return -min(0.75, 0.15 * (x - 90)) / 100
    up = 0.5 * (90 - max(x, 70)) + 1.0 * max(0, 70 - max(x, 65)) + 2.0 * max(0, 65 - x)
    return up / 100


def power_factor(case, s: str) -> tuple[float, bool]:
    """现在的功率因数和是否为假设值。没填时按刚好达标的 0.90。"""
    row = case.sites.loc[case.sites["site_id"].astype(str) == s]
    v = pd.to_numeric(row["power_factor"], errors="coerce").iloc[0] if "power_factor" in row else float("nan")
    return (float(v), False) if v == v and 0.3 < v <= 1 else (params()["pf_standard"], True)


def bills(case, r: dict) -> pd.DataFrame:
    """每家企业的电费构成和功率因数。光伏减少了购入的有功，无功没有减少，所以功率因数会变低。"""
    price, p, rows = case.park_series("price_elec"), params(), []
    dc, cc = case.info("demand_charge_per_kW_month", 0.0), case.info("capacity_charge_per_kVA_month", 0.0)
    for s, g in r["dispatch"].groupby("site", sort=False):
        w = g["day_type"].map(case.days)
        energy = sum(a * b * price[(d, h)] for a, b, d, h in zip(w, g["购电"], g["day_type"], g["hour"]))
        grid, load = (w * g["购电"]).sum(), (w * (g["购电"] + g["光伏自用"] + g["储能放电"] - g["储能充电"])).sum()
        b, (kva, kva_guess), (pf0, pf_guess) = r["basic"][s], transformer_kva(case, s), power_factor(case, s)
        q = (load - 1000 * case.pv_existing_used(s)) * math.tan(math.acos(pf0))
        pf = grid / math.hypot(grid, q) if grid else 1.0
        bill = energy + b["费用"]
        adj = bill * pf_adjust(pf)
        dq = max(0.0, q - grid * math.tan(math.acos(0.95)))
        kvar = dq / 8760 / 0.6                                          # 补偿设备按平均利用率 60% 配
        save = adj + bill * p["pf_max_bonus"] / 100 if kvar else 0.0
        rows.append({"site_id": s, "变压器 kVA": kva, "最高购电 kW": b["最高购电 kW"], "购电 MWh": grid / 1000, "电量电费 万元": energy / 1e4,
                     "基本电费 万元": b["费用"] / 1e4, "计费方式": BASIC_ZH["capacity" if b["按容量"] else "demand"],
                     "若按最高功率 万元": 12 * dc * max(b["最高购电 kW"], p["demand_floor"] / 100 * kva) / 1e4, "若按容量 万元": 12 * cc * kva / 1e4,
                     "功率因数": pf, "功率因数增减 万元": adj / 1e4, "补偿 kvar": kvar, "补偿投资 万元": kvar * p["comp_capex"] / 1e4, "补偿后每年省 万元": save / 1e4,
                     "容量为假设": kva_guess, "功率因数为假设": pf_guess})
    return pd.DataFrame(rows)


def _must(r: dict, what: str) -> dict:
    if not r["ok"]:
        raise RuntimeError(f"{what}没有求出结果：{r['status']}")
    return r


def optimize_bill(case, shift: float = 0.1, now: str = "demand", base: Options | None = None, progress=None) -> dict:
    """五次优化：现状 → 错峰 → 再选计费方式；只做投资；投资、错峰、计费一起做。"""
    b = base or Options()
    plans = [("现状", replace(b, **OFF, basic=now)), ("只错峰", replace(b, **OFF, basic=now, shift=shift)), ("错峰，再选计费方式", replace(b, **OFF, basic="best", shift=shift)),
             ("只做投资方案", replace(b, basic=now)), ("投资、错峰、计费一起优化", replace(b, basic="best", shift=shift))]
    res = {}
    for i, (n, o) in enumerate(plans):
        if progress:
            progress(i / len(plans), n)
        res[n] = _must(run(case, opt=o), n)
    c = {n: r["cost"] / 1e4 for n, r in res.items()}
    names = [n for n, _ in plans]
    cap = lambda r, t: r["capacities"].loc[r["capacities"]["技术"] == t, "容量"].sum() if len(r["capacities"]) else 0.0
    table = pd.DataFrame([{"方案": n, "电费 万元": r["costs"]["电费"] / 1e4, "总投资 万元": r["capex"] / 1e4, "储能 MWh": cap(r, "储能") / 1000,
                           "挪动电量 MWh": r["shifted_MWh"], "年总成本 万元": c[n], "比现状每年省 万元": c["现状"] - c[n]} for n, r in res.items()])
    free, inv, joint = c["现状"] - c[names[2]], c["现状"] - c[names[3]], c["现状"] - c[names[4]]
    return {"table": table, "results": res, "shift_save": c["现状"] - c[names[1]], "basic_save": c[names[1]] - c[names[2]], "free": free, "invest": inv,
            "joint": joint, "overlap": free + inv - joint, "bills": {n: bills(case, res[n]) for n in (names[0], names[3], names[4])}}


def flex_compare(case, ev_flex: float = 0.6, buffer_h: float = 2.0, base: Options | None = None, progress=None) -> dict:
    """充电站和冷库的灵活性：都在投资优化里算，再逐项打开，看各自多省多少。

    基本电费都用“按容量和按最高功率里选便宜的”，因为充电站的功率受变压器限制。
    """
    b = replace(base or Options(), basic="best", ev_flex=ev_flex, cold_buffer_h=buffer_h)
    plans = [("现状，不投资", replace(b, **OFF)), ("只做投资", b), ("再加充电站优化", replace(b, ev=True)), ("再加冷库蓄冷", replace(b, cold=True)),
             ("充电站和冷库都做", replace(b, ev=True, cold=True)), ("再加免基本电费", replace(b, ev=True, cold=True, ev_exempt=True))]
    res = {}
    for i, (n, o) in enumerate(plans):
        if progress:
            progress(i / len(plans), n)
        res[n] = _must(run(case, opt=o), n)
    names, c = [n for n, _ in plans], {n: r["cost"] / 1e4 for n, r in res.items()}
    table = pd.DataFrame([{"方案": n, "年总成本 万元": c[n], "比只做投资多省 万元": c[names[1]] - c[n], "电费 万元": r["costs"]["电费"] / 1e4, "总投资 万元": r["capex"] / 1e4,
                           "储能 MWh": (r["capacities"].loc[r["capacities"]["技术"] == "储能", "容量"].sum() if len(r["capacities"]) else 0.0) / 1000,
                           "挪动电量 MWh": r["shifted_MWh"], "碳排放 t": r["emis"]} for n, r in res.items()])
    kinds = case.sites["flex"].astype(str) if "flex" in case.sites else pd.Series("", index=case.sites.index)
    sites = {k: case.sites.loc[kinds == k, "site_id"].astype(str).tolist() for k in ("ev", "cold")}
    return {"table": table, "results": res, "sites": sites, "saving_ev": c[names[1]] - c[names[2]], "saving_cold": c[names[1]] - c[names[3]],
            "saving_both": c[names[1]] - c[names[4]], "saving_exempt": c[names[4]] - c[names[5]]}


def green_mix(case, shares=(0.5, 0.7, 0.9, 1.0), direct: float = 0.5, pv_extra: float = 1.0, certs: bool = True, trade: float | None = None,
              cert: float | None = None, base: Options | None = None, progress=None) -> pd.DataFrame:
    """第一行是不设目标的最低成本方案，其余每行一个绿电比例。达不到的行标“做不到”。"""
    p = params()
    cert = cert_price() if cert is None else cert
    trade = case.info("green_premium_per_MWh", p["green_power_premium_jiangsu"]) if trade is None else trade
    opt = replace(base or Options(), pv_extra=pv_extra, pv_extra_premium=p["pv_extra_premium"] / 100, trade_price=trade, cert_price=cert if certs else None,
                  export_price=case.info("price_pv_market", case.info("price_pv_export")))
    rows, ref = [], None
    for i, x in enumerate([None, *shares]):
        if progress:
            progress(i / (len(shares) + 1), "不设目标" if x is None else f"绿电 {x:.0%}")
        r = run(case, opt=opt if x is None else replace(opt, green_share=x, direct_share=min(direct, x)))
        name = "不设目标" if x is None else f"{x:.0%}"
        if not r["ok"]:
            if x is None:
                _must(r, name)
            rows.append({"绿电目标": name, "结果": "做不到"})
            continue
        ref = r["cost"] if ref is None else ref
        g, cap = r["green"], r["capacities"]
        size = lambda t: cap.loc[cap["技术"] == t, "容量"].sum() / 1000
        a = account(case, r, g["绿电交易"] + g["绿证"])
        rows.append({"绿电目标": name, "结果": "可行", "屋顶光伏 MWp": size("屋顶光伏"), "车棚空地光伏 MWp": size("车棚空地光伏"), "储能 MWh": size("储能"),
                     "直供 MWh": g["直供"], "绿电交易 MWh": g["绿电交易"], "绿证 MWh": g["绿证"], "其余网电 MWh": r["use_MWh"] - sum(g.values()),
                     "直供占比 %": 100 * g["直供"] / r["use_MWh"], "绿电占比 %": 100 * sum(g.values()) / r["use_MWh"],
                     "总投资 万元": r["capex"] / 1e4, "买绿电和绿证 万元": r["costs"].get("绿电溢价和绿证", 0.0) / 1e4, "年总成本 万元": r["cost"] / 1e4,
                     "比不设目标多花 万元": (r["cost"] - ref) / 1e4, "碳排放 t": a["co2"], "单位能耗碳排放": a["intensity"],
                     "上网占发电 %": 100 * r["pv_flow"]["上网"] / r["pv_flow"]["发电"] if r["pv_flow"]["发电"] else 0.0})
    return pd.DataFrame(rows)
