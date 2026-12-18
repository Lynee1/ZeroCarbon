"""生成物流园示范案例：data/cases/demo_logistics_park_chengdu.xlsx

骨架取自用户提供的 Park Monitor 资料里的“蜀岫智慧物流园”（成都，资料本身就是模拟数据）：
  资料里有的：12 处物业（能看到高标仓 1–6 号、冷库 1–2 号、分拣中心）、全年用电 17,179.4 MWh、综合能耗 6,009.2 tce、
              位置法排放 4,159.9 tCO2e、已有光伏 3,000 kWp
  资料里没有：另外 3 处物业、面积、分项用电、燃料和制冷剂用量、车辆、用水。下面按公开基准或假设补齐，都标 C。
电价、气价、时段等取自 data/reference。公用的技术参数与食品园示范相同。
"""
from __future__ import annotations

import math

import pandas as pd

import build_demo_case as base
from build_demo_case import ROOT, Case, ps, ref
from parkopt.zerocarbon import COLUMNS

NAME = "demo_logistics_park_chengdu"
SRC = "Park Monitor 资料：蜀岫智慧物流园（模拟数据）"
TOTAL_MWH, TOTAL_TCE, TOTAL_T, PV_KWP = 17179.4, 6009.2, 4159.9, 3000.0
CE_SOURCE = 0.308                                  # 该资料用的电力折标系数，kgce/kWh

# 建筑面积、屋顶面积（假设）；elec=None 表示由全年总量倒推
UNITS = {
    "warehouse": dict(kind="warehouse", n=6, name="高标仓 1–6 号", use="常温仓储", floor=150_000, roof=75_000, xy=(-350, 150), control="租户", water=14_000, kwh_m2=None),
    "cold": dict(kind="cold", n=2, name="冷库 1–2 号", use="冷藏冷冻", flex="cold", floor=20_000, roof=20_000, xy=(350, 250), control="租户", water=16_000, kwh_m2="wh_elec_cold"),
    "sorting": dict(kind="sorting", n=1, name="分拣中心", use="快递分拣", floor=40_000, roof=20_000, xy=(300, -200), control="独立企业", water=12_000, kwh_m2="wh_elec_distribution"),
    "charging": dict(kind="charging", n=1, name="车队充电站", use="货车和叉车充电", flex="ev", floor=3_000, roof=3_000, xy=(-50, -350), control="运营方", water=1_000, mwh=2000.0),
    "office": dict(kind="office", n=1, name="综合楼和维修间", use="办公、食堂、车辆维修", floor=7_500, roof=2_500, xy=(0, 50), control="运营方", water=17_000, mwh=600.0),
}
DAYTYPES = [("summer_wd", "夏季工作日", 66, "summer", True), ("summer_we", "夏季休息日", 26, "summer", False),
            ("winter_wd", "冬季工作日", 64, "winter", True), ("winter_we", "冬季休息日", 26, "winter", False),
            ("trans_wd", "春秋季工作日", 131, "trans", True), ("trans_we", "春秋季休息日", 52, "trans", False)]


def hour_shape(u: str, h: int) -> float:
    return {"warehouse": 1.0 if 8 <= h < 20 else 0.35, "cold": 1.1 if 8 <= h < 20 else 0.9,
            "sorting": 1.0 if h >= 18 or h < 4 else 0.45, "charging": 1.0 if h >= 20 or h < 2 else 0.6 if 11 <= h < 14 else 0.15,
            "office": 1.0 if 8 <= h < 19 else 0.2}[u]


SEASON = {"warehouse": (1.1, 1.0, 0.95), "cold": (1.35, 0.7, 0.97), "sorting": (1.0, 1.15, 0.95), "charging": (1.0, 1.1, 0.96), "office": (1.3, 1.1, 0.8)}
WEEKEND = {"warehouse": 0.8, "cold": 1.0, "sorting": 0.95, "charging": 0.85, "office": 0.35}


