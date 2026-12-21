"""楼栋下钻：把典型日的结果展开成日历、月度和年度，按楼栋拆开看用电、用水、碳排放。

只做展示，不参与求解（见 store.DISPLAY_ONLY）。月度和日历是“按典型日推算”的，不是实测：
  · 每个典型日按季节落到对应的月份（夏季 6–9 月，冬季 12–2 月，其余为过渡季；暑假 7–8 月，寒假 1–2 月）
  · 工作日、休息日按星期几落到对应的典型日
  · 推算后把全年合计校正到和模型的年度量一致，所以月度加起来一定等于年度数
"""
from __future__ import annotations

import calendar as _cal
import re
from datetime import date, timedelta

import pandas as pd

from .case import Case

SUMMER, WINTER, TRANS = {6, 7, 8, 9}, {12, 1, 2}, {3, 4, 5, 10, 11}
GJ_PER_KWH = 3.6e-3
WATER_COLS = ("water_P_m3", "water_U_m3", "water_L_m3")


def _months(day_type: str) -> set[int]:
    t = day_type.lower()
    if "vac_summer" in t:
        return {7, 8}
    if "vac_winter" in t:
        return {1, 2}
    if "summer" in t or "hot" in t:
        return SUMMER
    if "winter" in t or "cold" in t:
        return WINTER
    return TRANS


def _weekend_only(t: str) -> bool:
    return bool(re.search(r"(^|_)we($|_)", t.lower()))


def _weekday_only(t: str) -> bool:
    return bool(re.search(r"(^|_)wd($|_)", t.lower()))


def calendar_map(case: Case, year: int = 2026) -> list[tuple[date, str]]:
    """一年 365 天，每天对应哪个典型日。"""
    types = [str(d) for d in case.daytypes["day_type"]]
    out, d = [], date(year, 1, 1)
    while d.year == year:
        weekend = d.weekday() >= 5
        ok = [t for t in types if d.month in _months(t) and not (weekend and _weekday_only(t)) and not (not weekend and _weekend_only(t))]
        if not ok:
            ok = [t for t in types if d.month in _months(t)] or types
        out.append((d, min(ok, key=lambda t: len(_months(t)))))          # 越具体的越优先（暑假比夏季学期日具体）
        d += timedelta(days=1)
    return out


def _sum_day(h: dict, d: str) -> float:
    return sum(v for (dt, _), v in h.items() if dt == d)


def _days(case: Case) -> dict:
    c = case._cache.setdefault("_drill_days", {})
    if not c:
        c.update({str(d): float(n) for d, n in zip(case.daytypes["day_type"], case.daytypes["days"])})
    return c


def _hourly(case: Case, site: str, col: str) -> dict:
    """case.hourly 的快速版（逐项查表太慢，页面每次刷新都要调几十次）；算法相同，测试核对合计。"""
    from .case import ANNUAL_TO_HOURLY
    carrier, factor = ANNUAL_TO_HOURLY[col]
    shape, days = case._shape(site, carrier), _days(case)
    total = sum(days[d] * shape.get((d, h), 0.0) for d, h in case.T)
    a = case.annual_val(site, col) * factor
    if total <= 0 or a == 0:
        return {t: 0.0 for t in case.T}
    return {t: a * shape.get(t, 0.0) / total for t in case.T}


def day_values(case: Case, res: dict, site: str) -> dict:
    """某楼栋每个典型日的：购电 kWh、用水 m3、燃气 GJ、范围 2 排放 t、燃气排放 t。结果按（结果对象，楼栋）缓存。"""
    cache = case._cache.setdefault("_drill_dv", {})
    ck = (id(res), site)
    if ck in cache:
        return cache[ck][0]
    disp = res["dispatch"]
    g = disp[disp["site"] == site]
    ef, ef_gas = case.info("ef_grid_tCO2_per_MWh"), case.info("ef_ng_tCO2_per_GJ")
    eff = max(case.site_attr(site, "boiler_eff"), 0.5)
    w = [_hourly(case, site, c) for c in WATER_COLS]
    by_day = {d: x for d, x in g.groupby("day_type")}
    out = {}
    for d in [str(x) for x in case.daytypes["day_type"]]:
        gd = by_day.get(d, g.iloc[0:0])
        grid = float(gd["购电"].sum())
        heat = float((gd["锅炉蒸汽"] + gd["锅炉低温热"]).sum()) * GJ_PER_KWH / eff
        out[d] = {"购电 kWh": grid, "用水 m3": sum(_sum_day(x, d) for x in w), "燃气 GJ": heat,
                  "范围2 t": grid / 1000 * ef, "燃气 t": heat * ef_gas}
    cache[ck] = (out, res)         # 同时握住 res，避免对象被回收后 id 复用
    return out


