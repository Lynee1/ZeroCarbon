"""生成“情景模拟”案例：data/cases/scenario_*.xlsx

这几类设施（商场、酒店、数据中心、港口）没有查到可以直接用的单体实测数据，
就按公开的经验值、行业报告和相近案例，在合理范围内设一个典型设施。
**这不是真实对象**：规模、用电量、分楼栋拆分都是假设（C）。公开资料只用来约束数量级，写在 note 里。
用法：python scripts/build_scenario_cases.py [名字片段]
"""
from __future__ import annotations

import sys

import build_demo_case as base
import build_facility_cases as fc
from build_real_cases import DAYS_ZJ

ps = base.ps


def days(pats: list[list]) -> list:
    """六个典型日（夏工作日、夏休息日、冬工作日、冬休息日、过渡季工作日、过渡季休息日）各自的电价时段组合。"""
    return [(d, n, k, s, "wd" if wd else "we", p) for (d, n, k, s, wd), p in zip(base.DAYTYPES, pats)]


def water(pid: str, note: str, q_hint: str | None = None) -> dict:
    src, q = ps.source(pid)
    return dict(value=ps.get(pid), source=f"[{pid}] {src}", quality=q_hint or q, note=note)


# 公开资料（只用来约束数量级，不当锚点），详见 data/sources 登记与 docs/09：
#  · 领展香港 4 个商场 2025/26 年度公共区域用电强度 0.055–0.10 MWh/m²（A，只含公共区域，不含租户）
#  · 香港机电工程署能源使用指数：酒店 1,793 MJ/m²、商业综合体公共区域 2,983 MJ/m²（总能耗，抽样，C）
#  · 万国数据 2023 年平均 PUE 1.28（C）；上海新建算力设施 PUE ≤1.2、国家新建大型数据中心 ≤1.25（A/B）
#  · 中远海运港口 2023 年单位能耗 0.070 GJ/TEU（含全部能源，C）；NREL 全电动设备 岸桥 6.5–12 kWh/TEU（美国模型估算，C）
GZ_DAYS = days([[("jul_sep_sharp", .5), ("", .5)]] * 2 + [[("", 1)]] * 4)
SC_DAYS = days([[("jul_aug", 62 / 122), ("spring_autumn", 60 / 122)]] * 2 + [[("winter", 1)]] * 2 + [[("spring_autumn", 1)]] * 2)
JS_DAYS = days([[("jul_aug", 62 / 122), ("spring_autumn", 60 / 122)]] * 2 + [[("dec_jan", 61 / 90), ("spring_autumn", 29 / 90)]] * 2 + [[("spring_autumn", 1)]] * 2)
ZJ_DAYS = DAYS_ZJ

MALL = dict(
    name="scenario_mall_guangzhou", prov="guangdong", city="广州", climate="夏热冬暖", ftype="商业综合体", people=9000, scenario=True,
    src="情景假设：典型大型购物中心（广州）", anchors=dict(use=21600.0),
    water=water("water_tap_ind_guangzhou", "只有供水价，污水处理费没有计入，水费偏低"),
    days=GZ_DAYS,
    mode_f={"retail": (1, 1.2, 0), "canteen": (1, 1.3, 0), "conf": (1, 1.5, 0), "energy": (1, 1.05, 0)},
    season_f={"retail": (1.35, 0.8, .95), "canteen": (1.2, .95, 1.0), "conf": (1.35, .8, .95), "energy": (1.6, .5, .9)},
    units={
        "retail": ("retail", 1, "租户店铺", 60_000, 25_000, (-250, 120), 10_200.0, 0.0, 70_000, (0, 0), "租户"),
        "common": ("retail", 1, "公共区域与中庭", 35_000, 5_000, (0, 180), 4_900.0, 0.0, 60_000, (0, 0), "运营方"),
        "canteen": ("canteen", 1, "餐饮美食街", 15_000, 3_000, (220, 80), 3_600.0, 0.0, 110_000, (.60, .40), "租户"),
        "conf": ("conf", 1, "影院与娱乐", 10_000, 2_000, (260, -140), 1_100.0, 0.0, 20_000, (0, 0), "租户"),
        "energy": ("energy", 1, "冷站与变配电", 3_000, 2_000, (-30, -300), None, 0.0, 30_000, (0, 0), "运营方"),
    },
    fuel=dict(gas_Nm3=300_000), heat_split={}, heat_kind="gas",
    note="情景模拟（C），不是真实对象：广州一座建筑面积约 12 万 m² 的购物中心。总用电 21,600 MWh（约 180 kWh/m²，大型商场常见范围）、分业态用电与用水、燃气 30 万 m³（餐饮用）都是假设。"
         "公开资料只用来约束量级：领展香港商场公共区域用电强度 0.055–0.10 MWh/m²（A，只含公共区域，不含租户）。租户店铺和餐饮的控制权设为租户，用来演示运营方与租户的碳排放边界。",
)

