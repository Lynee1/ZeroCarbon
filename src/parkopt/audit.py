"""数据和机理检查：用独立的算法把模型的结果重算一遍，再核对数据是否在合理范围、是否和资料总量一致。

每项检查返回 (类别, 检查, 结果, 说明)，结果是 通过 / 提醒 / 不通过。
  不通过：模型自身不一致，或和资料总量对不上，必须先修。
  提醒：数据可能有问题，需要人看一眼，不影响计算。
"""
from __future__ import annotations

import re
from dataclasses import replace

import pandas as pd

from .case import Case
from .model import SCENARIOS, run
from .params import ParamStore
from .portfolio import facility_type
from .zerocarbon import REF, account

OK, WARN, FAIL = "通过", "提醒", "不通过"
S0, S3 = list(SCENARIOS.values())[0], list(SCENARIOS.values())[-1]

# 合理范围：(键所在表, 键或参数, 下限, 上限, 单位)。超出只提醒。范围取自参考库里的上下限和常识，不是标准。
RANGES = [("info", "ef_grid_tCO2_per_MWh", 0.1, 1.0, "tCO2/MWh"), ("info", "price_ng_per_Nm3", 1.5, 6.0, "元/m3"), ("info", "price_tap_water_per_m3", 1.0, 12.0, "元/m3"),
          ("info", "demand_charge_per_kW_month", 15, 60, "元/kW·月"), ("info", "capacity_charge_per_kVA_month", 10, 40, "元/kVA·月"), ("info", "discount_rate", 0.03, 0.12, "-"),
          ("info", "price_pv_export", 0.15, 0.5, "元/kWh"), ("tech", "pv.capex_per_kWp", 2000, 5000, "元/kWp"), ("tech", "pv.kWp_per_m2", 0.08, 0.2, "kWp/m2"),
          ("tech", "bess.capex_per_kWh", 500, 2000, "元/kWh"), ("tech", "bess.rt_eff", 0.8, 0.95, "-"), ("tech", "bess.c_rate", 0.25, 1.0, "1/h"),
          ("tech", "hp.carnot_eff", 0.3, 0.65, "-"), ("tech", "hp.capex_per_kW", 800, 5000, "元/kW")]
EUI = {"warehouse": (5, 100), "cold": (150, 500), "sorting": (20, 150), "office": (20, 200), "tower": (40, 160), "gov": (40, 160), "teach": (20, 120), "lab": (50, 250),
       "library": (30, 150), "dorm": (10, 60), "canteen": (60, 300), "gym": (15, 120), "hotel": (60, 200), "retail": (60, 250), "conf": (30, 150), "ward": (80, 260), "clinic": (60, 200)}


def _row(cat, name, res, note=""):
    return {"类别": cat, "检查": name, "结果": res, "说明": note}


def _tol(a, b, rel):
    return abs(a - b) <= rel * max(abs(a), abs(b), 1e-9)


