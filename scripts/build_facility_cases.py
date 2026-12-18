"""生成校园和政府机关两个示范案例：data/cases/demo_campus_wuhan.xlsx、demo_gov_beijing.xlsx

骨架取自 Park Monitor 资料里的“梧渡大学城”（武汉）和“朔衡政务商务园”（北京），那份资料本身是模拟数据。
  资料里有的：建筑名称（见界面截图）、全年用电、综合能耗、位置法排放、已有光伏
  资料里没有：面积、分项用电、人数、用水、燃气和热力的拆分。按下面写明的假设补齐，质量都标 C。
燃气（校园）和外购热力（机关）由“资料的位置法排放 − 外购电排放”倒推，这样总排放与资料一致；折标煤会差 1–6%，见 docs/07。
"""
from __future__ import annotations

import math

import pandas as pd

import build_demo_case as base
from build_demo_case import ROOT, Case, ps, ref
from parkopt.zerocarbon import COLUMNS

SRC = "Park Monitor 资料（模拟数据）"
CE = 0.308                                   # 该资料用的电力折标系数 kgce/kWh
SEASON_PV = {"summer": (5.8, 19.2, 1.25), "winter": (7.5, 17.8, 0.5), "trans": (6.5, 18.6, 1.0)}

# 每类建筑：小时形状（工作日）、基础负荷比例
SHAPES = {
    "teach": lambda h: 1.0 if 8 <= h < 22 else 0.05, "lab": lambda h: 1.0 if 8 <= h < 22 else 0.5,
    "library": lambda h: 1.0 if 8 <= h < 22 else 0.15, "gym": lambda h: 1.0 if 17 <= h < 21 else 0.6 if 8 <= h < 22 else 0.1,
    "dorm": lambda h: 0.35 if h < 6 else 0.7 if h < 8 else 0.4 if h < 17 else 1.0,
    "canteen": lambda h: 0.9 if 6 <= h < 8 else 1.0 if 11 <= h < 13 or 17 <= h < 19 else 0.25,
    "energy": lambda h: 1.0 if 8 <= h < 22 else 0.5,
    "office": lambda h: 1.0 if 8 <= h < 18 else 0.5 if h in (7, 18) else 0.0, "tower": lambda h: 1.0 if 8 <= h < 19 else 0.5 if h in (7, 19) else 0.0,
    "conf": lambda h: 0.8 if 9 <= h < 17 else 0.1, "hotel": lambda h: 1.0 if 18 <= h < 23 else 0.85 if 6 <= h < 9 else 0.7,
    "retail": lambda h: 1.0 if 10 <= h < 22 else 0.15, "heat": lambda h: 1.0,
    "plant": lambda h: 1.0,                                                  # 连续生产厂房：全天基本平
    "ward": lambda h: 1.0 if 8 <= h < 20 else 0.75,                          # 医院住院部：夜间也有 75%
    "clinic": lambda h: 1.0 if 8 <= h < 18 else 0.4,
    "dc": lambda h: 1.0, "dccool": lambda h: 1.0, "reefer": lambda h: 1.0,        # 数据中心机房和制冷、港口冷藏箱：全天平
    "port": lambda h: 1.0 if 6 <= h < 22 else 0.7,                             # 港口装卸设备：三班，夜间略低
}
BASE = 0.2

