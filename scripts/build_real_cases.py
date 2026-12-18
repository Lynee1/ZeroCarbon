"""生成以真实公开数据为锚点的案例：data/cases/real_*.xlsx

每个案例只把“公开资料里有的数”当锚点（总用电、已有光伏、燃料量等，质量按来源标 A/B），
没有的（分楼栋面积、分项用电、作息）按 scripts/build_facility_cases.py 里的假设补齐，质量一律标 C。
页面和 meta 里写明哪些是资料数、哪些是推算。

用法：python scripts/build_real_cases.py            # 全部
      python scripts/build_real_cases.py hangzhou   # 名字含 hangzhou 的
"""
from __future__ import annotations

import sys

import build_demo_case as base
import build_facility_cases as fc

DAYS_ZJ = [(d, n, k, s, "wd" if wd else "we", p) for (d, n, k, s, wd), p in zip(base.DAYTYPES, [
    [("summer_winter", 62 / 122), ("spring_autumn", 60 / 122)], [("summer_winter", 62 / 122), ("spring_autumn", 60 / 122)],
    [("summer_winter", 61 / 90), ("spring_autumn", 29 / 90)], [("summer_winter", 61 / 90), ("spring_autumn", 29 / 90)],
    [("spring_autumn", 1)], [("spring_autumn", 1)]])]

# ---------------------------------------------------------------- 杭州城北数字能源港
# 来源：杭州市“2026年度十大低碳应用场景”之一《上华区数字能源港低（零）碳园区示范场景》（政府公众号稿件，用户提供，原页面未取得 → B）
# 文中的数：园区 0.61 km²；分布式光伏 5.75 MW、年发绿电 572.7 万 kWh；可再生能源替代率 2% → 12.9%；
#   储能 8.6 MW/17.17 MWh；年碳排放降 3123 t，强度降 22.5%；数字能源大厦运行碳强度 −4.8 kgCO2/m²。
# 文中没有：总用电、建筑面积、分楼栋数据。总用电按“替代率 12.9% = 5727 MWh / 总用电”反推 = 44,390 MWh（C）。
# 注意：文中“年碳排放降 3123 t（降 22.5%）”折成改造前约 13,900 t，与上面的用电对不上（用电 44,390 MWh × 0.4974 ≈ 22,000 t），
#   说明两个数口径不同（可能只算部分楼栋，或替代率按总能耗算）。这里以替代率为准，减排口径差异写进 note，不当作锚点。
HANGZHOU = dict(
    name="real_hangzhou_digital_energy_port", prov="zhejiang", city="杭州", climate="夏热冬冷", ftype="工业园区", people=12000,
    src="杭州市“十大低碳应用场景”稿件（城北数字能源港）",
    anchors=dict(use=5727.0 / 0.129),
    water=dict(value=4.7, source="杭价资〔2014〕205号：市区工业供水 2.65（含水资源费 0.20）+ 工业污水处理费 2.05，合计 4.70（[water_tap_ind_hangzhou]，官方 PDF 原文，A）", quality="A", note="2014 年文件，没有查到后续调价，是否仍现行没有核实"),
    days=DAYS_ZJ,
    mode_f={"office": (1, .3, 0), "plant": (1, .85, 0), "conf": (1, .5, 0)},
    season_f={"office": (1.25, 0.95, .85), "plant": (1.08, 0.95, .97), "conf": (1.2, 1.0, .85)},
    units={
        "plant": ("plant", 6, "连续生产厂房", 300_000, 150_000, (-250, -120), None, 3000.0, 150_000, (0, 0), "租户"),
        "office": ("office", 3, "办公楼（含数字能源大厦）", 200_000, 40_000, (-60, 260), 17000.0, 2300.0, 120_000, (0, 0), "运营方"),
        "incub": ("office", 2, "数字能源孵化器", 90_000, 22_000, (260, 120), 6300.0, 150.0, 54_000, (0, 0), "运营方"),
        "public": ("conf", 1, "风雨长廊与公共空间", 10_000, 8_000, (120, -300), 300.0, 300.0, 6_000, (0, 0), "运营方"),
    },
    heat_kind="none",
    note="真实锚点：光伏 5.75 MW、年发绿电 572.7 万 kWh、替代率 12.9%（B，政府稿件）；总用电由替代率反推（C）；楼栋面积、分项用电为假设（C）。"
         "已建储能 8.6 MW/17.17 MWh 没有放进模型（模型还不支持“已有储能”），所以“现状”比实际园区偏保守。"
         "稿件里“年减排 3123 t（降 22.5%）”与上述用电对不上，口径不明，没有当锚点。",
)

