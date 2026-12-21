"""设施总览：不用求解器，直接由案例数据算出每个设施的现状数字，用来在首页并排比较。

口径和“零碳园区核算”页的现状一致：外购电按国家口径 0.8325，已有光伏自用的电不计排放，燃气、外购热力、柴油按案例数据，
电力折标煤用全国供电煤耗。测试里会拿它和 account(run(S0)) 对照。
"""
from __future__ import annotations

import pandas as pd

from .accounting import status_quo
from .case import Case
from .zerocarbon import params

TYPES = ["工厂与园区", "校园", "政府机关", "医院", "商业综合体", "酒店", "数据中心", "港口"]
FOCUS = {
    "工厂与园区": "看单位产品的碳和水、热的来源和余热回收，投资回收期通常最短。",
    "校园": "看学期和假期的用电落差、屋顶光伏自用率，以及宿舍、食堂的热水来源。",
    "医院": "看全年不停的用电、蒸汽和热水的来源、门诊楼顶光伏，以及夜间基础负荷；用能强度远高于办公楼。",
    "商业综合体": "看营业时间的空调负荷、公共区域和租户的用电边界（谁付费、碳排放算谁）、屋顶光伏自用率。",
    "酒店": "看客房和热水的用能、天然气与热泵的取舍、入住率波动下的负荷；用水强度高，可看中水回用。",
    "数据中心": "看 PUE、全年不停的平坦负荷、冷却塔补水（可用再生水）、绿电直连与绿证；电费占运营成本大头。",
    "港口": "看岸桥、场桥和冷藏箱的电力负荷、柴油设备电动化后的新增用电、堆场和仓库屋顶光伏。",
    "政府机关": "看单位面积能耗、人均排放和公共机构的节能降碳指标；付费方是财政预算，周期较长。",
}


def facility_type(case: Case) -> str:
    t = case.facility_type
    return t if t in TYPES else "工厂与园区"


def quick_stats(case: Case) -> dict:
    p = params()
    sq = status_quo(case)
    ent = sq[sq["企业"] != case.wwtp]
    use = float(sq["用电 MWh"].sum())
    pv = sum(case.pv_existing_used(s) for s in case.enterprises)
    gas_t = float(ent["范围1 tCO2"].sum())
    gas_gj = gas_t / case.info("ef_ng_tCO2_per_GJ")
    co2, tce = (use - pv) * p["zc_ef_grid"] + gas_t, use * p["zc_coal_per_kwh"] / 1000 + gas_gj / p["tce_gj"]
    acc = case.accounting
    if acc is not None:
        for x in acc[acc["status"] == "已填"].to_dict("records"):
            c, t = x.get("co2_t"), x.get("tce")
            co2 += 0.0 if c is None or c != c else float(c)
            tce += 0.0 if t is None or t != t else float(t)
    area = case.floor_area()
    n = int(pd.to_numeric(case.sites.get("n_buildings", pd.Series(dtype=float)), errors="coerce").sum()) or len(case.enterprises)
    people = float(case.meta.get("people", 0) or 0)
    return {"名称": case.name, "类型": facility_type(case), "城市": str(case.meta.get("city", "")), "建筑数": n, "面积 万m²": area / 1e4 if area else None,
            "用电 GWh": use / 1000, "碳排放 t": co2, "折标煤 tce": tce, "单位能耗碳排放": co2 / tce if tce else None,
            "单位面积用电 kWh/m²": use * 1000 / area if area else None, "单位面积碳排 kg/m²": co2 * 1000 / area if area else None,
            "人均用电 kWh": use * 1000 / people if people else None, "已有光伏 kWp": sum(case.pv_existing(s) for s in case.enterprises),
            "目标": p["zc_target_large"] if tce >= 1e6 else p["zc_target_small"]}


def joint_row(path, cp) -> dict | None:
    """一个设施“全部措施”相对现状的投资、年节约、减碳和光伏自发自用情况，来自预处理结果；没有预处理结果就返回 None（不现场求解）。"""
    from . import store
    from .model import SCENARIOS
    hit = store.load(store.file_digest(path), cp, "scenarios")
    if not hit:
        return None
    names = list(SCENARIOS)
    a, b = hit[0][names[0]], hit[0][names[-1]]
    flow = b.get("pv_flow") or {}
    return {"capex": b["capex"] / 1e4, "saving": (a["cash_cost"] - b["cash_cost"]) / 1e4,
            "storage": float(b["capex_by_tech"].get("储能", 0.0)) / 1e4, "cut": float(a["emis"] - b["emis"]),
            "gen": float(flow.get("发电", 0.0)), "own": float(flow.get("当时自用", 0.0) + flow.get("存入储能", 0.0)), "use": float(b.get("use_MWh") or 0.0)}
