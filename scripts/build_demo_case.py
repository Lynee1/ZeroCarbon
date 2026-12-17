"""生成示范园区案例：data/cases/demo_food_park_jiangsu.xlsx

一个虚构的江苏食品饮料园区：啤酒厂、乳品厂、饮料厂、肉类加工厂 + 园区污水厂。
- 价格、排放因子、技术参数：取自 data/reference（公开资料，带来源）
- 企业年度用能用水：产量 × 行业基准（参考库）× 拆分假设（本脚本内，标 C）
- 逐时曲线：按班次和季节构造的形状（标 C）
有真实数据时，不要改这个脚本：复制生成的 Excel，直接替换数字。
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from parkopt.case import Case  # noqa: E402
from parkopt.finance import FIELDS  # noqa: E402
from parkopt.params import ParamStore  # noqa: E402

ps = ParamStore(ROOT / "data" / "reference")
PROVINCE = "jiangsu"


def ref(ids: list[str] | str, default: float, name: str, unit: str, scale: float = 1.0, note: str = "") -> dict:
    """从参考库取值；取不到用后备值并标 C。返回一行带来源的记录。"""
    ids = [ids] if isinstance(ids, str) else ids
    v, used = ps.first(ids, default)
    if used == "default":
        src, q = "后备假设（参考库未找到：" + "/".join(ids) + "）", "C"
    else:
        src, q = ps.source(used)
        src = f"[{used}] {src}"
    return {"value": v * scale, "unit": unit, "name_zh": name, "source": src, "quality": q, "note": note}


# ---------------- info ----------------
def build_info() -> pd.DataFrame:
    rows = {
        "discount_rate": ref(["fin_discount_rate"], 0.06, "折现率", "-"),
        "carbon_price_shadow": {"value": 0.0, "unit": "元/tCO2e", "name_zh": "影子碳价（计入目标）",
                                "source": "食品企业未纳入全国碳市场，基准情景取 0；界面可调", "quality": "B", "note": ""},
        "ref_cea_price": ref(["price_cea_latest", "price_cea_2025_avg"], 90.0, "全国碳市场 CEA 参考价", "元/tCO2e",
                             note="仅供界面调影子碳价时参考"),
        "ef_grid_tCO2_per_MWh": ref([f"ef_grid_{PROVINCE}_2023", "ef_grid_default"],
                                    0.5306, "电网排放因子（园区所在省 2023 年）", "tCO2/MWh"),
        "ef_ng_tCO2_per_GJ": ref(["ef_ng_co2_per_gj"], 0.05561, "天然气 CO2 排放因子", "tCO2/GJ"),
        "ng_ncv_GJ_per_Nm3": ref(["ncv_ng"], 389.31, "天然气低位发热量", "GJ/Nm3", scale=1e-4,
                                 note="参考库单位 GJ/万Nm3，×1e-4"),
        "gwp_ch4": ref(["gwp_ch4_ar6", "gwp_ch4_ar5"], 27.9, "甲烷全球增温潜势", "-"),
        "mcf_aerobic": ref(["mcf_aerobic_wellmanaged"], 0.0, "好氧处理甲烷修正因子 MCF", "-"),
        "bo_kgCH4_per_kgCOD": ref(["ipcc_bo_cod"], 0.25, "最大产甲烷能力 Bo", "kgCH4/kgCOD"),
        "price_pv_export": ref([f"pv_mechanism_price_{PROVINCE}", f"coal_benchmark_price_{PROVINCE}"], 0.391,
                               "光伏上网电价（增量项目机制电价）", "元/kWh"),
        "price_pv_market": ref([f"pv_market_price_{PROVINCE}"], 0.32, "光伏余电市场化上网电价", "元/kWh", note="余电分析用；机制电价只适用于规定时间前并网的项目"),
        "capacity_charge_per_kVA_month": ref([f"elec_capacity_charge_{PROVINCE}"], 32.0, "容量电价", "元/kVA·月", note="电费优化页用"),
        "demand_charge_per_kW_month": ref([f"elec_demand_charge_{PROVINCE}"], 32.0, "需量电价", "元/kW·月"),
        "price_ng_per_Nm3": ref([f"ng_price_ind_{PROVINCE}"], 3.8, "工业天然气价格", "元/Nm3"),
        "price_tap_water_per_m3": ref(["water_tap_ind_suzhou", f"water_tap_ind_{PROVINCE}"], 4.0,
                                      "工业自来水价（不含污水处理费）", "元/m3"),
        "price_sludge_per_t": ref(["sludge_disposal_cost", "sludge_disposal_cost_jiangsu", "wwtp_sludge_disposal_cost"], 300.0,
                                  "污泥处置费（湿泥）", "元/t"),
        "discharge_fee_per_m3": ref(["discharge_env_tax_per_m3"], 0.3, "达标排放环保税折算", "元/m3",
                                    note="按出水 COD 50 mg/L 和水污染物税额折算"),
        "settle_price_elec_per_MWh": ref([f"elec_tou_{PROVINCE}_flat"], 0.65, "M&V 结算电价（平段）", "元/MWh", scale=1000),
        "emc_share": ref(["emc_share_default"], 0.7, "合同能源管理服务方分成比例", "-"),
    }
    rows["steam_hp_cop"] = ref(["hp_cop_lift80_steam"], 2.4, "高温热泵（制蒸汽）能效比", "-", note="达标路径估算用")
    rows["steam_hp_capex"] = ref(["hp_capex_steam"], 4000, "高温热泵单位投资", "元/kW", note="达标路径估算用；丹麦资料折合约 1.5 万元/kW，国产较低但没有公开报价")
    rows["steam_hp_capex_high"] = {"value": 12000, "unit": "元/kW", "name_zh": "高温热泵单位投资（高值）", "source": "[hp_capex_steam] 高值；" + ps.source("hp_capex_steam")[0],
                                   "quality": "B", "note": "达标路径估算用，丹麦能源署示例折算"}
    rows["steam_hp_hours"] = {"value": 6000, "unit": "h/年", "name_zh": "高温热泵年满负荷小时", "source": "模型假设", "quality": "C", "note": "达标路径估算用"}
    for _, key, pid, default, scale, unit, name in FIELDS:     # 财税参数，供财务测算用
        rows[key] = ref([pid], default / scale, name, unit)
        rows[key]["value"] *= scale
    # 自来水价：参考库是含污水处理费的综合水价；园区污水厂成本由模型单独计算，故扣除污水处理费
    if ps.has("water_tap_ind_suzhou") and ps.has("sewage_fee_ind_suzhou"):
        tap, sew = ps.get("water_tap_ind_suzhou"), ps.get("sewage_fee_ind_suzhou")
        rows["price_tap_water_per_m3"].update(
            value=tap - sew, source="[water_tap_ind_suzhou]−[sewage_fee_ind_suzhou] " + ps.source("water_tap_ind_suzhou")[0],
            quality=ps.source("water_tap_ind_suzhou")[1], note=f"综合水价 {tap} − 污水处理费 {sew}；苏州文件为 2017 年，可能已上调")
    return pd.DataFrame([{"key": k, **v} for k, v in rows.items()])[
        ["key", "value", "unit", "name_zh", "source", "quality", "note"]]


# ---------------- 企业 ----------------
# 产量与拆分假设（C）：同规模企业的典型做法，真实项目以计量数据为准
ENTERPRISES = {
    "brewery": dict(name="啤酒厂", industry="啤酒", product="啤酒", out=200_000, unit="kL", xy=(650, 300), roof=40_000,
                    steam_share=0.70, lt_T=80, P=0.45, U=0.30, L=0.25, ce=0.20, wh_frac=0.35, wh_T=40,
                    season=dict(summer=1.30, winter=0.70, trans=1.0), weekend=0.6, cod_default=2500,
                    bench=dict(water=3.5, ww=0.75, elec=85.0, heat=0.8)),
    "dairy": dict(name="乳品厂", industry="乳制品", product="液态奶", out=150_000, unit="t", xy=(-550, 400), roof=30_000,
                  steam_share=0.50, lt_T=85, P=0.30, U=0.40, L=0.30, ce=0.25, wh_frac=0.30, wh_T=35,
                  season=dict(summer=0.95, winter=1.0, trans=1.02), weekend=0.8, cod_default=2000,
                  bench=dict(water=4.5, ww=0.80, elec=100.0, heat=0.6)),
    "beverage": dict(name="饮料厂", industry="软饮料", product="饮料", out=300_000, unit="t", xy=(450, -500), roof=50_000,
                     steam_share=0.40, lt_T=80, P=0.65, U=0.20, L=0.15, ce=0.30, wh_frac=0.20, wh_T=35,
                     season=dict(summer=1.30, winter=0.75, trans=1.0), weekend=0.5, cod_default=1500,
                     bench=dict(water=1.7, ww=0.45, elec=40.0, heat=0.15)),
    "meat": dict(name="肉类加工厂", industry="肉类", product="生猪屠宰", out=1_000_000, unit="头", xy=(-750, -300),
                 roof=25_000, steam_share=0.30, lt_T=75, P=0.55, U=0.20, L=0.25, ce=0.15, wh_frac=0.40, wh_T=35,
                 season=dict(summer=0.90, winter=1.15, trans=1.0), weekend=0.4, cod_default=2500,
                 bench=dict(water=0.40, ww=0.85, elec=8.0, heat=0.10)),
}
# 参考库里的行业基准 id。注意：排放标准里的"基准排水量"是上限（常大于实际取水），
# 所以实际排水 = 取水定额 × 排水比例（这里 ww 是比例）。
BENCH_IDS = {
    "brewery": dict(water=["brewery_water_per_kl"], ww=["brewery_ww_ratio"], elec=["brewery_elec_per_kl"],
                    heat=["brewery_heat_per_kl"], cod=["brewery_ww_cod"]),
    "dairy": dict(water=["dairy_water_per_t_pasteur"], ww=["dairy_ww_ratio"], elec=["dairy_elec_per_t"],
                  heat=["dairy_heat_per_t"], cod=["dairy_ww_cod"]),
    "beverage": dict(water=["bev_water_per_t"], ww=["bev_ww_ratio"], elec=["bev_elec_per_t"],
                     heat=["bev_heat_per_t"], cod=["bev_ww_cod"]),
    "meat": dict(water=["meat_water_per_head"], ww=["meat_ww_ratio"], elec=["meat_elec_per_head"],
                 heat=["meat_heat_per_head"], cod=["meat_ww_cod"]),
}


def build_sites_annual() -> tuple[pd.DataFrame, pd.DataFrame]:
    sites, annual = [], []
    boiler = ref(["boiler_gas_eff"], 0.90, "燃气锅炉效率", "-")
    for sid, e in ENTERPRISES.items():
        b = {}
        srcs = []
        for k in ("water", "ww", "elec", "heat"):
            r = ref(BENCH_IDS[sid][k], e["bench"][k], k, "")
            b[k] = r["value"]
            srcs.append(f"{k}:{r['source'][:60]}({r['quality']})")
        cod = ref(BENCH_IDS[sid]["cod"], e["cod_default"], "COD", "mg/L")
        out = e["out"]
        intake, heat = out * b["water"], out * b["heat"]
        sites.append({"site_id": sid, "name_zh": e["name"], "type": "enterprise", "industry": e["industry"],
                      "product": e["product"], "annual_output": out, "output_unit": e["unit"],
                      "x_m": e["xy"][0], "y_m": e["xy"][1], "roof_area_m2": e["roof"], "boiler_eff": boiler["value"],
                      "control": "独立企业" if sid in ("brewery", "beverage") else "租户",
                      "source": "虚构示范企业；规模、坐标、屋顶面积为假设", "quality": "C", "note": ""})
        annual.append({
            "site_id": sid, "elec_MWh": out * b["elec"] / 1000, "steam_GJ": heat * e["steam_share"],
            "lt_heat_GJ": heat * (1 - e["steam_share"]), "lt_supply_T_C": e["lt_T"],
            "water_P_m3": intake * e["P"], "water_U_m3": intake * e["U"], "water_L_m3": intake * e["L"],
            "ww_m3": intake * b["ww"], "ww_cod_mgL": cod["value"],
            "clean_effluent_m3": intake * b["ww"] * e["ce"],
            "waste_heat_GJ": heat * e["wh_frac"], "waste_heat_T_C": e["wh_T"],
            "source": "产量×行业基准；" + "；".join(srcs) + f"；COD:{cod['source'][:60]}",
            "quality": "C",
            "note": (f"拆分假设：蒸汽占热 {e['steam_share']:.0%}；用水 P/U/L={e['P']}/{e['U']}/{e['L']}；"
                     f"清净排水占排水 {e['ce']:.0%}；可回收余热占用热 {e['wh_frac']:.0%}，{e['wh_T']}°C"),
        })
    sites.append({"site_id": "wwtp", "name_zh": "园区污水厂", "type": "wwtp", "industry": "", "product": "",
                  "annual_output": 0, "output_unit": "", "x_m": 0, "y_m": 0, "roof_area_m2": 0, "boiler_eff": 0, "control": "运营方",
                  "source": "虚构", "quality": "C", "note": "园区中心"})
    return pd.DataFrame(sites), pd.DataFrame(annual)


# ---------------- 典型日与曲线 ----------------
DAYTYPES = [("summer_wd", "夏季工作日", 87, "summer", True), ("summer_we", "夏季休息日", 35, "summer", False),
            ("winter_wd", "冬季工作日", 64, "winter", True), ("winter_we", "冬季休息日", 26, "winter", False),
            ("trans_wd", "过渡季工作日", 109, "trans", True), ("trans_we", "过渡季休息日", 44, "trans", False)]


def shift_shape(h: int) -> float:
    """两班制：7–23 点高负荷，夜间保温/冷库基础负荷 0.45。"""
    return 1.0 if 7 <= h < 23 else 0.45


# 典型日季节 -> tou_periods.csv 里的时段方案（江苏：7–8 月、12–1 月有尖峰；春秋季时段不同）
TOU_VARIANT = {"summer": f"{PROVINCE}:jul_aug", "winter": f"{PROVINCE}:dec_jan", "trans": f"{PROVINCE}:spring_autumn"}


def load_tou() -> dict:
    """返回 {season: {hour: period}}。来源见 data/reference/tou_periods_sources.md。"""
    p = ROOT / "data" / "reference" / "tou_periods.csv"
    base = {h: ("valley" if h < 8 else "peak" if h in (8, 9, 10, 17, 18, 19, 20, 21) else "flat") for h in range(24)}
    if not p.exists():
        return {s: base for s in TOU_VARIANT}
    df = pd.read_csv(p, encoding="utf-8-sig")
    out = {}
    for season, variant in TOU_VARIANT.items():
        sub = df[df["province"] == variant]
        if sub.empty:
            sub = df[df["province"] == PROVINCE]
        out[season] = {int(r.hour): str(r.period) for r in sub.itertuples()} if not sub.empty else base
    return out


def build_profiles() -> tuple[pd.DataFrame, pd.DataFrame, list]:
    dts = pd.DataFrame([{"day_type": d, "name_zh": n, "days": days} for d, n, days, _, _ in DAYTYPES])
    rows = []
    for sid, e in ENTERPRISES.items():
        for d, _, _, season, wd in DAYTYPES:
            f_day = e["season"][season] * (1.0 if wd else e["weekend"])
            for h in range(24):
                sh = shift_shape(h)
                for carrier in ("elec", "steam", "lt_heat", "water", "waste_heat"):
                    v = f_day * (sh if carrier != "elec" else 0.25 + 0.75 * sh)   # 电有制冷等基础负荷
                    rows.append({"day_type": d, "hour": h, "site_id": sid, "carrier": carrier, "value": round(v, 4)})
    # 光伏：正弦形，季节系数，整体缩放到年等效利用小时
    pv_yield = ref([f"pv_yield_{PROVINCE}", "pv_yield"], 1100.0, "光伏年发电量", "kWh/kWp")
    seas = {"summer": (5.5, 18.5, 1.15), "winter": (7.0, 17.0, 0.65), "trans": (6.0, 18.0, 1.0)}
    raw = {}
    for d, _, days, season, _ in DAYTYPES:
        a, b, k = seas[season]
        raw[d] = [k * max(0.0, math.sin(math.pi * (h + 0.5 - a) / (b - a))) if a <= h + 0.5 <= b else 0.0 for h in range(24)]
    annual_raw = sum(days * sum(raw[d]) for d, _, days, _, _ in DAYTYPES)
    scale = pv_yield["value"] / annual_raw
    tou = load_tou()
    prices = {}
    for per in ("sharp", "peak", "flat", "valley"):
        r = ref([f"elec_tou_{PROVINCE}_{per}"], {"sharp": 1.10, "peak": 0.95, "flat": 0.62, "valley": 0.30}[per],
                f"分时电价-{per}", "元/kWh")
        prices[per] = r
    for d, _, _, season, _ in DAYTYPES:
        for h in range(24):
            rows.append({"day_type": d, "hour": h, "site_id": "_park", "carrier": "pv", "value": round(raw[d][h] * scale, 5)})
            per = tou[season].get(h, "flat")
            rows.append({"day_type": d, "hour": h, "site_id": "_park", "carrier": "price_elec",
                         "value": prices.get(per, prices["flat"])["value"]})
    # 逐行写来源：电价有官方出处，形状曲线是假设
    df = pd.DataFrame(rows)
    shape_q = "模型假设：两班制（7–23 点高负荷），季节和周末系数见 scripts/build_demo_case.py"
    df["source"], df["quality"] = shape_q, "C"
    pv_row = df["carrier"] == "pv"
    df.loc[pv_row, "source"] = f"形状为正弦假设；全年电量 {pv_yield['source'][:80]}"
    pe = df["carrier"] == "price_elec"
    by_price = {r["value"]: r for r in prices.values()}
    df.loc[pe, "source"] = [f"时段：苏发改价格发〔2025〕426号（tou_periods.csv）；电价：{by_price[v]['source'][:90]}" for v in df.loc[pe, "value"]]
    df.loc[pe, "quality"] = [by_price[v]["quality"] for v in df.loc[pe, "value"]]
    dts["source"] = "天数按日历和 5:2 工作日比例划分（夏 6–9 月，冬 12–2 月，其余为过渡季），未扣法定节假日"
    dts["quality"] = "C"
    return dts, df, [pv_yield] + list(prices.values())


# ---------------- 模型之外的排放源和指标 ----------------
def build_accounting(annual: pd.DataFrame) -> pd.DataFrame:
    """活动量是按行业常见水平假设的（C），排放因子有出处。没有依据的项目留作"待填"。"""
    diesel_t = 120.0
    tn_kg = annual["ww_m3"].sum() * 60 / 1000                     # 假设进水总氮 60 mg/L
    n2o = tn_kg * ps.get("ef_n2o_wwtp_2019") * 44 / 28 / 1000
    gwp507 = (ps.get("gwp_hfc125_ar6") + ps.get("gwp_hfc143a_ar6")) / 2     # R507A = R125/R143a 各 50%
    leak = 0.3                                                    # t/年
    grain = ENTERPRISES["brewery"]["out"] * 10 / 1.173 * ps.get("brewery_grain_waste") / 1000
    meat = ENTERPRISES["meat"]["out"] * ps.get("meat_byproduct") / 1000
    na = lambda k, why: dict(item_id=k, status="不适用", source=why, quality="C")
    rows = [
        na("coal", "示范园区不用煤"), na("lpg", "示范园区不用液化气"), na("convert", "食品园区没有炼油、制气等加工转换"),
        na("heat_in", "各厂自备燃气锅炉，没有外购蒸汽"), na("process", "食品园区没有附件 4 所列的工业产品"),
        dict(item_id="oil_mobile", status="已填", activity=diesel_t, unit="t 柴油", co2_t=diesel_t * ps.get("ef_diesel_co2"),
             tce=diesel_t * ps.get("ncv_diesel") / ps.get("tce_gj"), source="用量为假设；因子 [ef_diesel_co2] " + ps.source("ef_diesel_co2")[0], quality="C"),
        dict(item_id="n2o", status="已填", activity=tn_kg / 1000, unit="t 总氮", co2e_t=n2o * ps.get("gwp_n2o_ar6"),
             source="总氮浓度 60 mg/L 为假设；因子 [ef_n2o_wwtp_2019]、[gwp_n2o_ar6]", quality="C"),
        dict(item_id="refrigerant", status="已填", activity=leak, unit="t R507A", co2e_t=leak * gwp507,
             source=f"年泄漏量为假设；GWP {gwp507:,.0f} 由 R125、R143a 各半计算。用氨制冷的冷库应填 0", quality="C"),
        dict(item_id="solid", status="已填", activity=grain + meat, unit="t", rate_pct=90.0,
             source=f"酒糟 {grain:,.0f} t、屠宰副产品 {meat:,.0f} t，按文献产生系数算；90% 利用率为假设，未含污泥和包装废物", quality="C"),
    ]
    from parkopt.zerocarbon import COLUMNS
    return pd.DataFrame(rows).reindex(columns=COLUMNS)


# ---------------- 技术卡片 ----------------
def build_tech() -> pd.DataFrame:
    # (技术, 参数, 参考库 id, 后备值[模型单位], 模型单位, 中文名, 参考库值→模型单位的换算系数)
    T = [
        ("pv", "capex_per_kWp", ["pv_capex"], 3000, "元/kWp", "屋顶光伏单位投资", 1000),          # 元/W -> 元/kWp
        ("pv", "om_frac", ["fin_om_pv"], 0.015, "-", "年运维占投资比例", 1),
        ("pv", "life_yr", ["pv_lifetime"], 25, "年", "寿命", 1),
        ("pv", "kWp_per_m2", ["pv_area_density"], 0.15, "kWp/m2", "单位屋顶面积装机（含可用率）", 1),
        ("bess", "capex_per_kWh", ["bess_capex"], 750, "元/kWh", "工商业储能系统单价", 1000),      # 元/Wh -> 元/kWh
        ("bess", "rt_eff", ["bess_rte"], 0.86, "-", "往返效率", 1),
        ("bess", "c_rate", ["bess_c_rate"], 0.5, "1/h", "充放电倍率", 1),
        ("bess", "om_frac", ["bess_om"], 0.02, "-", "年运维比例", 1),
        ("bess", "life_yr", ["bess_lifetime"], 12, "年", "寿命", 1),
        ("hp", "capex_per_kW", ["hp_capex_water"], 2000, "元/kW", "工业热泵单位投资（制热水）", 1),
        ("hp", "capex_fixed", [], 300_000, "元", "热泵固定投资（接口、控制）", 1),
        ("hp", "carnot_eff", ["hp_cop_carnot_eff"], 0.50, "-", "卡诺效率", 1),
        ("hp", "cop_max", [], 7.0, "-", "COP 上限", 1),
        ("hp", "om_frac", ["hp_om"], 0.02, "-", "年运维比例", 1),
        ("hp", "life_yr", ["hp_lifetime"], 20, "年", "寿命", 1),
        ("cascade", "capex_per_m", ["pipe_water_capex_dn150"], 500, "元/m", "清净排水管线单价（DN150）", 1),
        ("cascade", "capex_fixed", [], 200_000, "元", "每条管线固定投资（泵、水箱、在线水质仪）", 1),
        ("cascade", "internal_len_m", [], 200, "m", "厂内回用管线长度", 1),
        ("cascade", "pump_kWh_per_m3", ["pump_kwh_m3_100m"], 0.12, "kWh/m3", "输送电耗（按 30 m 扬程）", 0.3),
        ("cascade", "om_frac", ["pipe_om"], 0.01, "-", "年运维比例", 1),
        ("cascade", "life_yr", ["pipe_lifetime"], 30, "年", "寿命", 1),
        ("reuse", "capex_per_m3d", ["reuse_ro_capex"], 3000, "元/(m3/d)", "UF+RO 再生水厂单位投资（按进水）", 1),
        ("reuse", "capex_fixed", [], 2_000_000, "元", "再生水厂固定投资", 1),
        ("reuse", "recovery", ["reuse_ro_recovery"], 0.70, "-", "产水率", 1),
        ("reuse", "kWh_per_m3", [], 0.84, "kWh/m3进水", "单位进水电耗（下方由产水电耗换算）", 1),
        ("reuse", "chem_per_m3", [], 2.2, "元/m3进水", "药剂、膜更换等非电运行费（下方换算）", 1),
        ("reuse", "pipe_capex_per_m", ["pipe_water_capex_dn150"], 500, "元/m", "再生水管网单价", 1),
        ("reuse", "pipe_pump_kWh_per_m3", ["pump_kwh_m3_100m"], 0.16, "kWh/m3", "再生水输送电耗（按 40 m 扬程）", 0.4),
        ("reuse", "om_frac", ["reuse_om"], 0.03, "-", "年运维比例", 1),
        ("reuse", "life_yr", ["reuse_lifetime"], 20, "年", "寿命", 1),
        ("anaerobic", "capex_per_kgCODd", ["an_capex"], 250, "元/(kgCOD/d)", "IC/UASB 单位投资", 1),
        ("anaerobic", "capex_fixed", [], 3_000_000, "元", "厌氧系统固定投资（调节池、沼气净化、火炬）", 1),
        ("anaerobic", "cod_removal", ["an_cod_removal_ic"], 0.84, "-", "COD 去除率（IC 反应器）", 1),
        ("anaerobic", "ch4_Nm3_per_kgCOD", [], 0.29, "Nm3 CH4/kgCOD", "甲烷产率（下方由沼气产率×甲烷含量换算）", 1),
        ("anaerobic", "ch4_leak_frac", ["biogas_leakage_fraction"], 0.05, "-", "甲烷逸散比例", 1),
        ("anaerobic", "min_cod_mgL", [], 1500, "mg/L", "进入厌氧的来水 COD 下限", 1),
        ("anaerobic", "opex_per_kgCOD", [], 0.05, "元/kgCOD", "运行费（不含电）", 1),
        ("anaerobic", "om_frac", ["fin_om_anaerobic"], 0.03, "-", "年运维比例", 1),
        ("anaerobic", "life_yr", ["an_lifetime"], 25, "年", "寿命", 1),
        ("biogas_boiler", "capex_per_kW", ["boiler_biogas_capex"], 300, "元/kW", "沼气锅炉单位投资", 1),
        ("biogas_boiler", "eff", ["boiler_biogas_eff"], 0.88, "-", "锅炉效率", 1),
        ("biogas_boiler", "om_frac", ["boiler_om"], 0.03, "-", "年运维比例", 1),
        ("biogas_boiler", "life_yr", ["boiler_lifetime"], 20, "年", "寿命", 1),
        ("steam_net", "capex_per_m", ["pipe_steam_capex_dn200"], 1800, "元/m", "蒸汽管网单价（DN200，含保温）", 1),
        ("steam_net", "loss_frac", ["pipe_steam_loss_frac_km"], 0.03, "-", "管网热损失（按约 1 km 管长）", 1),
        ("steam_net", "om_frac", ["pipe_om"], 0.01, "-", "年运维比例", 1),
        ("steam_net", "life_yr", ["pipe_lifetime"], 30, "年", "寿命", 1),
        ("wwtp", "kWh_per_m3", [], 0.10, "kWh/m3", "污水厂与水量相关的电耗（提升、搅拌、回流）", 1),
        ("wwtp", "kWh_per_kgCOD", ["wwtp_kwh_kgcod"], 1.0, "kWh/kgCOD", "好氧曝气电耗", 1),
        ("wwtp", "sludge_t_per_kgCOD", ["wwtp_sludge_yield"], 0.00175, "t湿泥/kgCOD", "好氧污泥产率（干泥→80%含水湿泥）", 0.005),
    ]
    rows = []
    for tech, param, ids, default, unit, name, scale in T:
        if ids:
            r = ref(ids, default, name, unit, scale=1.0)
            # 参考库单位可能与模型不同（如 元/W -> 元/kWp），按 scale 换算
            if r["source"].startswith("[") and scale != 1:
                r["value"] *= scale
                r["note"] = f"参考库值 ×{scale} 换算单位"
        else:
            r = {"value": default, "unit": unit, "name_zh": name, "source": "模型假设", "quality": "C", "note": ""}
        rows.append({"tech_id": tech, "param": param, **{k: r[k] for k in ("value", "unit", "name_zh", "source", "quality", "note")}})

    # 需要组合换算的参数
    def put(tech, param, value, src, q, note):
        for row in rows:
            if row["tech_id"] == tech and row["param"] == param:
                row.update(value=value, source=src, quality=q, note=note)

    rec = next(r["value"] for r in rows if r["param"] == "recovery")
    if ps.has("reuse_ro_kwh_m3"):
        kwh_p = ps.get("reuse_ro_kwh_m3")
        put("reuse", "kWh_per_m3", kwh_p * rec, "[reuse_ro_kwh_m3]×产水率 " + ps.source("reuse_ro_kwh_m3")[0],
            ps.source("reuse_ro_kwh_m3")[1], f"参考库 {kwh_p} kWh/m3产水 × 产水率 {rec}")
    if ps.has("reuse_ro_opex") and ps.has("reuse_ro_kwh_m3"):
        flat = ps.get(f"elec_tou_{PROVINCE}_flat", 0.65)
        opex_p, kwh_p = ps.get("reuse_ro_opex"), ps.get("reuse_ro_kwh_m3")
        put("reuse", "chem_per_m3", max(0.0, (opex_p - kwh_p * flat) * rec),
            "[reuse_ro_opex] " + ps.source("reuse_ro_opex")[0], ps.source("reuse_ro_opex")[1],
            f"(总运行费 {opex_p} − 电费 {kwh_p}×{flat:.2f}) 元/m3产水 × 产水率 {rec}")
    if ps.has("an_biogas_yield") and ps.has("an_ch4_content"):
        y, c = ps.get("an_biogas_yield"), ps.get("an_ch4_content")
        put("anaerobic", "ch4_Nm3_per_kgCOD", y * c, "[an_biogas_yield]×[an_ch4_content] " + ps.source("an_biogas_yield")[0],
            "B", f"沼气 {y} Nm3/kgCOD × 甲烷含量 {c}；IPCC 理论上限 0.35")
    return pd.DataFrame(rows)[["tech_id", "param", "value", "unit", "name_zh", "source", "quality", "note"]]


def main() -> Path:
    info = build_info()
    sites, annual = build_sites_annual()
    dts, prof, _ = build_profiles()
    tech = build_tech()
    case = Case(info, sites, annual, dts, prof, tech, name="demo_food_park_jiangsu",
                accounting=build_accounting(annual))
    out = ROOT / "data" / "cases" / "demo_food_park_jiangsu.xlsx"
    out.parent.mkdir(parents=True, exist_ok=True)
    case.to_excel(out)
    print(f"已生成 {out}")
    for m in case.validate():
        print("  ", m)
    return out


if __name__ == "__main__":
    main()