# ---------------------------------------------------------------- 校园的共用骨架
CAMPUS_UNITS = [  # kind, 栋数, 名称, 面积占比, 屋顶占面积比, 相对用电强度, 用水占比, 用热占比（蒸汽, 低温热水）, 位置
    ("teach", 4, "教学楼 1–4 号", .25, .20, 60, .15, (0, 0), (-380, 220)), ("lab", 2, "实验楼 1–2 号", .10, .17, 90, .08, (0, 0), (-380, -120)),
    ("library", 1, "图书馆", .06, .25, 80, .03, (0, 0), (-20, 90)), ("dorm", 4, "宿舍 1–4 号", .35, .16, 28, .35, (0, .30), (360, 260)),
    ("canteen", 1, "食堂", .04, .50, 150, .20, (.62, 0), (110, -260)), ("gym", 1, "体育馆", .05, .55, 25, .06, (0, .08), (430, -150)),
]


def campus_units(floor: float, use: float, water: float, pv: dict, names=None, energy_share=0.02):
    """按面积占比和相对用电强度，把学校总用电、总用水分到各类楼；能源站取余量。pv: {kind: kWp}"""
    w = {k: floor * f * i for k, n, nm, f, r, i, wa, h, xy in CAMPUS_UNITS for f, i in [(f, i)]}
    left = use * (1 - energy_share)
    units = {}
    for kind, n, name, f, r, i, wa, h, xy in CAMPUS_UNITS:
        units[kind] = (kind, n, name, round(floor * f), round(floor * f * r), xy, round(left * w[kind] / sum(w.values()), 1), float(pv.get(kind, 0.0)),
                       round(water * wa), h, "运营方" if kind != "canteen" else "独立企业")
    units["energy"] = ("energy", 1, "能源站", round(floor * .02), round(floor * .01), (-30, -440), None, 0.0, round(water * .13), (0, 0), "运营方")
    return units


CAMPUS_MODE = fc.CAMPUS["mode_f"]
CAMPUS_SEASON = fc.CAMPUS["season_f"]


def campus_days(spring_autumn: str, summer: str, winter: str, vac_summer: str):
    """学期和假期日型；电价时段按月份大致折算（夏季假期 7–8 月，寒假 1–2 月）。"""
    return [("term_hot", "夏季学期日", 52, "summer", "term", [(spring_autumn, .55), (summer, .45)]), ("term_mild", "春秋学期日", 126, "trans", "term", [(spring_autumn, 1)]),
            ("term_cold", "冬季学期日", 28, "winter", "term", [(winter, .6), (spring_autumn, .4)]), ("we_term", "学期周末", 58, "trans", "we", [(spring_autumn, 1)]),
            ("vac_summer", "暑假", 62, "summer", "vac", [(vac_summer, 1)]), ("vac_winter", "寒假", 39, "winter", "vac", [(winter, .85), (spring_autumn, .15)])]


# ---------------------------------------------------------------- 安庆师范大学
# 来源：安庆师范大学“2023 年全年能耗公示”（高校官网，A）。全校年用电 24,015.48 MWh、天然气 161,595 m³、汽油 1.34 万 L、柴油 1.14 万 L、
# 用水 121.7 万 t、综合能耗 3,211.08 tce、光伏发电量 130.0 MWh（装机没公示）。页面没给面积和人数，按页面指标反推约 75.7 万 m²、2.29 万人（C）。
# 学校的综合能耗 3,211.08 tce 是当量值，平台的标煤口径不同，不当锚点。
ANQING = dict(
    name="real_anqing_normal_university", prov="anhui", city="安庆", climate="夏热冬冷", ftype="校园", people=22900,
    src="安庆师范大学 2023 年全年能耗公示",
    anchors=dict(use=24015.48),                       # 学校的 3,211.08 tce 是当量值（每度电 0.1229 kgce），平台按 910 号文用等价值，口径不同，不当锚点
    fuel=dict(gas_Nm3=161_595),
    water=dict(value=2.78, source="安发改价费〔2025〕219号（安庆师范大学通知转述，[water_total_nonres_anqing]）；未明是否含污水处理费", quality="B", note=""),
    days=campus_days("spring_autumn", "summer", "winter", "summer"),
    mode_f=CAMPUS_MODE, season_f=CAMPUS_SEASON,
    units=campus_units(757_000, 24015.48, 1_217_393, {"teach": 125.0}),
    heat_split={"canteen": 0.62, "dorm": 0.30, "gym": 0.08}, heat_kind="gas",
    note="真实锚点（A）：2023 年全校用电、天然气、用水、综合能耗（学校官网公示）。面积和人数由公示页的单位指标反推（C）；已有光伏只公示了发电量 130 MWh，装机按 125 kWp 折算（C）；"
         "汽油、柴油合计约 60 t CO2，未计入核算。分楼栋面积、用电拆分是假设（C）。",
)