def daily(case: Case, res: dict, site: str, metric: str) -> pd.DataFrame:
    """全年每天一行（日期、典型日、数值），全年合计校正到模型的年度量。"""
    dv = day_values(case, res, site)
    cal = calendar_map(case)
    raw = pd.DataFrame({"date": [c[0] for c in cal], "day_type": [c[1] for c in cal]})
    raw["v"] = [dv[t][metric] for t in raw["day_type"]]
    annual = sum(_days(case)[d] * v[metric] for d, v in dv.items())
    s = raw["v"].sum()
    raw["v"] *= annual / s if s > 0 else 0.0
    return raw


def monthly(df: pd.DataFrame) -> pd.Series:
    m = df.assign(m=pd.to_datetime(df["date"]).dt.month).groupby("m")["v"].sum()
    return m.reindex(range(1, 13), fill_value=0.0)


def day_profile(case: Case, res: dict, site: str, day_type: str) -> pd.DataFrame:
    """一个典型日的逐时：购电和光伏自用（kW）。"""
    g = res["dispatch"]
    g = g[(g["site"] == site) & (g["day_type"] == day_type)].sort_values("hour")
    return pd.DataFrame({"hour": g["hour"].astype(int), "购电 kW": g["购电"].astype(float), "光伏自用 kW": g["光伏自用"].astype(float)})


def site_totals(case: Case, res: dict) -> pd.DataFrame:
    """每个楼栋的全年购电、用水、碳排放，供排名和地图用。"""
    rows = []
    for s in case.enterprises:
        dv = day_values(case, res, s)
        tot = lambda k: sum(_days(case)[d] * v[k] for d, v in dv.items())
        rows.append({"site": s, "购电 MWh": tot("购电 kWh") / 1000, "用水 万m3": tot("用水 m3") / 1e4, "燃气 GJ": tot("燃气 GJ"),
                     "范围2 t": tot("范围2 t"), "燃气 t": tot("燃气 t"), "碳排放 t": tot("范围2 t") + tot("燃气 t")})
    return pd.DataFrame(rows)


def cost_split(base: dict, plan: dict) -> pd.DataFrame:
    """全部措施相对现状，每项成本的变化（正数是节约）。投资年金是新增成本，用负数。"""
    rows = [{"项目": k, "节约 万元/年": (base["costs"].get(k, 0.0) - plan["costs"].get(k, 0.0)) / 1e4} for k in plan["costs"] if k != "碳成本"]
    for k in base["costs"]:
        if k not in plan["costs"] and k != "碳成本":
            rows.append({"项目": k, "节约 万元/年": base["costs"][k] / 1e4})
    return pd.DataFrame(rows)


def month_names() -> list[str]:
    return [f"{m} 月" for m in range(1, 13)]


def weeks_grid(df: pd.DataFrame, month: int) -> tuple[list[list[float | None]], list[list[int | None]]]:
    """某月的日历网格（行是周，列是周一到周日），返回数值和日号。"""
    d = df[pd.to_datetime(df["date"]).dt.month == month]
    first = date(int(pd.to_datetime(d["date"]).dt.year.iloc[0]), month, 1)
    n = _cal.monthrange(first.year, month)[1]
    vals = dict(zip(pd.to_datetime(d["date"]).dt.day, d["v"]))
    z, t = [], []
    for w in range(6):
        zr, tr = [], []
        for wd in range(7):
            day = w * 7 + wd - first.weekday() + 1
            ok = 1 <= day <= n
            zr.append(float(vals[day]) if ok else None)
            tr.append(day if ok else None)
        z.append(zr), t.append(tr)
    return z, t