CAMPUS = dict(
    name="demo_campus_wuhan", prov="hubei", city="武汉", climate="夏热冬冷", ftype="校园", people=20000,
    anchors=dict(use=32679.9, tce=12017.0, co2=15794.9), pv_total=2400.0,
    # 日类型：(编号, 名称, 天数, 气候季, 学期模式, 分时电价模式[(模式, 权重)])
    days=[("term_hot", "夏季学期日", 52, "summer", "term", [("other", 1)]), ("term_mild", "春秋学期日", 126, "trans", "term", [("other", 1)]),
          ("term_cold", "冬季学期日", 28, "winter", "term", [("other", 1)]), ("we_term", "学期周末", 58, "trans", "we", [("other", 1)]),
          ("vac_summer", "暑假", 62, "summer", "vac", [("jul_aug", 1)]), ("vac_winter", "寒假", 39, "winter", "vac", [("other", 1)])],
    mode_f={"teach": (1, .25, .12), "lab": (1, .55, .45), "library": (1, .8, .3), "dorm": (1, .95, .12), "canteen": (1, .8, .1), "gym": (1, 1, .25), "energy": (1, .85, .5)},
    season_f={"teach": (1.2, 1.1, .85), "lab": (1.15, 1.05, .9), "library": (1.2, 1.1, .85), "dorm": (1.3, 1.05, .8), "canteen": (1.1, 1.0, .95), "gym": (1.2, 1.0, .9), "energy": (1.5, 1.0, .7)},
    units={  # kind, 栋数, 建筑面积 m², 屋顶 m², 坐标, 用电 MWh（None=余量）, 已有光伏 kWp, 年用水 m³, 用热占比（蒸汽/热水）, 控制方
        "teach": ("teach", 4, "教学楼 1–4 号", 120_000, 24_000, (-380, 220), 6600.0, 800.0, 64_000, (0, 0), "运营方"),
        "lab": ("lab", 2, "实验楼 1–2 号", 70_000, 12_000, (-380, -120), 7700.0, 0.0, 77_000, (0, 0), "运营方"),
        "library": ("library", 1, "图书馆", 40_000, 10_000, (-20, 90), 2800.0, 600.0, 13_000, (0, 0), "运营方"),
        "dorm": ("dorm", 4, "宿舍 1–4 号", 220_000, 36_000, (360, 260), 6160.0, 0.0, 290_000, (0, .30), "运营方"),
        "canteen": ("canteen", 1, "食堂", 20_000, 10_000, (110, -260), 3200.0, 0.0, 96_000, (.62, 0), "独立企业"),
        "gym": ("gym", 1, "体育馆", 25_000, 17_000, (430, -150), 1000.0, 1000.0, 38_000, (0, .08), "运营方"),
        "energy": ("energy", 1, "能源站", 3_000, 3_000, (-30, -440), None, 0.0, 62_000, (0, 0), "运营方"),
    },
    heat_split={"canteen": 0.62, "dorm": 0.30, "gym": 0.08},
    heat_kind="gas",
)
GOV = dict(
    name="demo_gov_beijing", prov="beijing", city="北京", climate="寒冷", ftype="政府机关", people=9000,
    anchors=dict(use=36912.5, tce=14742.1, co2=33281.6), pv_total=0.0,
    days=[(d, n, k, s, "wd" if wd else "we", p) for (d, n, k, s, wd), p in zip(base.DAYTYPES, [
        [("jul_aug", 62 / 122), ("other", 60 / 122)], [("jul_aug", 62 / 122), ("other", 60 / 122)], [("dec_jan", 61 / 90), ("other", 29 / 90)],
        [("dec_jan", 61 / 90), ("other", 29 / 90)], [("other", 1)], [("other", 1)]])],
    mode_f={"office": (1, .3, 0), "tower": (1, .3, 0), "conf": (1, .2, 0), "hotel": (1, 1.0, 0), "retail": (1, 1.1, 0), "heat": (1, 1, 0)},
    season_f={"office": (1.25, 0.95, .85), "tower": (1.25, 0.95, .85), "conf": (1.2, 1.0, .85), "hotel": (1.2, 1.05, .9), "retail": (1.25, 1.0, .9), "heat": (.1, 1.5, .5)},
    units={
        "gov": ("office", 4, "政务办公 1–4 号", 150_000, 25_000, (-380, 160), 12000.0, 0.0, 135_000, (0, 0), "运营方"),
        "tower": ("tower", 4, "写字楼 1–4 号", 170_000, 28_000, (-60, 300), 14000.0, 0.0, 153_000, (0, 0), "租户"),
        "conf": ("conf", 1, "会议中心", 40_000, 12_000, (330, 260), 2600.0, 0.0, 28_000, (0, 0), "运营方"),
        "hotel": ("hotel", 1, "酒店", 50_000, 8_000, (420, -90), 4200.0, 0.0, 120_000, (0, 0), "租户"),
        "retail": ("retail", 1, "配套商业", 30_000, 10_000, (90, -230), 3000.0, 0.0, 70_000, (0, 0), "租户"),
        "heat": ("heat", 1, "换热站", 3_000, 3_000, (-300, -330), None, 0.0, 4_000, (0, 0), "运营方"),
    },
    heat_kind="district",
)