# ---------------------------------------------------------------- 营口理工学院
# 来源：《以科技为先导 努力建设节约型校园》（节约型公共机构示范案例，A）：2021 年用电 2,847.458 MWh、用水 301,714 m³、汽油 2,188 L、
# 综合能耗 3,536.56 tce、建筑面积 298,900 m²、本科生 6,928 人 + 教职工 971 人、屋顶光伏 3 MW（2012 年起，约 4 万 m²，年发电约 360 万 kWh）。
# 文内同一处另说“年均用电约 254 万 kWh”，与 2021 年 284.7 万 kWh 不一致，这里取 2021 年的明确数字。没有给燃气和热力：
# 综合能耗（当量值）扣掉电和汽油后剩下的约 3,184 tce，按外购供暖热力处理（辽宁集中供暖，C）。
from parkopt.zerocarbon import params as _zc  # noqa: E402

_P = _zc()
# 学校的综合能耗按当量值折标（电 0.1229 kgce/kWh，用安庆师范的公示数验证过：24,015 MWh × 0.1229 + 燃气 215 + 油 45 = 3,211 tce）。
# 先扣掉电和汽油（2,188 L ≈ 2.4 tce），剩下的当作外购供暖热力，再按 GJ 折算。
_HEAT_GJ = (3536.56 - 2847.458 * 0.1229 - 2.4) * _P["tce_gj"]
YINGKOU = dict(
    name="real_yingkou_institute_of_technology", prov="liaoning", city="营口", climate="严寒", ftype="校园", people=7899,
    src="《以科技为先导 努力建设节约型校园》（营口理工学院）",
    anchors=dict(use=2847.458),                       # 3,536.56 tce 是当量值，口径不同，不当锚点
    fuel=dict(heat_GJ=_HEAT_GJ),
    water=dict(value=4.4, source="污水处理费 1.4（营发改收费〔2015〕552号，A）+ 自来水 3.0（估计）；[water_total_nonres_yingkou]", quality="C", note="自来水价没有查到"),
    days=campus_days("liaoning:other".split(":")[1], "summer_winter", "summer_winter", "summer_winter"),
    mode_f=CAMPUS_MODE, season_f=CAMPUS_SEASON,
    units=campus_units(298_900, 2847.458, 301_714, {"teach": 1500.0, "dorm": 1500.0}),
    heat_split={}, heat_kind="district",
    note="真实锚点（A）：2021 年用电、用水、综合能耗、建筑面积、人数、屋顶光伏 3 MW 和年发电量（节约型公共机构示范案例）。供暖热力由综合能耗（当量值）扣掉电和汽油后得到（C）；平台的标煤按 910 号文等价值核算，总标煤与学校公布的 3,536.56 tce 口径不同，不能直接比；"
         "光伏建于 2012 年，可能是全额上网，是否自用没有说明，需要向学校确认；文内另一处年用电 254 万 kWh 与 284.7 万 kWh 不一致，取 2021 年的明确数。分楼栋拆分是假设（C）。",
)

# ---------------------------------------------------------------- 金风科技亦庄智慧园区
# 来源：环球网等媒体报道（B）：年用电约 1,500 万 kWh、建筑面积 9 万 m²、排放 11,937 t（口径是扣除可再生电力后的剩余排放，并购买 CCER 抵消，不当锚点）；
# 就近风电、地源热泵、水蓄冷、光伏温室 65 kW。风机装机没给。供暖制冷靠地源热泵，所以不设燃气和外购热力。
JINFENG = dict(
    name="real_goldwind_yizhuang_park", prov="beijing", city="北京", climate="寒冷", ftype="工业园区", people=2500,
    src="金风科技亦庄智慧园区媒体报道",
    anchors=dict(use=15000.0),
    days=fc.GOV["days"],
    mode_f={"office": (1, .3, 0), "plant": (1, .8, 0)},
    season_f={"office": (1.25, 0.95, .85), "plant": (1.1, 1.0, .95)},
    units={
        "office": ("office", 3, "办公与研发楼", 60_000, 12_000, (-120, 200), 7000.0, 65.0, 36_000, (0, 0), "运营方"),
        "plant": ("plant", 2, "试验与制造厂房", 30_000, 18_000, (200, -80), None, 0.0, 30_000, (0, 0), "运营方"),
    },
    heat_kind="none",
    note="真实锚点（B，媒体报道）：年用电约 1,500 万 kWh、建筑面积 9 万 m²、光伏温室 65 kW。人数、分楼栋用电和用水是假设（C）。"
         "园区的就近风电装机没有公开，没有放进模型；报道的 11,937 t 是扣除可再生电力后的剩余排放，不能当位置法锚点。",
)