def mechanism(case: Case, r0: dict, r3: dict) -> list[dict]:
    out, E = [], case.enterprises
    # 1 电量：不投资时，购电 + 已有光伏自用 = 年用电（含污水厂）
    park_e = r0["park"]["污水厂用电 MWh"]
    need = sum(case.annual_val(s, "elec_MWh") for s in E) + park_e
    out.append(_row("守恒", "现状：购电 + 光伏自用 = 年用电", OK if _tol(r0["use_MWh"], need, 1e-6) else FAIL, f"模型 {r0['use_MWh']:,.1f}，数据 {need:,.1f} MWh"))
    # 2 水：每家 自来水 + 再生水 + 梯级来水 = 取水需求
    led = r3["ledger"].set_index("企业")
    bad = [s for s in E if not _tol(led.loc[s, "自来水 万m3"] + led.loc[s, "再生水 万m3"] + led.loc[s, "梯级来水 万m3"],
                                      sum(case.annual_val(s, c) for c in ("water_P_m3", "water_U_m3", "water_L_m3")) / 1e4, 1e-4)]
    out.append(_row("守恒", "全部措施：每家的水来源之和 = 取水需求", OK if not bad else FAIL, "、".join(bad)))
    # 3 光伏：年发电 = 容量 × 年利用小时；去向之和 = 发电
    pv = case.park_series("pv")
    yld = sum(case.days(d) * v for (d, _), v in pv.items())
    src = case.profiles.loc[(case.profiles["site_id"] == "_park") & (case.profiles["carrier"] == "pv"), "source"].iloc[0]
    pid = re.findall(r"\[(\w+)\]", str(src))
    want = ParamStore(REF).get(pid[0]) if pid and ParamStore(REF).has(pid[0]) else None
    out.append(_row("光伏", "光伏曲线折合的年利用小时 = 参考库取值", WARN if want is None else OK if _tol(yld, want, 5e-3) else FAIL, f"曲线 {yld:,.0f} h" + (f"，参考库 {want:,.0f} h" if want else "，没有找到引用的参考库编号")))
    f = r3["pv_flow"]
    out.append(_row("光伏", "发电 = 自用 + 存入储能 + 共享 + 上网 + 弃电", OK if _tol(f["发电"], sum(f[k] for k in f if k != "发电"), 1e-6) else FAIL, f"发电 {f['发电']:,.0f} MWh"))
    # 4 储能：每个典型日充放电守恒（往返效率只在充放电之间损耗）
    d, eta = r3["dispatch"], case.tech("bess", "rt_eff") ** 0.5
    g = d.groupby(["site", "day_type"])[["储能充电", "储能放电"]].sum()
    gap = (g["储能充电"] * eta - g["储能放电"] / eta).abs().max() if len(g) else 0.0
    out.append(_row("储能", "每个典型日充放电守恒", OK if gap < 1e-3 * max(1.0, g["储能充电"].max() if len(g) else 1) else FAIL, f"最大偏差 {gap:.3f} kWh"))
    both = ((d["储能充电"] > 1) & (d["储能放电"] > 1)).mean() if len(d) else 0
    out.append(_row("储能", "同一小时既充又放的比例", OK if both < 0.01 else WARN, f"{both:.1%}"))
    # 5 电费重算（污水厂没有用电时才能只用小时曲线核对）
    if park_e < 1e-6:
        price = case.park_series("price_elec")
        dc = case.info("demand_charge_per_kW_month", 0.0)
        w = d["day_type"].map(case.days)
        e = sum(a * b * price[(x, h)] for a, b, x, h in zip(w, d["购电"], d["day_type"], d["hour"]))
        pk = d.groupby("site")["购电"].max().sum()
        feed = case.info("price_pv_export")
        recon = e + 12 * dc * pk - feed * f["上网"] * 1000
        out.append(_row("电费", "全部措施：电费 = 小时购电 × 电价 + 需量费 − 上网收入", OK if _tol(recon, r3["costs"]["电费"], 1e-4) else FAIL, f"重算 {recon / 1e4:,.1f} 万，模型 {r3['costs']['电费'] / 1e4:,.1f} 万"))
    # 6 投资不会比现状更贵
    out.append(_row("优化", "全部措施的年总成本 ≤ 现状", OK if r3["cost"] <= r0["cost"] * 1.001 else FAIL, f"{r3['cost'] / 1e4:,.0f} 万 vs {r0['cost'] / 1e4:,.0f} 万"))
    return out