HOTEL = dict(
    name="scenario_hotel_chengdu", prov="sichuan", city="成都", climate="夏热冬冷", ftype="酒店", people=2500, scenario=True,
    src="情景假设：典型五星级酒店（成都，600 间客房）", anchors=dict(use=11_520.0),
    water=water("water_total_nonres_chengdu", "来源是网页问答，没有找到政府文件，可信度保守取 C", "C"),
    days=SC_DAYS,
    mode_f={"hotel": (1, 1.1, 0), "conf": (1, .6, 0), "canteen": (1, 1.15, 0), "energy": (1, 1.05, 0)},
    season_f={"hotel": (1.2, 1.1, .9), "conf": (1.25, 1.0, .9), "canteen": (1.1, 1.0, .95), "energy": (1.4, 1.2, .7)},
    units={
        "hotel": ("hotel", 1, "客房楼", 50_000, 6_000, (-120, 160), 7_000.0, 0.0, 105_000, (.15, .55), "运营方"),
        "conf": ("conf", 1, "宴会与会议", 12_000, 4_000, (180, 120), 1_400.0, 0.0, 15_000, (0, 0), "运营方"),
        "canteen": ("canteen", 1, "餐饮与厨房", 6_000, 1_500, (120, -120), 1_800.0, 0.0, 40_000, (.25, .05), "运营方"),
        "energy": ("energy", 1, "能源站（冷站、热水）", 4_000, 2_000, (-80, -240), None, 0.0, 12_000, (0, 0), "运营方"),
    },
    fuel=dict(gas_Nm3=720_000), heat_split={}, heat_kind="gas",
    note="情景模拟（C），不是真实对象：成都一家五星级酒店，约 600 间客房、建筑面积 7.2 万 m²。总用电 11,520 MWh（160 kWh/m²）、燃气 72 万 m³（热水、洗衣、厨房）、"
         "用水 17.2 万 m³ 和分楼栋拆分都是假设。公开资料只用来约束量级：香港机电工程署酒店能源使用指数 1,793 MJ/m²（总能耗，抽样，C）。没有读到任何单体酒店的实测用电量。",
)

