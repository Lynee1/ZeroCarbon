"""零碳园区核算：按国家口径算碳排放和指标，并给出达标路径。

口径（发改环资〔2025〕910 号附件 3、附件 4）：
  - 只算二氧化碳：能源活动 + 工业过程；甲烷、氧化亚氮、制冷剂和范围 3 单独披露，不计入核心指标
  - 外购电按全国化石电力因子 0.8325 tCO2/MWh；直供绿电、绿电交易、绿证电量按 0
  - 核心指标 = 碳排放 ÷ 综合能源消费量，电力按等价值折标煤
所以这里的排放量大于其他页面（那里用省级平均电力因子，并计入甲烷）。

案例 Excel 可带一张 accounting 表（item_id, status, activity, unit, co2_t, co2e_t, tce, rate_pct, source, quality, note），
填模型之外的排放源。status：已填 / 不适用 / 待填。没有这张表时，这些项全部显示为“待填”。
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .finance import crf

REF = Path(__file__).resolve().parents[2] / "data" / "reference"
COLUMNS = ["item_id", "status", "activity", "unit", "co2_t", "co2e_t", "tce", "rate_pct", "source", "quality", "note"]


def items() -> pd.DataFrame:
    return pd.read_csv(REF / "accounting_items.csv", encoding="utf-8-sig")


def params() -> dict[str, float]:
    d = pd.read_csv(REF / "zero_carbon.csv", encoding="utf-8-sig")
    return dict(zip(d["param_id"], d["value"].astype(float)))


def account(case, r: dict, green_mwh: float = 0.0) -> dict:
    """r 为 model.run 的结果；green_mwh 为外购电中有绿电凭证的电量。"""
    p, led, park = params(), r["ledger"], r["park"]
    ce = p["zc_coal_per_kwh"] / 1000                                        # tce/MWh
    gas_gj = led["天然气 万Nm3"].sum() * 1e4 * case.info("ng_ncv_GJ_per_Nm3")
    grid = led["购电 MWh"].sum() + park["污水厂用电 MWh"]
    green = min(green_mwh, grid)
    pv = led["光伏自用 MWh"].sum()
    bio_gj = park["沼气锅炉供热 GJ"] / case.tech("biogas_boiler", "eff", 0.88)
    reuse = led["再生水 万m3"].sum() + led["梯级来水 万m3"].sum()
    hp, avail = led["热泵供热 GJ"], {s: case.annual_val(s, "waste_heat_GJ") for s in led["企业"]}
    used_heat = sum(q * (1 - 1 / c) for q, c in zip(hp, r["cop"]))
    live = {
        "gas": (gas_gj, "GJ", gas_gj * case.info("ef_ng_tCO2_per_GJ"), None, gas_gj / p["tce_gj"]),
        "grid": (grid - green, "MWh", (grid - green) * p["zc_ef_grid"], None, (grid - green) * ce),
        "green": (green, "MWh", 0.0, None, green * ce),
        "export": (led["光伏上网 MWh"].sum(), "MWh", 0.0, None, None),      # 外送的是光伏电，因子为 0
        "pv": (pv, "MWh", 0.0, None, pv * ce),
        "biogas": (bio_gj, "GJ", 0.0, None, bio_gj / p["tce_gj"]),
        "ch4": (r["emis_ch4"] / case.info("gwp_ch4", 27.0), "tCH4", None, r["emis_ch4"], None),
        "waste_heat": (used_heat, "GJ", None, None, None),
        "water_loop": (reuse, "万m³", None, None, None),
    }
    extra = getattr(case, "accounting", None)
    extra = {} if extra is None else {str(x["item_id"]): x for x in extra.to_dict("records")}
    num = lambda x: None if x is None or pd.isna(x) else float(x)
    rows = []
    for it in items().to_dict("records"):
        k = it["item_id"]
        if k in live:
            a, u, co2, co2e, tce = live[k]
            row = dict(status="已核算", activity=a, unit=u, co2_t=co2, co2e_t=co2e if co2e is not None else co2, tce=tce,
                       source="由企业用能数据和优化模型计算", quality="")
        elif k in extra:
            x = extra[k]
            co2 = num(x.get("co2_t"))
            co2e = num(x.get("co2e_t"))
            row = dict(status={"已填": "已核算"}.get(str(x["status"]), str(x["status"])), activity=num(x.get("activity")),
                       unit=x.get("unit"), co2_t=co2, co2e_t=co2e if co2e is not None else co2, tce=num(x.get("tce")),
                       source=x.get("source"), quality=x.get("quality"))
        else:
            row = dict(status="待填", activity=None, unit=None, co2_t=None, co2e_t=None, tce=None, source="", quality="")
        rows.append({**it, **row})
    t = pd.DataFrame(rows)
    off = t[t["scope"] == "官方"]
    co2, tce = off["co2_t"].sum(), off["tce"].sum()
    by = lambda ids, col: t[t["item_id"].isin(ids)][col].sum()
    clean = by(["pv", "biogas", "green"], "tce")
    solid_rate = num(extra["solid"].get("rate_pct")) if "solid" in extra else None
    avail_total = sum(avail.values())
    target = p["zc_target_large"] if tce >= 1e6 else p["zc_target_small"]
    ind = pd.DataFrame([
        ("单位能耗碳排放", co2 / tce if tce else None, target, "tCO₂/吨标准煤", "核心", "≤", ""),
        ("清洁能源消费占比", clean / tce * 100 if tce else None, p["zc_target_clean"], "%", "引导", "≥", "只算非化石能源；官方附件没有定义“清洁能源”"),
        ("余热综合利用率", used_heat / avail_total * 100 if avail_total else None, p["zc_target_heat"], "%", "引导", "≥", "只含热泵回收的余热"),
        ("工业固废综合利用率", solid_rate, p["zc_target_solid"], "%", "引导", "≥", ""),
        ("工业用水重复利用率", None, p["zc_target_water"], "%", "引导", "≥", f"缺循环冷却水量，不能计算；已知回用 {reuse:,.1f} 万m³/年"),
        ("产品单位能耗", None, None, "", "引导", "二级以上", "需要企业能源审计数据"),
    ], columns=["指标", "数值", "目标", "单位", "类型", "方向", "说明"])
    need = off["status"].isin(["已核算", "不适用"])
    return {"table": t, "co2": co2, "tce": tce, "intensity": co2 / tce if tce else 0.0, "target": target, "indicators": ind,
            "other_ghg": t[t["group"] == "其他温室气体"]["co2e_t"].sum(), "grid": grid, "green": green, "pv": pv, "gas_gj": gas_gj,
            "official_done": int(need.sum()), "official_total": len(off),
            "pending": t.loc[t["status"] == "待填", "name_zh"].tolist()}


def roadmap(case, base: dict, plan: dict) -> dict:
    """现状 → 经济最优措施 → 剩余外购电换绿电 → 用热电气化，直到达到核心指标。

    后两步是按参数估算的，不是优化结果：绿电只算环境溢价；用热电气化按高温热泵，全部用绿电。
    """
    p = params()
    a0, a1 = account(case, base), account(case, plan)
    a2 = account(case, plan, green_mwh=a1["grid"])
    ef_gas, ce = case.info("ef_ng_tCO2_per_GJ"), p["zc_coal_per_kwh"] / 1000
    boiler = float(case.sites.loc[case.sites["type"] == "enterprise", "boiler_eff"].mean())
    cop = case.info("steam_hp_cop", 2.4)
    elec_per_gj = boiler / 3.6 / cop                                # 每替代 1 GJ 燃气要用多少 MWh

    def after(x: float) -> tuple[float, float]:
        gj = x * a2["gas_gj"]
        return a2["co2"] - gj * ef_gas, a2["tce"] - gj / p["tce_gj"] + gj * elec_per_gj * ce
    ok = lambda x: after(x)[0] / after(x)[1] <= a2["target"]
    share = 0.0
    if not ok(0.0):
        share = 1.0
        if ok(1.0):
            lo, hi = 0.0, 1.0
            for _ in range(50):
                mid = (lo + hi) / 2
                lo, hi = (lo, mid) if ok(mid) else (mid, hi)
            share = hi
    c3, e3 = after(share)
    gj = share * a2["gas_gj"]
    mwh = gj * elec_per_gj
    cost_green = a1["grid"] * case.info("green_premium_per_MWh", p["green_power_premium_jiangsu"])
    cap_kw = gj * boiler * 1000 / 3.6 / case.info("steam_hp_hours", 6000)
    capex = cap_kw * case.info("steam_hp_capex", 4000)
    extra_high = cap_kw * (case.info("steam_hp_capex_high", 12000) - case.info("steam_hp_capex", 4000))
    led = plan["ledger"]
    avg_price = plan["costs"]["电费"] / ((led["购电 MWh"].sum() + plan["park"]["污水厂用电 MWh"]) or 1)
    cost_heat = (mwh * (avg_price + case.info("green_premium_per_MWh", p["green_power_premium_jiangsu"])) + capex * (crf(case.info("discount_rate"), 20) + 0.02)
                 - gj / case.info("ng_ncv_GJ_per_Nm3") * case.info("price_ng_per_Nm3"))
    steps = [("现状", a0["co2"], a0["tce"], 0.0, 0.0, ""),
             ("节能与回用", a1["co2"], a1["tce"], plan["cost"] - base["cost"], plan["capex"], "优化模型选出的成本最低方案"),
             ("剩余电量换绿电", a2["co2"], a2["tce"], cost_green, 0.0, f"绿电 {a1['grid'] / 1000:,.1f} GWh/年，按环境溢价计"),
             ("用热电气化", c3, e3, cost_heat, capex, f"替代 {share:.0%} 的剩余燃气，新增绿电 {mwh / 1000:,.1f} GWh/年")]
    cost_high = cost_heat + extra_high * (crf(case.info("discount_rate"), 20) + 0.02)
    kind, capex_high = "heat", None
    tab = a2["table"].set_index("item_id")
    dh = tab.loc["heat_in"] if "heat_in" in tab.index else None
    dh_gj = float(dh["activity"]) if dh is not None and dh["status"] == "已核算" and dh["activity"] == dh["activity"] and dh["activity"] else 0.0
    if a2["gas_gj"] < 1 and dh_gj > 0:                               # 靠外购热力供暖的机关和办公园区：最后一步是供暖电气化
        kind, cap_kw = "district", 0.0
        ef_h, tce_h = float(dh["co2_t"]) / dh_gj, float(dh["tce"]) / dh_gj
        cop_b, hours = p["bldg_hp_cop"], p["bldg_hp_hours"]
        e_gj = 1 / 3.6 / cop_b                                       # 每替代 1 GJ 热量要用多少 MWh
        go = lambda x: (a2["co2"] - x * dh_gj * ef_h, a2["tce"] - x * dh_gj * tce_h + x * dh_gj * e_gj * ce)
        hit = [x / 100 for x in range(101) if go(x / 100)[0] / go(x / 100)[1] <= a2["target"]]
        share = hit[0] if hit else 1.0
        (c3, e3), mwh = go(share), share * dh_gj * e_gj
        cap_kw = share * dh_gj * 1000 / 3.6 / hours
        capex = cap_kw * case.tech("hp", "capex_per_kW", 2000.0)
        cost = mwh * (avg_price + case.info("green_premium_per_MWh", p["green_power_premium_jiangsu"])) + capex * (crf(case.info("discount_rate"), 20) + 0.02)
        steps[-1] = ("供暖电气化", c3, e3, cost, capex, f"替代 {share:.0%} 的外购热力，新增绿电 {mwh / 1000:,.1f} GWh/年。没有扣减热费（没有查到本地热价），实际成本变化会更小")
        capex_high, cost_high = capex, None
    elif a2["gas_gj"] < 1:                                           # 没有燃气的园区（如物流园），最后一步是车辆电动化
        kind, capex, extra_high, cap_kw, cost_high = "fleet", 0.0, 0.0, 0.0, None
        tab = a2["table"].set_index("item_id")
        d_co2, d_tce = (float(tab.at["oil_mobile", k] or 0) for k in ("co2_t", "tce"))
        d_co2, d_tce = (0.0 if v != v else v for v in (d_co2, d_tce))
        per_tce = p["ev_energy_ratio"] * p["tce_gj"] / 3.6           # 替代 1 tce 柴油要用多少 MWh
        go = lambda x: (a2["co2"] - x * d_co2, a2["tce"] + x * d_tce * (per_tce * ce - 1))
        hit = [x / 100 for x in range(101) if go(x / 100)[0] / go(x / 100)[1] <= a2["target"]]
        share = hit[0] if hit else 1.0
        mwh, (c3, e3) = share * d_tce * per_tce, go(share)
        litre = share * d_tce * p["tce_gj"] / p["diesel_gj_per_l"]
        green = case.info("green_premium_per_MWh", p["green_power_premium_jiangsu"])
        cost = mwh * (avg_price + green) - litre * p["diesel_price"]
        steps[-1] = ("车辆电动化", c3, e3, cost, 0.0, f"替代 {share:.0%} 的柴油，新增绿电 {mwh / 1000:,.1f} GWh/年。只算油费和电费，没有算换车和充电桩的投资")
    t = pd.DataFrame(steps, columns=["步骤", "碳排放 t", "能耗 tce", "年成本变化 元", "投资 元", "说明"])
    t["单位能耗碳排放"] = t["碳排放 t"] / t["能耗 tce"]
    return {"table": t, "target": a2["target"], "share": share, "heat_kw": cap_kw, "last": kind,
            "capex_high": capex_high if capex_high is not None else capex + extra_high, "cost_high": cost_high, "reached": t["单位能耗碳排放"].iloc[-1] <= a2["target"] + 1e-6,
            "base": a0, "plan": a1, "green": a2}