def data_checks(case: Case, r0: dict) -> list[dict]:
    out = []
    for sheet, key, lo, hi, unit in RANGES:
        if sheet == "info":
            v = case.info(key, float("nan"))
        else:
            t, p = key.split(".")
            v = case.tech(t, p, float("nan"))
        if v != v:
            continue
        out.append(_row("范围", f"{key} = {v:g} {unit}", OK if lo <= v <= hi else WARN, f"合理范围 {lo:g}–{hi:g}"))
    price = case.park_series("price_elec")
    out.append(_row("范围", "分时电价最低、最高（元/kWh）", OK if 0.15 <= min(price.values()) and max(price.values()) <= 1.6 else WARN, f"{min(price.values()):.3f}–{max(price.values()):.3f}"))
    kind = dict(zip(case.sites["site_id"].astype(str), case.sites["kind"].astype(str))) if "kind" in case.sites else {}
    for s in case.enterprises:
        area = case.site_attr(s, "annual_output") if str(case.sites.loc[case.sites["site_id"] == s, "output_unit"].iloc[0]) == "m²" else 0
        if area and s in EUI:
            eui = case.annual_val(s, "elec_MWh") * 1000 / area
            lo, hi = EUI[s]
            out.append(_row("范围", f"{s} 单位面积用电 {eui:.0f} kWh/m²", OK if lo <= eui <= hi else WARN, f"常见范围 {lo}–{hi}，范围是经验值"))
    for sheet, df in (("sites", case.sites), ("annual", case.annual), ("info", case.info_df), ("tech", case.tech_df)):
        q = df.get("quality", pd.Series(dtype=str)).astype(str).str.upper()
        if len(q):
            out.append(_row("数据质量", f"{sheet} 表 C 级（估算）占比", OK if (q == "C").mean() < 0.5 else WARN, f"{(q == 'C').sum()} / {len(q)}"))
    # 资料总量
    m = case.meta
    if "anchor_use_MWh" in m:
        extra = case.accounting
        add = 0.0
        if extra is not None:
            for x in extra[extra["status"] == "已填"].to_dict("records"):
                for c in ("co2e_t", "co2_t"):
                    if x.get(c) == x.get(c) and x.get(c) is not None:
                        add += float(x[c])
                        break
        out.append(_row("资料总量", "用电与资料一致", OK if _tol(r0["use_MWh"], float(m["anchor_use_MWh"]), 1e-4) else FAIL, f"{r0['use_MWh']:,.1f} vs {float(m['anchor_use_MWh']):,.1f} MWh"))
        if "anchor_co2e_t" in m:                      # 真实案例常常只有总用电，没有排放和综合能耗，有哪项查哪项
            co2 = r0["emis"] + add
            out.append(_row("资料总量", "位置法排放与资料一致", OK if _tol(co2, float(m["anchor_co2e_t"]), 5e-3) else FAIL, f"{co2:,.0f} vs {float(m['anchor_co2e_t']):,.0f} t"))
        if "anchor_tce" in m:
            tce = account(case, r0)["tce"]
            out.append(_row("资料总量", "综合能耗与资料一致（折标系数不同，容许 5%）", OK if _tol(tce, float(m["anchor_tce"]), 5e-2) else WARN, f"{tce:,.0f} vs {float(m['anchor_tce']):,.0f} tce"))
    return out


def audit_case(path) -> dict:
    case = Case.from_excel(path)
    r0, r3 = run(case, opt=S0), run(case, opt=S3)
    rows = mechanism(case, r0, r3) + data_checks(case, r0)
    return {"案例": case.name, "类型": facility_type(case), "rows": rows,
            "结果": {"现状年成本 万元": r0["cost"] / 1e4, "全部措施年成本 万元": r3["cost"] / 1e4, "总投资 万元": r3["capex"] / 1e4, "现状碳排放 t": r0["emis"], "全部措施碳排放 t": r3["emis"]}}


def render(reports: list[dict]) -> str:
    out = ["# 数据与机理检查", ""]
    n = {OK: 0, WARN: 0, FAIL: 0}
    for rp in reports:
        for r in rp["rows"]:
            n[r["结果"]] += 1
    out += [f"通过 {n[OK]} 项，提醒 {n[WARN]} 项，不通过 {n[FAIL]} 项。", ""]
    for rp in reports:
        out += [f"## {rp['案例']}（{rp['类型']}）", "", "| 类别 | 检查 | 结果 | 说明 |", "|---|---|---|---|"]
        out += [f"| {r['类别']} | {r['检查']} | {r['结果']} | {r['说明']} |" for r in rp["rows"]]
        out.append("")
    return "\n".join(out)
