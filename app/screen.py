"""数字大屏：把计算结果装进一个独立 HTML 文件，不需要服务器，双击即可全屏播放。"""
from __future__ import annotations

import json
from html import escape
from pathlib import Path

from parkopt.finance import FinanceInputs, evaluate
from parkopt.zerocarbon import roadmap

TEMPLATE = Path(__file__).resolve().parent / "assets" / "screen.html"
SERIES = ["购电", "光伏自用", "储能放电", "锅炉蒸汽", "锅炉低温热", "热泵", "管网蒸汽"]


def _series(case, r: dict) -> dict:
    """{企业: {典型日: {序列: [24 个值]}}}，单位 kW。"""
    out = {}
    for (s, d), g in r["dispatch"].sort_values("hour").groupby(["site", "day_type"]):
        out.setdefault(s, {})[d] = {k: [round(float(v)) for v in g[k]] for k in SERIES}
    return out


def payload(case, base: dict, plan: dict, title: str, demo: bool, inputs: FinanceInputs | None = None) -> dict:
    rm = roadmap(case, base, plan)
    caps = plan["capacities"].to_dict("records")
    cap = lambda tech, s: round(sum(c["容量"] for c in caps if c["技术"] == tech and c["位置"] == s))
    led = {n: r["ledger"].set_index("企业") for n, r in (("b", base), ("p", plan))}
    sites = []
    for x in case.sites.itertuples():
        s = str(x.site_id)
        row = {"id": s, "name": x.name_zh, "x": float(x.x_m), "y": float(x.y_m), "roof": float(x.roof_area_m2), "wwtp": s == case.wwtp, "kind": str(x.kind) if "kind" in case.sites and str(x.kind) != "nan" else "",
               "n": int(x.n_buildings) if "n_buildings" in case.sites and x.n_buildings == x.n_buildings else 1, "pv0": case.pv_existing(s),
               "plain": str(x.industry) == "物流" or (s == case.wwtp and case.tech("wwtp", "kWh_per_m3") == 0)}     # 没有储罐和水池
        if s != case.wwtp:
            row.update(product=f"{x.product} {x.annual_output:,.0f} {x.output_unit}/年", pv=cap("屋顶光伏", s), bess=cap("储能", s), hp=cap("余热热泵", s),
                       grid=[round(led[k].loc[s, "购电 MWh"]) for k in "bp"], gas=[round(led[k].loc[s, "天然气 万Nm3"], 1) for k in "bp"],
                       water=[round(led[k].loc[s, "自来水 万m3"], 1) for k in "bp"])
        sites.append(row)
    links = []
    for c in caps:
        if "→" in c["位置"]:
            a, b = c["位置"].split("→")
            links.append({"a": case.wwtp if a == "污水厂" else a, "b": b, "kind": "steam" if c["技术"] == "沼气蒸汽管网" else "water"})
        elif c["位置"].endswith("厂内回用"):
            links.append({"a": c["位置"].split()[0], "b": c["位置"].split()[0], "kind": "water"})
    stages = []
    for i, t in enumerate(rm["table"].to_dict("records")):
        stages.append({"name": t["步骤"], "co2": t["碳排放 t"], "x": t["单位能耗碳排放"], "cost": t["年成本变化 元"] / 1e4,
                       "capex": t["投资 元"] / 1e4, "note": t["说明"]})
    stages[-1]["cost_high"] = None if rm["cost_high"] is None else rm["cost_high"] / 1e4
    ind = lambda a: {r["指标"]: r["数值"] for r in a["indicators"].to_dict("records")}
    i0, i1, i2 = ind(rm["base"]), ind(rm["plan"]), ind(rm["green"])
    names = [("清洁能源消费占比", "清洁能源占比"), ("余热综合利用率", "余热利用率"), ("工业固废综合利用率", "固废利用率"), ("工业用水重复利用率", "用水重复利用率")]
    target = {r["指标"]: r["目标"] for r in rm["plan"]["indicators"].to_dict("records")}
    clean = lambda v: None if v is None or v != v else round(float(v), 1)
    indicators = [{"name": b, "target": target[a], "v": [clean(x[a]) for x in (i0, i1, i2, i2)]} for a, b in names]
    inp = inputs or FinanceInputs.from_case(case)
    try:
        f = evaluate(case, base, plan, inp)
        fin = {"capex": f["capex"] / 1e4, "irr": f["irr_post"], "payback": f["payback_post"] if f["payback_post"] < 100 else None,
               "saving": (base["cash_cost"] - plan["cash_cost"]) / 1e4}
    except ValueError:
        fin = None
    a1 = rm["plan"]
    return {
        "title": title, "demo": demo, "sites": sites, "links": links, "stages": stages, "target": rm["target"], "reached": bool(rm["reached"]),
        "tce": a1["tce"], "indicators": indicators, "fin": fin,
        "coverage": {"done": a1["official_done"], "total": a1["official_total"], "other": a1["other_ghg"], "pending": len(a1["pending"])},
        "days": [{"id": str(d.day_type), "name": d.name_zh} for d in case.daytypes.itertuples()],
        "series": {"b": _series(case, base), "p": _series(case, plan)},
        "quality_c": float(case.quality_summary()["C"].sum() / case.quality_summary()["rows"].sum()),
    }


def build(case, base: dict, plan: dict, title: str, demo: bool, brand: str = "", inputs: FinanceInputs | None = None, mini: bool = False) -> str:
    """mini=True：只留三维场景、核心数字和四个阶段，嵌在首页用。"""
    data = json.dumps(payload(case, base, plan, title, demo, inputs), ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    html = TEMPLATE.read_text(encoding="utf-8")
    return html.replace("__TITLE__", escape(title)).replace("__BRAND__", escape(brand)).replace("__MODE__", "mini" if mini else "").replace("__DATA__", data)