def build_profiles() -> tuple[pd.DataFrame, pd.DataFrame]:
    rows, src = [], "模型假设：各类建筑的作息形状，见 scripts/build_logistics_case.py"
    idx = {"summer": 0, "winter": 1, "trans": 2}
    put = lambda d, h, s, c, v, so, q: rows.append(dict(day_type=d, hour=h, site_id=s, carrier=c, value=v, source=so, quality=q))
    for u in UNITS:
        for d, _, _, season, wd in DAYTYPES:
            for h in range(24):
                v = round(SEASON[u][idx[season]] * (1 if wd else WEEKEND[u]) * hour_shape(u, h), 4)
                put(d, h, u, "elec", v, src, "C")
                put(d, h, u, "water", v, src, "C")
    for d, _, _, _, _ in DAYTYPES:
        for h in range(24):
            put(d, h, "charging", "ev_avail", 1.0 if h >= 19 or h < 7 or 11 <= h < 14 else 0.0, "假设：夜间回场和午休时车辆在站，其余时间在路上", "C")
    y = ref(["pv_yield_sichuan"], 850, "光伏年发电量", "kWh/kWp")
    sun = {"summer": (5.8, 19.2, 1.25), "winter": (7.5, 17.8, 0.5), "trans": (6.5, 18.6, 1.0)}
    raw = {d: [k * max(0.0, math.sin(math.pi * (h + 0.5 - a) / (b - a))) if a <= h + 0.5 <= b else 0.0 for h in range(24)]
           for d, _, _, s, _ in DAYTYPES for a, b, k in [sun[s]]}
    scale = y["value"] / sum(n * sum(raw[d]) for d, _, n, _, _ in DAYTYPES)
    tou = pd.read_csv(ROOT / "data" / "reference" / "tou_periods.csv", encoding="utf-8-sig")
    tou = {k: dict(zip(g["hour"], g["period"])) for k, g in tou.groupby("province")}
    price = {k: ps.get(f"elec_tou_sichuan_{k}") for k in ("sharp", "peak", "flat", "valley")}
    at = lambda v, h: price[tou[f"sichuan:{v}"][h]]
    ids = "".join(f"[elec_tou_sichuan_{k}]" for k in ("sharp", "peak", "flat", "valley"))
    for d, _, _, s, _ in DAYTYPES:
        for h in range(24):
            put(d, h, "_park", "pv", round(raw[d][h] * scale, 5), "形状为正弦假设；" + y["source"], "C")
            v = (62 * at("jul_aug", h) + 30 * at("sep", h)) / 92 if s == "summer" else at({"winter": "winter", "trans": "spring_autumn"}[s], h)
            put(d, h, "_park", "price_elec", round(v, 5), f"时段：川发改价格〔2025〕185号；电价 {ids}，2026 年 12 月两部制 1-10 千伏。夏季为 7–9 月按天数平均，含 7、8 月尖峰", "B")
    dts = pd.DataFrame([{"day_type": d, "name_zh": n, "days": k, "source": "按四川分时电价的季节和 5:2 工作日比例划分", "quality": "C"} for d, n, k, _, _ in DAYTYPES])
    return dts, pd.DataFrame(rows)


def build_sites_annual() -> tuple[pd.DataFrame, pd.DataFrame]:
    mwh = {u: x.get("mwh") or (x["floor"] * ps.get(x["kwh_m2"]) / 1000 if x["kwh_m2"] else None) for u, x in UNITS.items()}
    mwh["warehouse"] = TOTAL_MWH - sum(v for v in mwh.values() if v)
    how = {"warehouse": "园区总用电减去其他单位", "cold": "面积假设 × [wh_elec_cold]", "sorting": "面积假设 × [wh_elec_distribution]", "charging": "假设", "office": "假设"}
    sites, annual = [], []
    for u, x in UNITS.items():
        sites.append(dict(site_id=u, name_zh=x["name"], type="enterprise", industry="物流", product=x["use"], annual_output=x["floor"], output_unit="m²",
                          x_m=x["xy"][0], y_m=x["xy"][1], roof_area_m2=x["roof"], boiler_eff=0.9, control=x["control"], flex=x.get("flex", ""), kind=x["kind"], n_buildings=x["n"],
                          pv_existing_kWp=PV_KWP if u == "warehouse" else 0, source=f"{SRC}；面积、坐标、控制方为假设" if u not in ("charging", "office") else "资料里看不到，假设",
                          quality="C", note="已有光伏 3,000 kWp 来自资料，装在哪几栋是假设" if u == "warehouse" else ""))
        annual.append(dict(site_id=u, elec_MWh=mwh[u], steam_GJ=0, lt_heat_GJ=0, lt_supply_T_C=60, water_P_m3=x["water"] * 0.5, water_U_m3=0, water_L_m3=x["water"] * 0.5,
                           ww_m3=x["water"] * 0.7, ww_cod_mgL=300, clean_effluent_m3=0, waste_heat_GJ=0, waste_heat_T_C=35,
                           source=f"用电：{how[u]}（{mwh[u] * 1000 / x['floor']:.0f} kWh/m²，合计等于资料的 17,179.4 MWh）；用水：假设", quality="C",
                           note="高标仓电耗在公开统计范围内" if u == "warehouse" else ""))
    sites.append(dict(site_id="wwtp", name_zh="市政污水接口", type="wwtp", kind="", n_buildings=0, flex="", x_m=0, y_m=-450, roof_area_m2=0, boiler_eff=0, control="运营方", annual_output=0, pv_existing_kWp=0,
                      source="假设：生活污水排入市政管网，处理费含在水价里", quality="C"))
    cols = ["site_id", "name_zh", "type", "industry", "product", "annual_output", "output_unit", "x_m", "y_m", "roof_area_m2", "boiler_eff", "control", "flex", "kind", "n_buildings", "pv_existing_kWp", "source", "quality", "note"]
    return pd.DataFrame(sites)[cols], pd.DataFrame(annual)