def build_profiles(cfg: dict, units: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    idx = {"summer": 0, "winter": 1, "trans": 2}
    tou = pd.read_csv(ROOT / "data" / "reference" / "tou_periods.csv", encoding="utf-8-sig")
    tou = {k: dict(zip(g["hour"], g["period"])) for k, g in tou.groupby("province")}
    price = {k: ps.get(f"elec_tou_{cfg['prov']}_{k}") for k in ("sharp", "peak", "flat", "valley")}
    rows, src = [], "模型假设：各类建筑的作息、学期与假期系数、冷暖季节系数，见 scripts/build_facility_cases.py"
    put = lambda d, h, s, c, v, so, q: rows.append(dict(day_type=d, hour=h, site_id=s, carrier=c, value=v, source=so, quality=q))
    mi = {"term": 0, "wd": 0, "we": 1, "vac": 2}
    for u, x in units.items():
        kind = x[0]
        for d, _, _, season, mode, _ in cfg["days"]:
            m = cfg["mode_f"][kind][mi[mode] if cfg["ftype"] == "校园" else mi[mode]]
            f = m * cfg["season_f"][kind][idx[season]]
            for h in range(24):
                sh = SHAPES[kind](h)
                put(d, h, u, "elec", round(f * (BASE + (1 - BASE) * sh), 4), src, "C")
                put(d, h, u, "water", round(max(m, .1) * (0.1 + 0.9 * sh), 4), src, "C")
                put(d, h, u, "steam", round(max(m, .15) * (0.15 + 0.85 * sh) * (1.4 if season == "winter" else 0.7 if season == "summer" else 1.0), 4), src, "C")
                put(d, h, u, "lt_heat", round(max(m, .15) * (0.15 + 0.85 * sh) * (1.4 if season == "winter" else 0.7 if season == "summer" else 1.0), 4), src, "C")
    y = ref([f"pv_yield_{cfg['prov']}"], 1000.0, "光伏年发电量", "kWh/kWp")
    raw = {d: [k * max(0.0, math.sin(math.pi * (h + 0.5 - a) / (b - a))) if a <= h + 0.5 <= b else 0.0 for h in range(24)]
           for d, _, _, s, _, _ in cfg["days"] for a, b, k in [SEASON_PV[s]]}
    scale = y["value"] / sum(n * sum(raw[d]) for d, _, n, _, _, _ in cfg["days"])
    ids = "".join(f"[elec_tou_{cfg['prov']}_{k}]" for k in ("sharp", "peak", "flat", "valley"))
    for d, _, _, s, _, pats in cfg["days"]:
        for h in range(24):
            put(d, h, "_park", "pv", round(raw[d][h] * scale, 5), "形状为正弦假设；" + y["source"], "C")
            v = sum(w * price[tou[f"{cfg['prov']}:{p}" if p else cfg["prov"]][h]] for p, w in pats)
            put(d, h, "_park", "price_elec", round(v, 5), f"时段见 data/reference/tou_periods_sources.md；电价 {ids}，2026 年 12 月两部制 1-10 千伏，夏季和冬季的尖峰按月份天数加权", "B")
    dts = pd.DataFrame([{"day_type": d, "name_zh": n, "days": k, "source": "按学期和假期、冷暖季节估算的天数，未扣法定节假日", "quality": "C"} for d, n, k, _, _, _ in cfg["days"]])
    return dts, pd.DataFrame(rows)


def build(cfg: dict) -> Path:
    base.PROVINCE = cfg["prov"]
    units, A = cfg["units"], cfg["anchors"]
    SRC_ = cfg.get("src", SRC)                                            # 真实案例写自己的来源
    rest = A["use"] - sum(x[6] for x in units.values() if x[6] is not None)
    mwh = {u: (x[6] if x[6] is not None else rest) for u, x in units.items()}
    assert rest > 0, rest
    sites, annual = [], []
    for u, (kind, n, name, floor, roof, xy, _, pv0, water, (steam, lt), ctl) in units.items():
        sites.append(dict(site_id=u, name_zh=name, type="enterprise", industry=cfg["ftype"], product=f"{n} 栋" if n > 1 else "1 栋", annual_output=floor, output_unit="m²",
                          x_m=xy[0], y_m=xy[1], roof_area_m2=roof, boiler_eff=0.9, control=ctl, flex="", kind=kind, n_buildings=n, pv_existing_kWp=pv0,
                          source=f"{SRC_}：名称；面积、屋顶、位置、控制方为假设", quality="C", note=""))
        annual.append(dict(site_id=u, elec_MWh=mwh[u], steam_GJ=0.0, lt_heat_GJ=0.0, lt_supply_T_C=60, water_P_m3=water * .55, water_U_m3=water * .15, water_L_m3=water * .30,
                           ww_m3=water * .85, ww_cod_mgL=400, clean_effluent_m3=0, waste_heat_GJ=0, waste_heat_T_C=35,
                           source=f"用电：{'园区总用电减去其他单位' if units[u][6] is None else '面积假设 × 单位面积用电假设'}（{mwh[u] * 1000 / floor:.0f} kWh/m²）；用水：假设", quality="C", note=""))
    sites.append(dict(site_id="wwtp", name_zh="市政污水接口", type="wwtp", x_m=0, y_m=-520, roof_area_m2=0, boiler_eff=0, control="运营方", annual_output=0, pv_existing_kWp=0,
                      source="假设：污水排入市政管网，处理费含在水价里", quality="C", kind="", n_buildings=0, flex=""))
    cols = ["site_id", "name_zh", "type", "industry", "product", "annual_output", "output_unit", "x_m", "y_m", "roof_area_m2", "boiler_eff", "control", "flex", "kind", "n_buildings",
            "pv_existing_kWp", "source", "quality", "note"]
    sites, annual = pd.DataFrame(sites)[cols], pd.DataFrame(annual)
    for u, (p_, u_, l_) in cfg.get("water_split", {}).items():                # 个别设施的用水结构不同（如数据中心冷却塔补水可用再生水）
        i = annual["site_id"] == u
        w = (annual.loc[i, ["water_P_m3", "water_U_m3", "water_L_m3"]].sum(axis=1))
        annual.loc[i, "water_P_m3"], annual.loc[i, "water_U_m3"], annual.loc[i, "water_L_m3"] = w * p_, w * u_, w * l_
    info = base.build_info()
    def setrow(key, r):
        for k, v in r.items():
            info.loc[info["key"] == key, k] = v
    setrow("price_tap_water_per_m3", cfg["water"] if "water" in cfg else ref([f"water_total_nonres_{'beijing' if cfg['prov'] == 'beijing' else 'hubei'}"], 4.0, "非居民水价（含污水处理费）", "元/m3"))
    setrow("discharge_fee_per_m3", dict(value=0.0, source="污水处理费已含在水价里", quality="C", note=""))
    setrow("price_pv_export", ref([f"pv_market_price_{cfg['prov']}"], 0.3, "光伏上网电价（估计）", "元/kWh"))
    info.loc[len(info)] = dict(key="green_premium_per_MWh", **ref(["green_power_premium_jiangsu"], 21.71, "绿电交易环境溢价", "元/MWh", note="没有查到本地数据，暂用江苏的"))
    info.loc[info["key"] == "green_premium_per_MWh", "quality"] = "C"
    tech = base.build_tech()
    tech.loc[tech["tech_id"] == "wwtp", ["value", "source", "quality", "note"]] = [0.0, "污水进市政管网，处理费含在水价里", "C", ""]
    dts, prof = build_profiles(cfg, units)
    case = Case(info, sites, annual, dts, prof, tech, name=cfg["name"])
    ef = ps.get(f"ef_grid_{cfg['prov']}_2023")
    pv_used = sum(case.pv_existing_used(s) for s in case.enterprises)
    co2_left = A["co2"] - (A["use"] - pv_used) * ef if "co2" in A else 0.0   # 扣掉外购电排放后剩下的：燃气或外购热力
    assert co2_left > 0 or "co2" not in A, co2_left
    fuel = cfg.get("fuel", {})
    acc = lambda k, why: dict(item_id=k, status="不适用", source=why, quality="C")
    na = [acc(k, "没有这类设施") for k in ("coal", "lpg", "convert", "process", "process_other", "oil_mobile", "n2o")]
    if cfg["heat_kind"] == "none":
        gj = 0.0
        extra = na + [acc("heat_in", "没有外购热力"), acc("gas", "资料没有燃气数据，未计入")]
        heat_note = "没有燃气和外购热力数据，未计入"
    elif cfg["heat_kind"] in ("gas", "mixed"):
        gj = fuel["gas_Nm3"] * 0.0389 / 1 if "gas_Nm3" in fuel else co2_left / ps.get("ef_ng_co2_per_gj")      # 天然气低位发热量按 38.9 MJ/Nm3（典型值）
        for u, x in units.items():
            sh = cfg["heat_split"].get(u, 0)
            annual.loc[annual["site_id"] == u, "steam_GJ"] = gj * x[9][0] * 0.9 if x[9][0] else 0.0
            annual.loc[annual["site_id"] == u, "lt_heat_GJ"] = gj * x[9][1] * 0.9 if x[9][1] else 0.0
        extra = na + [acc("heat_in", "自备燃气锅炉，没有外购热力")]
        heat_note = f"燃气 {gj:,.0f} GJ，" + ("来自资料给的用气量" if "gas_Nm3" in fuel else "由资料的位置法排放倒推")
        if cfg["heat_kind"] == "mixed":                                     # 自备燃气 + 外购热力（集中供暖、蒸汽）：外购部分只进核算，不进优化
            buy = fuel["heat_GJ"]
            extra = [e for e in extra if e["item_id"] != "heat_in"] + [dict(item_id="heat_in", status="已填", activity=buy, unit="GJ", co2_t=buy * 0.11, tce=buy / ps.get("tce_gj"),
                                                                              quality=fuel.get("heat_quality", "C"), source=fuel.get("heat_source", f"{SRC_}：外购热力，因子 0.11 tCO2/GJ（国家核算方法缺省值）"))]
            heat_note += f"；外购热力 {buy:,.0f} GJ（只进零碳核算）"
    else:
        gj = fuel["heat_GJ"] if "heat_GJ" in fuel else (co2_left / ps.get("ef_heat_default") if ps.has("ef_heat_default") else co2_left / 0.11)
        extra = na + [dict(item_id="heat_in", status="已填", activity=gj, unit="GJ", co2_t=gj * 0.11, tce=gj / ps.get("tce_gj"), quality="C",
                           source=(f"由 {SRC_} 的综合能耗扣掉电和油品后折算，全部当作外购热力，因子 0.11 tCO2/GJ（国家核算方法缺省值）" if "heat_GJ" in fuel else f"倒推：{SRC_} 的位置法排放减去外购电排放，全部当作市政热力，因子 0.11 tCO2/GJ（国家核算方法缺省值）")),
                           acc("gas", "全部由市政热力供暖")]
        extra = [e for e in extra if e["item_id"] != "gas"]
        heat_note = f"外购热力 {gj:,.0f} GJ，" + ("由资料的综合能耗折算" if "heat_GJ" in fuel else "由资料的位置法排放倒推")
    if "oil_mobile_GJ" in cfg:                                                  # 港口的柴油（场内拖车、轮胎吊等）：只进核算
        g = cfg["oil_mobile_GJ"]
        extra = [e for e in extra if e["item_id"] != "oil_mobile"] + [dict(item_id="oil_mobile", status="已填", activity=g, unit="GJ", co2_t=g * 0.0741, tce=g / ps.get("tce_gj"), quality="C",
                                                                         source=f"{SRC_}：柴油按总能耗扣电后的剩余折算；排放因子取 IPCC 缺省 74.1 kgCO2/GJ")]
    extra.append(dict(item_id="refrigerant", status="待填", source="资料里没有制冷剂数据；中央空调的补充量和种类要向物业取", quality=""))
    case = Case(info, sites, annual, dts, prof, tech, name=cfg["name"])
    case.accounting = pd.DataFrame(extra).reindex(columns=COLUMNS)
    case.meta = dict(facility_type=cfg["ftype"], city=cfg["city"], climate=cfg["climate"], people=cfg["people"], floor_area_m2=float(sites["annual_output"].sum()),
                     **{k: A[v] for k, v in (("anchor_use_MWh", "use"), ("anchor_tce", "tce"), ("anchor_co2e_t", "co2")) if v in A and not cfg.get("scenario")}, heat_note=heat_note, note=cfg.get("note", f"骨架取自 {SRC_}"))
    out = ROOT / "data" / "cases" / f"{cfg['name']}.xlsx"
    case.to_excel(out)
    print(f"已生成 {out}；{heat_note}")
    for m in case.validate():
        print("  ", m)
    return out


from pathlib import Path  # noqa: E402

if __name__ == "__main__":
    for c in (CAMPUS, GOV):
        build(c)
