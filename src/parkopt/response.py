"""可调资源与需求响应：每栋楼能调多少、紧急响应时怎么分配、大约能收多少钱。

只做展示和估算，不求解、不改优化结果（见 store.DISPLAY_ONLY）。
可调容量的来源：
  · 储能：方案里装的储能（kWh）× 放电倍率，持续时间受电量限制
  · 可转移负荷：最高用电负荷 × 可转移比例（假设，默认 10%，和“电费怎么省”页默认一致）
  · 充电桩、冷库：案例里标了 flex 的楼栋，比例是假设
补贴单价取自 data/reference/demand_response.csv（媒体转述或摘要，多数是 B/C 级），页面上可以改。
"""
from __future__ import annotations

import pandas as pd

from .case import Case

RES_ORDER = ["可转移负荷", "冷库", "充电桩", "储能"]


def peak_demand(case: Case, site: str) -> float:
    """现状最高用电负荷 kW（光伏自用之前）。"""
    from .drill import _hourly                       # 快速版，结果与 case.hourly 相同
    return max(_hourly(case, site, "elec_MWh").values(), default=0.0)


def adjustable(case: Case, plan: dict, shift: float = 0.10, ev_flex: float = 0.60, cold_frac: float = 0.30) -> pd.DataFrame:
    """每栋楼：额定（最高负荷）、各类可调 kW、储能可放电量 kWh。"""
    caps = plan["capacities"]
    bess = caps[caps["技术"] == "储能"].set_index("位置")["容量"].to_dict()
    c_rate, rt = case.tech("bess", "c_rate", 0.5), case.tech("bess", "rt_eff", 0.86)
    flex = case.sites.set_index(case.sites["site_id"].astype(str)).get("flex")
    kind = case.sites.set_index(case.sites["site_id"].astype(str)).get("kind")
    rows = []
    for s in case.enterprises:
        pk = peak_demand(case, s)
        f = str(flex.get(s, "")) if flex is not None else ""
        kwh = float(bess.get(s, 0.0))
        rows.append({"site": s, "类型": str(kind.get(s, "")) if kind is not None else "", "额定 kW": pk,
                     "可转移负荷": 0.0 if f in ("ev", "cold") else shift * pk,
                     "冷库": cold_frac * pk if f == "cold" else 0.0, "充电桩": ev_flex * pk if f == "ev" else 0.0,
                     "储能": kwh * c_rate, "储能 kWh": kwh * 0.9, "储能效率": rt})
    d = pd.DataFrame(rows)
    d["可调 kW"] = d[RES_ORDER].sum(axis=1)
    d["可调占比"] = d["可调 kW"] / d["额定 kW"].where(d["额定 kW"] > 0)
    return d


def simulate(case: Case, plan: dict, adj: pd.DataFrame, day_type: str, start: int, hours: int, target_kw: float,
             dr_price: float, price_series: dict | None = None) -> dict:
    """紧急响应：把 target_kw 按成本从低到高分给各栋楼的各类资源，持续 hours 小时。返回指令表、曲线和收益估算。"""
    price = price_series or case.park_series("price_elec")
    pr = lambda h: float(price.get((day_type, h % 24), 0.0))
    ev_hours = [(start + i) % 24 for i in range(hours)]
    valley = min(pr(h) for h in range(24))
    cheap = sorted(pr(h) for h in range(24))[:3]
    reb = sum(cheap) / 3                                                   # 转移的负荷当天补回，挑最便宜的 3 个小时
    disp = plan["dispatch"]
    site_h = disp[disp["day_type"] == day_type].groupby(["site", "hour"])["购电"].sum()
    cap_site = {s: min(float(site_h.get((s, h), 0.0)) for h in ev_hours) for s in adj["site"]}     # 事件期间这栋楼电网购电量就这么多，调不出更多
    dis_h = disp[disp["day_type"] == day_type].groupby(["site", "hour"])["储能放电"].sum()
    items = []
    for row in adj.to_dict("records"):
        s_ = row["site"]
        for res in RES_ORDER:
            kw = float(row[res])
            if res == "储能":                                                   # 方案里已经按电价放电的部分不重复算：只算功率和电量的余量
                used_kw = max(float(dis_h.get((s_, h), 0.0)) for h in ev_hours)
                used_kwh = sum(float(dis_h.get((s_, h), 0.0)) for h in ev_hours)
                kw = max(0.0, min(kw - used_kw, (float(row["储能 kWh"]) - used_kwh) / hours))
            if kw > 0:
                items.append(((valley / row["储能效率"]) if res == "储能" else reb, s_, res, kw))
    items.sort()
    left, cmd, used = float(target_kw), [], {}
    for cost, s, res, kw in items:
        take = min(kw, left, max(0.0, cap_site[s] - used.get(s, 0.0)))
        if take > 1e-9:
            cmd.append({"楼栋": s, "资源": res, "指令 kW": take, "补回单价 元/kWh": cost})
            left -= take
            used[s] = used.get(s, 0.0) + take
    c = pd.DataFrame(cmd, columns=["楼栋", "资源", "指令 kW", "补回单价 元/kWh"])
    c["削减电量 kWh"] = c["指令 kW"] * hours
    c["补贴 元"] = c["削减电量 kWh"] * dr_price
    c["少付电费 元"] = c["指令 kW"] * sum(pr(h) for h in ev_hours)
    c["补回电费 元"] = c["削减电量 kWh"] * c["补回单价 元/kWh"]
    c["净收益 元"] = c["补贴 元"] + c["少付电费 元"] - c["补回电费 元"]
    g = disp[disp["day_type"] == day_type].groupby("hour")["购电"].sum().reindex(range(24), fill_value=0.0)
    plan_line = g.copy()
    for h in ev_hours:
        plan_line[h] = max(0.0, g[h] - float(target_kw - left))
    return {"commands": c, "baseline": g, "plan": plan_line, "delivered_kw": float(target_kw - left), "short_kw": left, "hours": ev_hours}