# ---------------------------------------------------------------- 青岛大学附属医院
# 来源：《智慧控制，绿色管理，助推医院能效提升》（医路绿航·绿色设施及环境案例精选，健康界，A）：合同能源管理改造前（2020 年）全院年用电 75,014.897 MWh、
# 天然气 1,469,293 m³、集中供暖 64,317 GJ、用水 1,162,963 m³、总能耗 17,793.77 tce；西海岸院区门诊楼顶光伏约 0.5 MW（可用面积约 1.2 万 m²，改造内容，基准年尚无）。
# 文中蒸汽一项写成 1,469,293 GJ，与天然气用量数字相同，且和折标煤对不上，判断为笔误；这里用折标煤倒推：
#   总 17,793.77 tce − 电 75,014.897 MWh × 0.1229（当量值）− 天然气 1,469,293 m³ × 1.33 tce/万 m³ − 集中供暖 64,317 GJ × 0.03412 ≈ 4,330 tce，与文中写的蒸汽折标煤 4,327 t 吻合（误差 0.1%）。
# 所以蒸汽按 4,327 tce 折 126,813 GJ（C，折算而来），和集中供暖合计作外购热力，只进零碳核算，不进优化。
# 没有给的：建筑面积、床位、人数、分楼栋用电。面积按住院和门诊的典型用电强度假设（C）。山东电价见参考库（代理购电用户）。
_STEAM_GJ = 4327 * _P["tce_gj"]
QINGDAO = dict(
    name="real_qingdao_university_hospital", prov="shandong", city="青岛", climate="寒冷", ftype="医院", people=12000,
    src="《智慧控制，绿色管理，助推医院能效提升》（青岛大学附属医院，医路绿航案例集）",
    anchors=dict(use=75014.897),
    fuel=dict(gas_Nm3=1_469_293, heat_GJ=64_317 + _STEAM_GJ, heat_quality="C",
              heat_source="集中供暖 64,317 GJ（资料给出，A）+ 蒸汽 4,327 tce 折 GJ（资料原文写成 1,469,293 GJ 疑为笔误，按折标煤倒推，C）；因子 0.11 tCO2/GJ（国家核算方法缺省值）"),
    water=dict(value=4.0, source="青岛非居民水价没有查到，按 4.0 元/m³ 估计（含污水处理费）", quality="C", note="待查青岛市非居民水价和污水处理费文件"),
    days=[(d, n, k, s, "wd" if wd else "we", p) for (d, n, k, s, wd), p in zip(base.DAYTYPES, [
        [("jul_aug", 62 / 122), ("mar_jun", 60 / 122)], [("jul_aug", 62 / 122), ("mar_jun", 60 / 122)], [("dec_feb", 1)], [("dec_feb", 1)],
        [("sep_nov", .5), ("mar_jun", .5)], [("sep_nov", .5), ("mar_jun", .5)]])],
    mode_f={"ward": (1, .9, 0), "clinic": (1, .35, 0), "energy": (1, .95, 0)},
    season_f={"ward": (1.15, 1.05, .95), "clinic": (1.2, 1.0, .9), "energy": (1.3, 1.1, .8)},
    units={
        "ward": ("ward", 6, "住院楼与医技楼", 380_000, 40_000, (-200, 120), 47_000.0, 0.0, 700_000, (.30, .40), "运营方"),
        "clinic": ("clinic", 2, "门诊楼（含西海岸院区）", 160_000, 12_000, (200, 160), 19_000.0, 0.0, 280_000, (.10, .10), "运营方"),
        "energy": ("energy", 1, "能源站（冷站、锅炉房）", 8_000, 6_000, (0, -300), None, 0.0, 182_963, (.10, 0), "运营方"),
    },
    heat_split={}, heat_kind="mixed",
    note="真实锚点（A）：改造前（2020 年）全院用电、天然气、集中供暖、用水、总能耗（健康界案例集）；蒸汽按折标煤倒推（C，原文写成 1,469,293 GJ 疑为笔误）。"
         "建筑面积 54 万 m²、分楼栋用电和用水、人数是假设（C）：用电强度约 139 kWh/m²，三级医院常见范围内。门诊楼顶光伏约 0.5 MW 是改造内容，基准年没有，由模型自己选址和定容。"
         "外购热力只进零碳核算，不进优化；文内同时给了两个减碳量（5,051 t 与 6,463 t，口径不同），都没当锚点。",
)

CASES = {"hangzhou": HANGZHOU, "anqing": ANQING, "yingkou": YINGKOU, "goldwind": JINFENG, "qingdao": QINGDAO}

if __name__ == "__main__":
    want = sys.argv[1:]
    for k, cfg in CASES.items():
        if not want or any(w in k or w in cfg["name"] for w in want):
            fc.build(cfg)