def build_info() -> pd.DataFrame:
    base.PROVINCE = "sichuan"
    d = base.build_info()
    def put(key, r):
        d.loc[d["key"] == key, list(r)] = list(r.values())
    put("price_tap_water_per_m3", ref(["water_total_nonres_chengdu"], 4.43, "非居民水价（含污水处理费）", "元/m3"))
    put("discharge_fee_per_m3", dict(value=0.0, source="污水处理费已含在水价里", quality="C", note=""))
    put("price_pv_export", ref(["pv_market_price_sichuan"], 0.2, "光伏上网电价（保守值）", "元/kWh", note="机制电价 0.373 只给竞价入选的项目，所以没有默认采用"))
    d.loc[len(d)] = dict(key="green_premium_per_MWh", **ref(["green_power_premium_jiangsu"], 21.71, "绿电交易环境溢价", "元/MWh", note="没有查到四川数据，暂用江苏的"))
    d.loc[d["key"] == "green_premium_per_MWh", "quality"] = "C"
    return d


def build_accounting(pv_used: float) -> pd.DataFrame:
    """燃料和制冷剂：资料只给总数，由总能耗和总排放倒推。"""
    tce = TOTAL_TCE - TOTAL_MWH * CE_SOURCE
    diesel = tce * ps.get("tce_gj") / ps.get("ncv_diesel")
    co2 = diesel * ps.get("ef_diesel_co2")
    gwp = (ps.get("gwp_hfc125_ar6") + ps.get("gwp_hfc143a_ar6")) / 2
    ref_t = TOTAL_T - co2 - (TOTAL_MWH - pv_used) * ps.get("ef_grid_sichuan_2023")
    assert ref_t > 0, ref_t
    na = lambda k, why: dict(item_id=k, status="不适用", source=why, quality="C")
    rows = [na(k, "物流园没有这类设施") for k in ("coal", "lpg", "convert", "heat_in", "process", "process_other")] + [
        dict(item_id="oil_mobile", status="已填", activity=diesel, unit="t 柴油", co2_t=co2, tce=tce, quality="C",
             source=f"倒推：{SRC} 的综合能耗减去用电，剩余 {tce:,.0f} tce 全部当作柴油（场内货车、叉车、发电机）。如果有燃气，这里会偏高"),
        dict(item_id="refrigerant", status="已填", activity=ref_t / gwp, unit="t R507A", co2e_t=ref_t, quality="C",
             source=f"倒推：{SRC} 的位置法排放减去外购电和柴油。应换成冷库实际补充量和制冷剂种类"),
        dict(item_id="n2o", status="不适用", source="生活污水排入市政", quality="C"),
        dict(item_id="s3_transport", status="待填", source="外来货车的运输排放可能很大，需要吨公里数据，单独列示，不计入园区", quality=""),
    ]
    return pd.DataFrame(rows).reindex(columns=COLUMNS)


def main():
    info, (sites, annual), (dts, prof) = build_info(), build_sites_annual(), build_profiles()
    tech = base.build_tech()
    off = (tech["tech_id"] == "wwtp")
    tech.loc[off, ["value", "source", "quality", "note"]] = [0.0, "污水进市政管网，处理费含在水价里", "C", ""]
    extra = [("ev", "charger_kW", 1500.0, "kW", "充电站总充电功率", "假设：约 30 台 50 kW 桩"), ("cold", "up_frac", 0.4, "-", "冷库压缩机能多开的比例（相对最大负荷）", "假设"),
             ("cold", "dn_frac", 0.6, "-", "冷库每小时最多能少开的比例", "假设：库温在允许范围内，不能全停"), ("cold", "loss_per_h", 0.03, "1/h", "多制的冷量每小时散失比例", "假设")]
    tech = pd.concat([tech, pd.DataFrame([dict(tech_id=a, param=b, value=v, unit=u, name_zh=n, source=s, quality="C", note="") for a, b, v, u, n, s in extra])], ignore_index=True)
    case = Case(info, sites, annual, dts, prof, tech, name=NAME)
    case.accounting = build_accounting(sum(case.pv_existing_used(s) for s in case.enterprises))
    case.meta = dict(facility_type="工厂与园区", city="成都", climate="夏热冬冷", floor_area_m2=float(sites["annual_output"].sum()), anchor_use_MWh=TOTAL_MWH, anchor_tce=TOTAL_TCE,
                     anchor_co2e_t=TOTAL_T, note="物流园，骨架取自 Park Monitor 资料的蜀岫智慧物流园")
    out = ROOT / "data" / "cases" / f"{NAME}.xlsx"
    case.to_excel(out)
    print(f"已生成 {out}")
    for m in case.validate():
        print("  ", m)
    return out


if __name__ == "__main__":
    main()