DC = dict(
    name="scenario_datacenter_nanjing", prov="jiangsu", city="南京", climate="夏热冬冷", ftype="数据中心", people=300, scenario=True,
    src="情景假设：典型 3000 机架数据中心（南京）", anchors=dict(use=133_300.0),
    water=water("water_tap_ind_nanjing", "冷却塔补水是用水大户；价格来自南京市发改委问答，是否含污水处理费未核实"),
    days=JS_DAYS,
    mode_f={"dc": (1, 1, 0), "dccool": (1, 1, 0), "office": (1, .3, 0)},
    season_f={"dc": (1.0, 1.0, 1.0), "dccool": (1.35, .65, 1.0), "office": (1.2, 1.0, .9)},
    units={
        "dc": ("dc", 3, "机房楼（IT 与 UPS）", 30_000, 18_000, (-100, 100), 102_500.0, 0.0, 15_000, (0, 0), "运营方"),
        "cool": ("dccool", 1, "制冷站与配电", 8_000, 5_000, (160, -60), None, 0.0, 170_000, (0, 0), "运营方"),
        "office": ("office", 1, "运维办公", 3_000, 1_000, (-200, -120), 400.0, 0.0, 5_000, (0, 0), "运营方"),
    },
    water_split={"cool": (.30, .45, .25)},
    heat_split={}, heat_kind="none",
    note="情景模拟（C），不是真实对象：南京一座约 3000 机架的数据中心。IT 平均负荷 11.7 MW（3000 机架 × 6 kW × 65% 负载率），PUE 1.30，总用电 133,300 MWh，全部是假设。"
         "冷却塔补水设为可用部分再生水（30% 只能用自来水）。公开资料只用来约束量级：万国数据 2023 年平均 PUE 1.28（C）、国家规定新建大型数据中心 PUE ≤1.25（A）。"
         "没有查到带用电量的单体数据中心。机房余热没有放进模型（园区内没有用热对象）。",
)

PORT = dict(
    name="scenario_container_port_ningbo", prov="zhejiang", city="宁波", climate="夏热冬冷", ftype="港口", people=1800, scenario=True,
    src="情景假设：典型 200 万 TEU 集装箱码头（宁波）", anchors=dict(use=27_000.0),
    water=water("water_tap_ind_ningbo", "2016 年文件，没有查到后续调价"),
    days=ZJ_DAYS,
    mode_f={"port": (1, .95, 0), "reefer": (1, 1, 0), "plant": (1, .85, 0), "office": (1, .3, 0), "energy": (1, 1, 0)},
    season_f={"port": (1.03, .97, 1.0), "reefer": (1.3, .8, 1.0), "plant": (1.15, .9, .95), "office": (1.25, .95, .85), "energy": (1.1, 1.0, 1.0)},
    units={
        "port": ("port", 1, "岸桥、场桥和装卸设备", 40_000, 20_000, (-300, 80), 15_000.0, 0.0, 30_000, (0, 0), "运营方"),
        "reefer": ("reefer", 1, "冷藏箱堆场", 20_000, 0, (-60, 200), 5_500.0, 0.0, 5_000, (0, 0), "租户"),
        "cfs": ("plant", 2, "集装箱货运站与仓库", 120_000, 100_000, (260, 120), 3_000.0, 0.0, 15_000, (0, 0), "租户"),
        "office": ("office", 1, "办公与生活区", 15_000, 6_000, (-200, -220), 1_200.0, 0.0, 70_000, (0, 0), "运营方"),
        "energy": ("energy", 1, "变电站与机修", 6_000, 4_000, (60, -280), None, 0.0, 30_000, (0, 0), "运营方"),
    },
    oil_mobile_GJ=42_000.0, heat_split={}, heat_kind="none",
    note="情景模拟（C），不是真实对象：宁波一座年吞吐约 200 万 TEU 的集装箱码头。总能耗按中远海运港口 2023 年披露的 0.070 GJ/TEU 估 14 万 GJ（C，摘要）；"
         "其中电力 27,000 MWh（约 70%）、柴油 4.2 万 GJ（场内拖车、轮胎吊，只进核算，不进优化）是假设。分设施用电、冷藏箱数量、光伏可用屋顶（货运站屋顶 10 万 m²）都是假设。"
         "德国 HHLA、Eurogate 披露了电力和排放，但没有吞吐量，无法折算每 TEU 强度，仅作数量级参考。",
)

CASES = {"mall": MALL, "hotel": HOTEL, "datacenter": DC, "port": PORT}

if __name__ == "__main__":
    want = sys.argv[1:]
    for k, cfg in CASES.items():
        if not want or any(w in k or w in cfg["name"] for w in want):
            fc.build(cfg)
