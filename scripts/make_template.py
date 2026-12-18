"""生成真实园区的数据填报模板：data/templates/园区数据填报模板.xlsx

做法：以示范案例为底，保留价格、排放因子、技术卡片、典型日和光伏/电价曲线（都有公开来源），
清空企业的 sites / annual 数据，并加一张"填报说明"。填好后放到 data/private/ 下，界面里即可选择。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from parkopt.case import SHEETS, Case  # noqa: E402
from parkopt.zerocarbon import COLUMNS, items  # noqa: E402

GUIDE = [
    ("总则", "每张表的 source 写数据来源（如：2025 年电费单、水表月报），quality 写 A（实测/官方）、B（可靠二手）或 C（估算）。"),
    ("sites", "每家企业一行，type=enterprise；污水厂一行，type=wwtp。x_m / y_m 为厂区中心坐标（米，任意原点），用于估算管线长度。"),
    ("sites", "roof_area_m2：可装光伏的屋顶面积；boiler_eff：现有燃气锅炉效率（0–1）。"),
    ("sites", "control：谁控制这家的用能，填 运营方 / 租户 / 独立企业 / 未确认。独立企业指自有厂房、不向园区租房的企业。"),
    ("sites", "transformer_kVA：变压器总容量；power_factor：电费单上的月平均功率因数。两项都用于电费优化，不填则按假设值计算。"),
    ("sites", "pv_existing_kWp：已经装好的光伏，kWp。不再计投资，并占用一部分屋顶。此时 elec_MWh 要填总用电（购电 + 光伏自用）。"),
    ("sites", "flex：填 ev 表示充电站（可按到离场时间调整充电），填 cold 表示冷库（可提前制冷）；其余留空。充电功率、冷库参数写在 tech 表的 ev、cold 行，车辆在站时段写在 profiles 表的 ev_avail。"),
    ("sites", "kind：建筑类型，界面按它画外形（warehouse 仓库、cold 冷库、sorting 分拣、charging 充电站、office 办公、tower 写字楼、teach 教学楼、lab 实验楼、library 图书馆、dorm 宿舍、canteen 食堂、gym 体育馆、energy 能源站、hotel 酒店、retail 商业、conf 会议中心、heat 换热站，工厂留空）；n_buildings：这一项包含几栋楼。"),
    ("meta", "设施信息：facility_type 填 工厂与园区 / 校园 / 政府机关（决定首页放在哪个标签）；city、climate、people、floor_area_m2 用来算人均和单位面积指标；anchor_ 开头的是你手里的年度总量（用电、折标煤、排放），数据检查会拿它核对模型。"),
    ("annual", "全年量。elec_MWh 用电；steam_GJ 蒸汽用热；lt_heat_GJ 低于 100°C 的热水用热；lt_supply_T_C 热水供水温度。"),
    ("annual", "用水按用途分三档：water_P_m3 产品/工艺水（只能用自来水）；water_U_m3 公用水（锅炉补水、CIP，可用再生水）；water_L_m3 低品质用水（冷却补水、冲洗、绿化，可用其他企业的清净排水）。"),
    ("annual", "ww_m3 排入园区污水厂的水量；ww_cod_mgL 平均 COD；clean_effluent_m3 其中较干净可回用的部分（冷却排污、末道漂洗、冷凝水）。"),
    ("annual", "waste_heat_GJ 可回收余热（冷凝器、空压机、麦汁蒸汽等）；waste_heat_T_C 余热温度。"),
    ("profiles", "企业的逐时形状系数（相对值即可），carrier 取 elec / steam / lt_heat / water / waste_heat；没有就删掉该企业的行，模型按平直曲线处理。"),
    ("profiles", "有全年逐时（8760 h）计量数据时，用 parkopt.typical_days.cluster_days 自动生成 daytypes 和 profiles。"),
    ("info / tech", "已按江苏公开资料预填。园区不在江苏时，按 data/reference 里对应省份的值替换电价、电网因子、水价、气价。"),
    ("info", "fin_ 开头的是财税和贷款参数，供“投资收益测算”用。贷款利率和期限按银行报价填，所得税税率按企业实际填。"),
    ("accounting", "模型之外的排放源和指标，用于零碳园区核算。status 填：已填 / 不适用 / 待填。co2_t 为二氧化碳（吨），co2e_t 为折合二氧化碳当量（吨），tce 为折标煤（吨），rate_pct 只给固废填综合利用率。"),
    ("最少需要", "每家企业：12 个月电费单、燃气账单、水费单、排水量与 COD 监测、主要产品产量；污水厂：进出水量和水质、电耗、污泥量。"),
]


def main() -> Path:
    demo = ROOT / "data" / "cases" / "demo_food_park_jiangsu.xlsx"
    case = Case.from_excel(demo)
    sites = pd.DataFrame(columns=SHEETS["sites"] + ["control", "transformer_kVA", "power_factor", "pv_existing_kWp", "flex", "kind", "n_buildings"])
    annual = pd.DataFrame(columns=SHEETS["annual"])
    prof = case.profiles[case.profiles["site_id"] == "_park"]
    out = ROOT / "data" / "templates" / "园区数据填报模板.xlsx"
    out.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(out, engine="openpyxl") as w:
        pd.DataFrame(GUIDE, columns=["表", "说明"]).to_excel(w, sheet_name="填报说明", index=False)
        case.info_df.to_excel(w, sheet_name="info", index=False)
        sites.to_excel(w, sheet_name="sites", index=False)
        annual.to_excel(w, sheet_name="annual", index=False)
        case.daytypes.to_excel(w, sheet_name="daytypes", index=False)
        prof.to_excel(w, sheet_name="profiles", index=False)
        case.tech_df.to_excel(w, sheet_name="tech", index=False)
        it = items()
        it = it[~it["item_id"].isin(["gas", "grid", "green", "pv", "biogas", "ch4", "waste_heat", "water_loop", "export"])]
        acc = it[["item_id"]].assign(status="待填").reindex(columns=COLUMNS)
        acc["note"] = (it["name_zh"] + "；" + it["method"] + "；需要：" + it["data_needed"]).values
        acc.to_excel(w, sheet_name="accounting", index=False)
        pd.DataFrame({"key": ["facility_type", "city", "climate", "people", "floor_area_m2", "anchor_use_MWh", "anchor_tce", "anchor_co2e_t", "note"],
                      "value": ["工厂与园区", "", "", "", "", "", "", "", ""]}).to_excel(w, sheet_name="meta", index=False)
    print(f"已生成 {out}")
    return out


if __name__ == "__main__":
    main()
