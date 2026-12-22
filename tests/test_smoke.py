"""冒烟测试：python -m pytest -q"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from parkopt import Case, SCENARIOS, run, status_quo  # noqa: E402
from parkopt.allocation import shapley  # noqa: E402
from parkopt.finance import FinanceInputs, crf, emc_breakeven, evaluate, irr, npv, payback  # noqa: E402
from parkopt.sensitivity import FACTORS, scaled, tornado  # noqa: E402
from parkopt.mv import fit_baseline, synthetic_monthly  # noqa: E402

DEMO = ROOT / "data" / "cases" / "demo_food_park_jiangsu.xlsx"


@pytest.fixture(scope="module")
def case():
    return Case.from_excel(DEMO)


def test_case_valid(case):
    errors = [m for m in case.validate() if "可信度" not in m]
    assert errors == []


def test_hourly_sums_to_annual(case):
    s = case.enterprises[0]
    h = case.hourly(s, "elec_MWh")
    total = sum(case.days(d) * v for (d, _), v in h.items()) / 1000
    assert total == pytest.approx(case.annual_val(s, "elec_MWh"), rel=1e-9)


def test_baseline_matches_accounting(case):
    """S0（不投资）的模型排放应与现状核算一致。"""
    r = run(case, opt=SCENARIOS["S0 现状（不投资）"])
    assert r["ok"]
    sq = status_quo(case)
    assert r["emis"] == pytest.approx(sq["合计 tCO2"].sum(), rel=1e-6)
    assert r["water"] == pytest.approx(sq["取水 万m3"].sum() * 1e4, rel=1e-6)


def test_investment_not_worse(case):
    r0 = run(case, opt=SCENARIOS["S0 现状（不投资）"])
    r3 = run(case, opt=SCENARIOS["S3 全部（+厌氧沼气与蒸汽管网）"])
    assert r3["cost"] <= r0["cost"] + 1


def test_shapley_efficiency():
    v = {frozenset(): 0, frozenset("a"): 0, frozenset("b"): 0, frozenset("ab"): 10}
    phi = shapley(["a", "b"], v)
    assert phi["a"] == pytest.approx(5) and phi["b"] == pytest.approx(5)


@pytest.fixture(scope="module")
def two(case):
    names = list(SCENARIOS)
    return run(case, opt=SCENARIOS[names[0]]), run(case, opt=SCENARIOS[names[-1]])


def test_zero_carbon_official_account(case, two):
    """现状：外购电按 0.8325、燃气按实际因子，手算应与模块一致。"""
    from parkopt.zerocarbon import account
    r, a = two[0], account(case, two[0])
    mwh = r["ledger"]["购电 MWh"].sum() + r["park"]["污水厂用电 MWh"]
    gas = r["ledger"]["天然气 万Nm3"].sum() * 21.6502                       # 参考库 ef_ng_co2，tCO2/万Nm3
    diesel = 120 * 3.0959
    assert a["co2"] == pytest.approx(mwh * 0.8325 + gas + diesel, rel=1e-3)
    assert a["tce"] == pytest.approx(mwh * 0.3054 + gas / 0.05561 / 29.3076 + 120 * 42.652 / 29.3076, rel=2e-3)
    assert account(case, r, green_mwh=1e12)["co2"] == pytest.approx(gas + diesel, rel=1e-3)      # 全部绿电时只剩燃料


def test_zero_carbon_roadmap(case, two):
    from parkopt.zerocarbon import roadmap
    r = roadmap(case, *two)
    x = r["table"]["单位能耗碳排放"].tolist()
    assert x == sorted(x, reverse=True) and r["reached"] and x[-1] == pytest.approx(0.2, abs=1e-6)
    assert 0 < r["share"] < 1


def test_surplus_balance_and_policy(case):
    """光伏去向要能对上发电量；可选的办法越多，成本不会更高；共享方案遵守上网上限。"""
    from parkopt.surplus import BOTH, CURTAIL, EXPORT, SHARE, STORE, compare
    d = compare(case, (2.0,)).set_index("处理方式")
    parts = d[["当时自用 MWh", "存入储能 MWh", "园区共享 MWh", "上网 MWh", "弃电 MWh"]].sum(axis=1)
    assert parts.to_numpy() == pytest.approx(d["发电 MWh"].to_numpy(), rel=1e-6)
    c, tol = d["年成本 万元"], 1.003                 # 求解精度 0.1%
    assert c[BOTH] <= min(c[EXPORT], c[STORE]) * tol and max(c[EXPORT], c[STORE]) <= c[CURTAIL] * tol
    assert d.loc[CURTAIL, "上网 MWh"] == pytest.approx(0, abs=1e-6) and d.loc[STORE, "上网 MWh"] == pytest.approx(0, abs=1e-6)
    assert d.loc[SHARE, "上网占发电 %"] <= 20.01 and d.loc[SHARE, "园区共享 MWh"] > 0


def test_surplus_off_by_default(case, two):
    assert two[1]["pv_flow"]["园区共享"] == 0 and two[0]["pv_flow"]["发电"] == 0


def test_boundaries_conserve(case, two):
    """三套边界合计必须相等；没填控制方时归入未确认，不能猜。"""
    from dataclasses import replace as rep
    from parkopt.boundaries import boundaries
    for r in two:
        b = boundaries(case, r)
        assert max(abs(b[k]) for k in ("gap_operator", "gap_enterprise", "gap_model")) < 0.5
        assert b["operator"]["控制权未确认"] == 0 and b["operator"]["独立企业，不归运营方"] > 0
    b = boundaries(rep(case, sites=case.sites.drop(columns="control"), _cache={}), two[0])
    assert b["operator"]["范围 3 第 13 类（租户）"] == 0 and b["operator"]["控制权未确认"] > 0 and abs(b["gap_operator"]) < 0.5


def test_power_factor_table():
    """逐点对照（83）水电财字第 215 号表一。"""
    from parkopt.power import pf_adjust
    for pf, pct in [(1.0, -0.75), (0.95, -0.75), (0.94, -0.6), (0.91, -0.15), (0.90, 0), (0.89, 0.5), (0.80, 5), (0.70, 10), (0.69, 11), (0.65, 15), (0.64, 17)]:
        assert pf_adjust(pf) * 100 == pytest.approx(pct), pf


def test_bill_optimization(case, two):
    """错峰不改变总用电；基本电费等于两种方式里允许的较小者；可选办法越多成本不会更高。"""
    from parkopt.power import optimize_bill
    o = optimize_bill(case, 0.1)
    res, t = o["results"], o["table"].set_index("方案")["年总成本 万元"]
    assert res["只错峰"]["use_MWh"] == pytest.approx(res["现状"]["use_MWh"], rel=1e-6) and res["只错峰"]["shifted_MWh"] > 0
    d = res["只错峰"]["dispatch"].groupby(["site", "day_type"])[["移入", "移出"]].sum()
    assert d["移入"].to_numpy() == pytest.approx(d["移出"].to_numpy(), abs=1e-3)
    tol = 1.002
    assert t.iloc[2] <= t.iloc[1] * tol <= t.iloc[0] * tol ** 2 and t.iloc[4] <= min(t.iloc[2], t.iloc[3]) * tol
    for b in o["bills"].values():
        chosen = b["若按容量 万元"].where(b["计费方式"] == "按变压器容量", b["若按最高功率 万元"])
        assert b["基本电费 万元"].to_numpy() == pytest.approx(chosen.to_numpy(), rel=1e-4)


def test_green_mix(case):
    from parkopt.power import green_mix
    d = green_mix(case, (0.5, 0.9), pv_extra=0.5).set_index("绿电目标")
    assert (d["结果"] == "可行").all() and d.at["90%", "绿电占比 %"] >= 89.99 and (d["直供占比 %"].iloc[1:] >= 49.99).all()
    assert d.at["90%", "年总成本 万元"] >= d.at["不设目标", "年总成本 万元"] * 0.998
    assert green_mix(case, (0.9,), pv_extra=0.0)["结果"].tolist() == ["可行", "做不到"]      # 只有屋顶时直供到不了 50%


def test_accounting_sheet_optional(case, two):
    """旧案例没有 accounting 表时照样能算，未填的项目显示为待填。"""
    from dataclasses import replace
    from parkopt.zerocarbon import account
    a = account(replace(case, accounting=None), two[0])
    assert "柴油汽油（叉车、厂内运输、应急发电）" in a["pending"] and a["official_done"] < a["official_total"]


def test_screen_is_self_contained(case, two):
    sys.path.insert(0, str(ROOT / "app"))
    from screen import build
    html = build(case, *two, "</script>测试", True)
    assert "__DATA__" not in html and "http" not in html.lower().replace("<!doctype html>", "") and "</script>测试" not in html


def test_every_parameter_is_traced():
    """参考库每条参数都要有溯源记录，而且数值一致；A 级必须有原文或计算依据。"""
    t = pd.read_csv(ROOT / "data" / "sources" / "trace.csv", encoding="utf-8-sig").set_index("param_id")
    for f in (ROOT / "data" / "reference").glob("*.csv"):
        d = pd.read_csv(f, encoding="utf-8-sig")
        if "param_id" in d:
            for r in d.itertuples():
                assert float(t.loc[r.param_id, "value"]) == pytest.approx(float(r.value)), r.param_id
    assert set(t.loc[t["quality"] == "A", "status"]) <= {"原文已核对", "由原文换算", "计算得出"}


def test_crf():
    assert crf(0.0, 10) == pytest.approx(0.1)
    assert crf(0.06, 20) == pytest.approx(0.08718, rel=1e-3)


def test_irr_and_payback():
    assert irr([-100, 60, 60]) == pytest.approx(0.130662, abs=1e-5)      # 100x² = 60x + 60 的解
    assert irr([-100, 10]) == pytest.approx(-0.9) and irr([1, 2]) is None
    assert npv(0.1, [-100, 110]) == pytest.approx(0)
    assert payback([-100, 40, 40, 40]) == pytest.approx(2.5) and payback([-100, 40]) == float("inf")


class _ToyCase:
    """一台 100 万元热泵，寿命 30 年。"""
    def tech(self, tech, param):
        return 30


def _toy(saving):
    from parkopt.finance import TECH_INFO
    zero = {n: 0.0 for n, _ in TECH_INFO.values()}
    cost = lambda e: {"电费": e, "燃气费": 0.0, "水费": 0.0, "污水厂运行": 0.0}
    ledger = {"再生水 万m3": [0.0]}
    base = dict(costs=cost(1e6), cash_cost=1e6, capex_by_tech=zero, water=1.0, ledger=ledger)
    plan = dict(costs=cost(1e6 - saving), cash_cost=1e6 - saving, capex_by_tech={**zero, "余热热泵": 1e6}, water=1.0, ledger=ledger)
    return base, plan


def test_finance_by_hand():
    """无增值税、无贷款、无衰减：节约 30 万，折旧 10 万，税 25% → 每年净得 25 万。"""
    base, plan = _toy(3e5)
    kw = dict(vat_elec=0, vat_equipment=0, surcharge=0, degradation=0, debt_ratio=0, years=10)
    r = evaluate(_ToyCase(), base, plan, FinanceInputs(**kw))
    assert r["flows"]["税后"] == pytest.approx([-1e6] + [2.5e5] * 10)
    assert r["irr_equity"] == pytest.approx(r["irr_post"]) and r["payback_post"] == pytest.approx(4)
    # 节能服务公司全额分成：前 3 年免税，第 4–6 年税 2.5 万，之后 5 万
    r = evaluate(_ToyCase(), base, plan, FinanceInputs(**kw, mode="emc", emc_years=10, emc_share=1, vat_emc=0))
    assert r["flow"]["所得税"].tolist() == pytest.approx([0, 0, 0, 0] + [-2.5e4] * 3 + [-5e4] * 4)
    # 专用设备抵免 10 万元：前两年各 5 万
    r = evaluate(_ToyCase(), base, plan, FinanceInputs(**kw, credit_base=1e6))
    assert r["flow"]["所得税"].tolist()[:4] == pytest.approx([0, 0, 0, -5e4])


def test_finance_vat_and_loan():
    base, plan = _toy(3e5)
    r = evaluate(_ToyCase(), base, plan, FinanceInputs())
    assert r["saving_net"] == pytest.approx(3e5 / 1.13) and r["vat_in"] == pytest.approx(1.3e5)
    assert r["flow"]["还本"].sum() == pytest.approx(-r["loan"])
    assert r["flow"]["进项税抵回"].sum() == pytest.approx(r["vat_in"])


def test_emc_breakeven(case):
    base, plan = _toy(4e5)
    inp = FinanceInputs(mode="emc")
    t = emc_breakeven(_ToyCase(), base, plan, inp, [2, 8])
    assert pd.isna(t.iloc[0, 1])                               # 两年收不回
    from dataclasses import replace
    r = evaluate(_ToyCase(), base, plan, replace(inp, emc_share=t.iloc[1, 1] / 100))
    assert r["irr_equity"] == pytest.approx(inp.equity_hurdle, abs=1e-4)


def test_old_case_without_finance_rows(case):
    """旧版案例没有财税参数时用默认值，不报错。"""
    from copy import deepcopy
    old = deepcopy(case)
    old.info_df = old.info_df[~old.info_df["key"].astype(str).str.startswith("fin_")]
    assert FinanceInputs.from_case(old).cit_rate == 0.25


def test_report_has_finance(case):
    import io
    from docx import Document
    sys.path.insert(0, str(ROOT / "app"))
    import ui
    from report import build_report
    res = {n: run(case, opt=o) for n, o in SCENARIOS.items()}
    data = build_report(case, res, ui.headline(res), None, None, True,
                        [FinanceInputs.from_case(case, mode=m) for m in ("owner", "emc")])
    text = "\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)
    assert "投资收益测算（税后）" in text


def test_mv_baseline_quality():
    base, _ = synthetic_monthly(10000, 9000, 1e5)
    mdl = fit_baseline(base, "用电 MWh", ["产量", "制冷度日"])
    assert mdl["cvrmse"] < 0.15


def test_capex_breakdown_and_cash_cost(case):
    r = run(case, opt=SCENARIOS["S3 全部（+厌氧沼气与蒸汽管网）"])
    assert sum(r["capex_by_tech"].values()) == pytest.approx(r["capex"], rel=1e-9)
    assert 0 < r["cash_cost"] < r["cost"]


def test_sensitivity(case):
    before = case.info("price_tap_water_per_m3")
    assert scaled(case, "自来水价", 2.0).info("price_tap_water_per_m3") == pytest.approx(2 * before)
    for f in FACTORS:                                          # 每个因素都确实改动了案例
        c = scaled(case, f, 2.0)
        assert not (c.info_df["value"].equals(case.info_df["value"]) and c.tech_df["value"].equals(case.tech_df["value"])
                    and c.profiles["value"].equals(case.profiles["value"])), f
    assert case.info("price_tap_water_per_m3") == before      # 原案例不被改动
    t = tornado(case, pct=0.3, factors=["天然气价格"])["table"].set_index("变动")["年净节约 万元"]
    assert t["+30%"] > t["-30%"]                               # 气价越高，节能越值钱


TITLES = {"portfolio": "设施总览", "flex": "充电与冷库", "bill": "电费怎么省", "green": "绿电怎么配", "boundaries": "碳排放归谁", "surplus": "余电怎么用", "zerocarbon": "零碳园区核算", "screen": "项目总览", "baseline": "用能用水现状", "plan": "减碳方案", "finance": "减碳方案测算", "pathway": "减碳节水路径",
          "robustness": "风险与敏感性", "carbon_sens": "降碳方案敏感性分析", "modes": "运营模式对比", "calc": "实时测算", "ghg": "温室气体盘查", "actions": "行动看板", "sharing": "平台内部交易系统", "settlement": "收益结算", "data": "数据安全与管理", "evidence": "证据链", "drill": "楼栋下钻", "response": "可调资源与响应"}


def _app():
    from streamlit.testing.v1 import AppTest
    return AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=400).run()


@pytest.mark.parametrize("view", TITLES)
def test_page(view):
    at = _app()
    at.switch_page(f"views/{view}.py").run()
    assert not at.exception, at.exception
    assert not at.error, [e.value for e in at.error]
    assert at.title[0].value == TITLES[view]
    assert not [e for e in at.main if e.type == "doc_string"]        # 单独成行的表达式会被 Streamlit 打印到页面上


@pytest.mark.parametrize("view,button", [("sharing", "alloc_run"), ("robustness", "tor_run"), ("pathway", "path_run"), ("surplus", "sp_run"), ("bill", "bl_run"), ("green", "gr_run")])
def test_calculation_pages(view, button):
    at = _app()
    at.switch_page(f"views/{view}.py").run()
    at.button(key=button).click().run(timeout=1200)          # 成本分摊要解 31 个组合，单次约 20 秒，默认 3 秒/400 秒上限不够
    assert not at.exception, at.exception
    assert not at.error, [e.value for e in at.error]
    assert len(at.dataframe) >= 1


# ---------------- 物流园示范 ----------------
LOGISTICS = DEMO.with_name("demo_logistics_park_chengdu.xlsx")


def test_logistics_case_matches_source():
    """总用电、综合能耗、位置法排放应与 Park Monitor 资料一致；已有光伏要进现状。"""
    from parkopt.zerocarbon import account, roadmap
    c = Case.from_excel(LOGISTICS)
    r, best = (run(c, opt=list(SCENARIOS.values())[i]) for i in (0, -1))
    a, acc = account(c, r), c.accounting.set_index("item_id")
    assert r["use_MWh"] == pytest.approx(17179.4, rel=1e-6) and r["pv_flow"]["发电"] == pytest.approx(3000 * 0.85, rel=1e-3)
    assert r["emis"] == pytest.approx(status_quo(c)["合计 tCO2"].sum(), rel=1e-6)
    assert r["emis"] + acc.at["oil_mobile", "co2_t"] + acc.at["refrigerant", "co2e_t"] == pytest.approx(4159.9, rel=2e-3)
    assert a["tce"] == pytest.approx(6009.2, rel=0.01)                       # 折标系数不同，差 1% 以内
    rm = roadmap(c, r, best)
    assert rm["last"] == "fleet" and rm["reached"] and best["cost"] < r["cost"]


def test_no_buy_and_sell_at_once():
    """上网电价高于低谷电价时，同一小时不能既买又卖。"""
    c = Case.from_excel(LOGISTICS)
    from dataclasses import replace
    price = c.park_series("price_elec")
    m_opt = replace(list(SCENARIOS.values())[0], export_price=0.373)
    r = run(c, opt=m_opt)
    d, pv = r["dispatch"], c.park_series("pv")
    d = d[d["site"] == "warehouse"]
    low = [(x["购电"], 3000 * pv[(x["day_type"], x["hour"])] - x["光伏自用"]) for _, x in d.iterrows() if price[(x["day_type"], x["hour"])] < 0.373]
    assert low and all(min(b, s) < 1 for b, s in low)


def test_logistics_pages():
    at = _app()
    box = at.selectbox(key="case_file")
    pick = [o for o in box.options if "物流" in o]
    at = box.select(pick[0]).run()
    for view in TITLES:
        at.switch_page(f"views/{view}.py").run()
        assert not at.exception and not at.error, (view, at.exception, [e.value for e in at.error])
        assert at.title[0].value == TITLES[view]


def test_two_users_at_once():
    """两个人同时打开不同园区：求解要排队，不能互相卡死。"""
    import subprocess
    code = ("import sys,threading;sys.path.insert(0,'src')\nfrom parkopt import *\n"
            f"cs=[Case.from_excel('data/cases/'+f) for f in ('{DEMO.name}','{LOGISTICS.name}')]\nok=[]\n"
            "def go(c):\n    for o in SCENARIOS.values(): ok.append(run(c,opt=o)['ok'])\n"
            "ts=[threading.Thread(target=go,args=(c,)) for c in cs]\n[t.start() for t in ts];[t.join() for t in ts]\nassert len(ok)==8 and all(ok)")
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT, timeout=300).returncode == 0


def test_ev_and_cold_flexibility():
    """默认关闭时结果不变；打开后每天电量守恒，充电不超功率，冷库多制的冷量不为负，免基本电费使充电站基本电费为 0。"""
    from dataclasses import replace
    from parkopt.power import OFF
    c = Case.from_excel(LOGISTICS)
    b = replace(list(SCENARIOS.values())[0], basic="best")
    r0 = run(c, opt=b)
    assert run(c, opt=replace(b, ev=False, cold=False))["cost"] == pytest.approx(r0["cost"], rel=1e-9)
    on = replace(list(SCENARIOS.values())[1], basic="best", ev=True, cold=True, ev_flex=0.6, cold_buffer_h=2.0)
    r, r1 = run(c, opt=on), run(c, opt=replace(on, ev=False, cold=False))
    assert r["cost"] <= r1["cost"] * 1.002
    d = r["dispatch"]
    ev = d[d["site"] == "charging"].groupby("day_type")[["移入", "移出"]].sum()
    assert ev["移入"].to_numpy() == pytest.approx(ev["移出"].to_numpy(), abs=1e-3)
    de = c.hourly("charging", "elec_MWh")
    x = d[d["site"] == "charging"]
    assert all(de[(a, h)] + i - o <= 1500 + 1e-6 for a, h, i, o in zip(x["day_type"], x["hour"], x["移入"], x["移出"]))
    cd = d[d["site"] == "cold"].groupby("day_type")[["移入", "移出"]].sum()
    assert (cd["移入"] - cd["移出"]).min() >= -1e-6                     # 冷库有散失，多制的冷不会凭空变多
    ex = run(c, opt=replace(on, ev_exempt=True))
    assert ex["basic"]["charging"]["费用"] == 0 and ex["cost"] <= r["cost"] * 1.002


def test_flex_page_needs_logistics_case():
    """充电与冷库页：食品园没有标注，只提示；物流园能算出结果。"""
    at = _app()
    at.switch_page("views/flex.py").run()
    assert not at.exception
    assert not [b for b in at.button if b.key == "fx_run"] and at.info
    box = at.selectbox(key="case_file")
    at = box.select([o for o in box.options if "物流" in o][0]).run()
    at.switch_page("views/flex.py").run()
    at.button(key="fx_run").click().run()
    assert not at.exception and not at.error, (at.exception, [e.value for e in at.error])
    assert len(at.dataframe) >= 1


# ---------------- 设施类型、校园和机关示范、检查与存档 ----------------
CASES = {n: DEMO.with_name(f"{n}.xlsx") for n in ("demo_food_park_jiangsu", "demo_logistics_park_chengdu", "demo_campus_wuhan", "demo_gov_beijing",
                                                         "real_hangzhou_digital_energy_port", "real_anqing_normal_university", "real_yingkou_institute_of_technology", "real_goldwind_yizhuang_park", "real_qingdao_university_hospital")}


@pytest.mark.parametrize("name", CASES)
def test_quick_stats_match_account(name):
    """首页不用求解器算出的碳排放和折标煤，要和核算页（先求解现状）完全一致。"""
    from parkopt.portfolio import quick_stats
    from parkopt.zerocarbon import account
    c = Case.from_excel(CASES[name])
    q, a = quick_stats(c), account(c, run(c, opt=SCENARIOS["S0 现状（不投资）"]))
    assert q["碳排放 t"] == pytest.approx(a["co2"], rel=1e-6) and q["折标煤 tce"] == pytest.approx(a["tce"], rel=1e-6)


@pytest.mark.parametrize("name,kind", [("demo_campus_wuhan", "校园"), ("demo_gov_beijing", "政府机关")])
def test_new_cases_match_source(name, kind):
    """校园和机关示范：用电、位置法排放和综合能耗要与 Park Monitor 资料的总量一致。"""
    c = Case.from_excel(CASES[name])
    assert c.facility_type == kind and c.floor_area() > 1e5
    r = run(c, opt=SCENARIOS["S0 现状（不投资）"])
    acc = c.accounting
    extra = sum(float(x) for x in acc.loc[acc["status"] == "已填", "co2_t"].fillna(0))
    assert r["use_MWh"] == pytest.approx(c.meta["anchor_use_MWh"], rel=1e-6)
    assert r["emis"] + extra == pytest.approx(c.meta["anchor_co2e_t"], rel=2e-3)
    from parkopt.zerocarbon import account
    assert account(c, r)["tce"] == pytest.approx(c.meta["anchor_tce"], rel=0.05)


def test_audit_catches_wrong_data():
    """故意把一栋楼的用电改大 5%：检查必须报“不通过”，否则检查本身没用。"""
    from parkopt.audit import FAIL, data_checks, mechanism
    c = Case.from_excel(CASES["demo_campus_wuhan"])
    r0 = run(c, opt=SCENARIOS["S0 现状（不投资）"])
    assert not [x for x in data_checks(c, r0) if x["结果"] == FAIL]
    c.annual.loc[c.annual["site_id"] == "teach", "elec_MWh"] *= 1.05
    bad = [x["检查"] for x in data_checks(c, run(c, opt=SCENARIOS["S0 现状（不投资）"])) if x["结果"] == FAIL]
    assert any("用电" in x for x in bad), bad


def test_snapshot_helpers():
    """存档脚本：案例引用的参数都能在参考库里找到，并带回原文编号和校验码。"""
    sys.path.insert(0, str(ROOT / "scripts"))
    import update_workflow as uw
    up, su = uw.used_params([CASES["demo_gov_beijing"], CASES["demo_campus_wuhan"]])
    assert {"elec_tou_beijing_peak", "ef_grid_beijing_2023"} <= set(up["param_id"]) and len(su) > 5
    assert (su["校验码一致"] != "否").all()


def test_portfolio_page_and_open():
    at = _app()
    assert at.title[0].value == "设施总览" and len(at.metric) in (4, 8)
    at.session_state["pf_type"] = "校园"
    at.run()
    box = at.selectbox(key="pf_pick")
    assert len(box.options) >= 2 and all("校园" in o or "大学" in o or "学院" in o for o in box.options)     # 武汉示范 + 真实锚点的高校
    box.select([o for o in box.options if "武汉" in o][0]).run()
    at.button(key="pf_open").click().run()
    assert str(at.session_state["case_file"]).endswith("demo_campus_wuhan.xlsx")


# ---------------- 预处理与结果磁盘库 ----------------
def test_store_roundtrip_and_invalidation(tmp_path, monkeypatch):
    from parkopt import store
    monkeypatch.setattr(store, "DIR", tmp_path)
    assert store.load("abc" * 8, None, "bill") is None
    store.save("abc" * 8, None, "bill", (0.1, "demand"), {"x": 1}, "pre")
    v, params, at, kind = store.load("abc" * 8, None, "bill")
    assert (v, params, kind) == ({"x": 1}, (0.1, "demand"), "pre")
    store.save("abc" * 8, None, "bill", (0.2, "demand"), {"x": 2}, "last")           # 最近一次求解覆盖显示，预处理结果还在
    assert store.load("abc" * 8, None, "bill")[0] == {"x": 2}
    assert store.load("abc" * 8, 50.0, "bill") is None                                # 碳价不同：不是同一个问题
    monkeypatch.setattr(store, "code_version", lambda: "changed")
    assert store.load("abc" * 8, None, "bill") is None                                # 模型或参考数据变了：旧结果作废
    monkeypatch.undo()
    monkeypatch.setattr(store, "DIR", tmp_path)
    (tmp_path / ("abc" * 8)[:16] / "bill.last.pkl.gz").write_bytes(b"broken")          # 损坏的文件当没有，不崩溃
    assert store.load("abc" * 8, None, "bill")[3] == "pre"


def test_page_defaults_match_precompute():
    """页面控件的初始值必须和预处理用的默认参数一致，否则预算好的结果打开不了。"""
    from parkopt import precompute as PC
    for view, keys, name in [("bill", ("bl_shift", "bl_now"), "bill"),
                             ("green", ("gr_direct", "gr_extra", "gr_cert", "gr_trade", "gr_price"), "green"),
                             ("pathway", ("path_metric", "path_n"), "pareto")]:
        at = _app()
        at.switch_page(f"views/{view}.py").run()
        want = PC.defaults(at.session_state["_case"])[name]                  # 用应用当前打开的案例
        assert tuple(at.session_state[k] for k in keys) == want, view
    at = _app()
    at.switch_page("views/surplus.py").run()
    assert (tuple(sorted(at.session_state["sp_scale"])), at.session_state["sp_price"]) == PC.defaults(at.session_state["_case"])["surplus"]


def test_precomputed_scenarios_skip_solving(tmp_path, monkeypatch):
    """预处理过的案例，页面打开不再现场求解。"""
    import streamlit as st
    from parkopt import precompute as PC, store
    monkeypatch.setattr(store, "DIR", tmp_path)
    PC.precompute(DEMO, only=["scenarios"], log=lambda *_: None)
    assert store.load(store.file_digest(DEMO), None, "scenarios")[3] == "pre"
    st.cache_data.clear()
    def boom(*a, **k):
        raise RuntimeError("不应现场求解")
    monkeypatch.setattr(PC, "scenarios", boom)
    at = _app()
    at.selectbox(key="case_file").set_value(DEMO).run()                       # 选中预处理过的案例
    at.switch_page("views/plan.py").run()
    assert not at.exception, at.exception
    assert len(at.dataframe) >= 1                                            # 页面真的出了内容
    # 没预处理过的案例才会现场求解（反向验证，防止测试空转）
    st.cache_data.clear()
    other = ROOT / "data" / "cases" / "demo_logistics_park_chengdu.xlsx"
    at = _app()
    at.selectbox(key="case_file").set_value(other).run()
    at.switch_page("views/plan.py").run()
    assert at.exception


# ---------------- 真实锚点案例 ----------------
REAL = {  # 案例 → (资料里的总用电 MWh, 资料里已有光伏 kWp 合计, 设施类型)
    "real_hangzhou_digital_energy_port": (5727.0 / 0.129, 5750.0, "工业园区"),
    "real_anqing_normal_university": (24015.48, 125.0, "校园"),
    "real_yingkou_institute_of_technology": (2847.458, 3000.0, "校园"),
    "real_goldwind_yizhuang_park": (15000.0, 65.0, "工业园区"),
    "real_qingdao_university_hospital": (75014.897, 0.0, "医院"),
}


@pytest.mark.parametrize("name", REAL)
def test_real_cases_match_published_totals(name):
    """真实锚点案例：总用电和已有光伏要与公开资料一致；审计没有“不通过”；有来源说明。"""
    from parkopt.audit import FAIL, audit_case
    use, pv, kind = REAL[name]
    c = Case.from_excel(CASES[name])
    assert c.annual["elec_MWh"].sum() == pytest.approx(use, rel=1e-6)
    assert float(c.sites["pv_existing_kWp"].sum()) == pytest.approx(pv, rel=1e-6)
    assert c.facility_type == kind and "真实锚点" in str(c.meta.get("note", ""))
    assert not [r for r in audit_case(CASES[name])["rows"] if r["结果"] == FAIL]


def test_qingdao_fuel_matches_published():
    """青岛大学附属医院：天然气 1,469,293 m³ 如数进优化（×0.0389 GJ/Nm3 ×0.9），外购热力 64,317 GJ + 蒸汽折算进核算。"""
    c = Case.from_excel(CASES["real_qingdao_university_hospital"])
    assert c.annual[["steam_GJ", "lt_heat_GJ"]].to_numpy().sum() == pytest.approx(1_469_293 * 0.0389 * 0.9, rel=1e-3)
    h = c.accounting.set_index("item_id").loc["heat_in"]
    assert h["activity"] == pytest.approx(64_317 + 4327 * 29.3076, rel=1e-3) and h["unit"] == "GJ"


def test_anqing_fuel_matches_published():
    """安庆师范的天然气 161,595 m³ 要如数进到核算里（按 38.9 MJ/Nm3 折 6,286 GJ）。"""
    c = Case.from_excel(CASES["real_anqing_normal_university"])
    assert c.annual[["steam_GJ", "lt_heat_GJ"]].to_numpy().sum() == pytest.approx(161_595 * 0.0389 * 0.9, rel=1e-3)


def test_evidence_ledger_and_pack():
    """证据链：每个参数都有分级；带 [参考库编号] 的能追到原文链接；证据包的整包哈希能复算。"""
    import hashlib, json
    from parkopt import evidence as EV
    from parkopt.case import Case
    case = Case.from_excel(ROOT / "data" / "cases" / "real_anqing_normal_university.xlsx")
    df = EV.ledger(case)
    assert set(df["分级"]) <= set(EV.GRADE.values()) and len(df) > 50
    linked = df[(df["参考库编号"] != "") & df["可信度"].isin(["A", "B"])]
    assert len(linked) > 5 and (linked["原文链接"] != "").all(), "A/B 级参数必须带原文链接（C 级是假设，可以没有）"
    dep = EV.dependencies(df)
    assert (dep["依赖参数"] > 0).all() and (dep["已核实"] + dep["可信二手"] + dep["假设"] == dep["依赖参数"]).all()
    blob = json.loads(EV.pack("t", "ab" * 32, None, "v1", [], df, {"invest": 1.0}))
    h = blob.pop("pack_sha256")
    raw = json.dumps(blob, ensure_ascii=False, sort_keys=True, default=str).encode()
    assert hashlib.sha256(raw).hexdigest() == h


SCEN = {"scenario_mall_guangzhou": "商业综合体", "scenario_hotel_chengdu": "酒店", "scenario_datacenter_nanjing": "数据中心", "scenario_container_port_ningbo": "港口"}


@pytest.mark.parametrize("name", SCEN)
def test_scenario_cases_are_labelled_and_pass_audit(name):
    """情景模拟案例：必须写明“情景模拟、不是真实对象”，不能带资料锚点；审计没有“不通过”；类型能在总览里分组。"""
    from parkopt.audit import FAIL, audit_case
    from parkopt.portfolio import TYPES
    p = DEMO.with_name(f"{name}.xlsx")
    c = Case.from_excel(p)
    assert c.facility_type == SCEN[name] and c.facility_type in TYPES
    assert "情景模拟" in str(c.meta["note"]) and "不是真实对象" in str(c.meta["note"])
    assert not any(k.startswith("anchor_") for k in c.meta), "情景案例不能冒充资料锚点"
    assert (c.sites["quality"].astype(str) == "C").all()
    assert not [r for r in audit_case(p)["rows"] if r["结果"] == FAIL]


def test_drill_matches_model_totals(case, two):
    """楼栋下钻：每栋楼拆开后的购电、碳排放合计要等于模型总数；月度合计等于年度；日历 365 天。"""
    from parkopt import drill as D
    for r in two:
        t = D.site_totals(case, r)
        assert t["购电 MWh"].sum() == pytest.approx(r["ledger"]["购电 MWh"].sum(), rel=1e-6)
        assert t["范围2 t"].sum() == pytest.approx(t["购电 MWh"].sum() * case.info("ef_grid_tCO2_per_MWh"), rel=1e-6)
        assert 0 < t["碳排放 t"].sum() <= r["emis"] * (1 + 1e-9)          # 污水厂和甲烷不属于楼栋，所以楼栋合计不超过模型总排放
    s = case.enterprises[0]
    df = D.daily(case, two[0], s, "购电 kWh")
    assert len(df) == 365 and D.monthly(df).sum() == pytest.approx(df["v"].sum())
    ann = D.site_totals(case, two[0]).set_index("site").at[s, "购电 MWh"] * 1000
    assert df["v"].sum() == pytest.approx(ann, rel=1e-6)


def test_response_simulation_is_bounded(case, two):
    """紧急响应：指令不超过目标、不超过各楼可调容量和电网购电量；净收益 = 补贴 + 少付 − 补回。"""
    from parkopt import response as RS
    plan = two[1]
    adj = RS.adjustable(case, plan)
    assert (adj["可调 kW"] >= 0).all() and (adj["额定 kW"] > 0).all()
    day = plan["dispatch"].groupby(["day_type", "hour"])["购电"].sum().groupby("day_type").max().idxmax()
    x = RS.simulate(case, plan, adj, day, 18, 2, 10 ** 9, 3.0)       # 目标大得做不到：只能调出可调的上限，剩下的记为缺口
    c = x["commands"]
    assert x["delivered_kw"] == pytest.approx(c["指令 kW"].sum()) and x["short_kw"] > 0
    cap = adj.set_index("site")["可调 kW"]
    assert all(c.groupby("楼栋")["指令 kW"].sum()[s] <= cap[s] + 1e-6 for s in c["楼栋"].unique())
    assert (c["净收益 元"] - (c["补贴 元"] + c["少付电费 元"] - c["补回电费 元"])).abs().max() < 1e-6
    small = RS.simulate(case, plan, adj, day, 18, 2, 50.0, 3.0)
    assert small["short_kw"] == 0 and small["delivered_kw"] == pytest.approx(50.0)
    assert (small["plan"].iloc[18:20] <= small["baseline"].iloc[18:20] + 1e-9).all()


def test_instant_quick_is_consistent(case, two):
    """推算：不改参数时和财务模型完全一致；电价涨、投资降、兑现率提高，收益不会变差。"""
    from parkopt import instant
    from parkopt.finance import FinanceInputs, evaluate
    base, plan = two
    inp = FinanceInputs.from_case(case)
    ref = evaluate(case, base, plan, inp)
    f0 = instant.quick(case, base, plan, inp)
    assert f0["npv_post"] == pytest.approx(ref["npv_post"]) and f0["capex"] == pytest.approx(ref["capex"])
    assert instant.quick(case, base, plan, inp, capex=-0.2)["npv_post"] > ref["npv_post"]
    assert instant.quick(case, base, plan, inp, elec=0.2)["npv_post"] > ref["npv_post"]       # 方案省电，电价涨则更赚
    assert instant.quick(case, base, plan, inp, realise=0.8)["npv_post"] < ref["npv_post"]
    assert instant.grade(case, "elec") in ("A", "B", "C", "—")


def test_actions_cover_plan_and_closure(case, two):
    from parkopt import actions as A
    base, plan = two
    names = dict(zip(case.sites["site_id"].astype(str), case.sites["name_zh"].astype(str)))
    df = A.build(case, base, plan, names)
    inv = plan["capex"] if False else sum(v for v in plan["capex_by_tech"].values() if v > 1)
    assert df["编号"].is_unique and list(df.columns) == A.COLS
    assert df["投资 万元"].sum() * 1e4 == pytest.approx(inv, rel=1e-6)
    assert df["分摊年回报 万元"].sum() == pytest.approx((base["cash_cost"] - plan["cash_cost"]) / 1e4, rel=1e-6)
    assert (df["状态"] == "待审批").all()
    assert A.closure(100, 95, 0.7)["verdict"] == "通过" and A.closure(100, 85, 0.7)["verdict"] == "关注"
    assert A.closure(100, 50, 0.7)["provider"] == pytest.approx(35.0)


def test_ghg_scope2_gwp_scope3(case, two):
    """范围 2 两种方法、GWP 取值、范围 3 核算。"""
    from parkopt import ghg
    base, plan = two
    # GWP：取值来自存档原文；混合制冷剂与公布值一致（R-410A 的 AR4 值公布为 2088）
    assert ghg.gwp("sf6", "AR6") == 24300 and ghg.gwp("n2o", "AR5") == 265 and ghg.gwp("ch4", "AR6") == 27.0
    assert abs(ghg.gwp("r410a", "AR4") - 2088) < 1 and abs(ghg.gwp("r404a", "AR4") - 3922) < 1
    assert set(ghg.gwp_table().columns) >= {"AR4", "AR5", "AR6"}
    # 范围 2：不扣绿电且剩余因子等于本地因子时，三者关系固定
    ef = float(case.info("ef_grid_tCO2_per_MWh"))
    s = ghg.scope2(case, plan, 0.0, ef)
    tot = s["table"]["购电 MWh"].sum()
    assert s["loc"] == pytest.approx(tot * ef) and s["mkt"] == pytest.approx(s["loc"]) and s["zc"] == pytest.approx(tot * s["ef_zc"])
    g = ghg.scope2(case, plan, tot / 2, ef)                         # 一半电量有绿电凭证：基于市场和零碳口径减半，基于地点不变
    assert g["loc"] == pytest.approx(s["loc"]) and g["mkt"] == pytest.approx(s["mkt"] / 2) and g["zc"] == pytest.approx(s["zc"] / 2)
    assert g["table"]["绿电凭证 MWh"].sum() == pytest.approx(tot / 2)
    assert ghg.scope2(case, plan, tot * 10, ef)["green"] == pytest.approx(tot)    # 凭证超过外购电量时按外购电量封顶
    # 其他温室气体：1 吨 SF6（1000 kg）= 24.3 万 kg？不，1000 kg = 1 t，乘 24300
    o = ghg.other_ghg([{"来源": "六氟化硫泄漏（数量填补充量，千克）", "气体": "sf6", "数量": 1000.0, "备注": ""}], "AR6")
    assert o["tCO2e"].iloc[0] == pytest.approx(24300.0)
    n = ghg.other_ghg([{"来源": "污水处理 N2O（数量填进水总氮，吨）", "气体": "n2o", "数量": 100.0, "备注": ""}], "AR6")
    assert n["tCO2e"].iloc[0] == pytest.approx(100 * 0.016 * 44 / 28 * 273)
    m = ghg.ch4_from_model(case, plan, "AR5")
    assert m["co2e"] == pytest.approx(m["tCH4"] * 28)
    # 范围 3：活动量 × 因子 / 1000；缺因子的行不算
    r = ghg.scope3([{"类别": ghg.CATEGORIES[3], "活动量": 2000, "因子 kgCO2e/单位": 0.1}, {"类别": ghg.CATEGORIES[4], "活动量": 5, "因子 kgCO2e/单位": None}])
    assert r["排放量 tCO2e"].iloc[0] == pytest.approx(0.2) and r["状态"].tolist() == ["已算", "缺活动量或因子"]


def test_advice_is_grounded(case, two):
    """建议由规则生成：每条都有依据，数字与路线图一致，不会出现空建议。"""
    from parkopt import advice
    from parkopt.zerocarbon import roadmap
    base, plan = two
    out = advice.build(case, base, plan)
    assert out and all(a["建议"] and a["决策"] and a["说明"] and a["依据"] and a["把握"] in ("高", "中", "低") for a in out)
    rm = roadmap(case, base, plan)
    t = rm["table"]
    d1 = t["碳排放 t"].iloc[0] - t["碳排放 t"].iloc[1]
    if t["投资 元"].iloc[1] > 1:
        assert f"{d1:,.0f}" in out[0]["说明"]
    assert any(a["方面"] == "达标" for a in out) and any(a["方面"] == "节水" for a in out)


def test_gwp_basis_flows_into_accounting(case, two):
    """切换 AR4/AR5/AR6：同样的 tCH4，核算表里甲烷的 tCO2e 和总排放按所选版本变化。"""
    from parkopt import ghg
    from parkopt.zerocarbon import account
    base = dict(two[0])
    if base["emis_ch4"] < 1:                      # 示范案例甲烷为 0 时造一个非零值，否则测不出区别
        base["emis_ch4"] = 100 * ghg.native_gwp(case)
        base["emis"] += base["emis_ch4"]
    t_ch4 = base["emis_ch4"] / ghg.native_gwp(case)
    seen = {}
    for b in ghg.BASES:
        c2, r2 = ghg.apply_basis(case, b), ghg.rebase({"x": base}, case, b)["x"]
        row = account(c2, r2)["table"].set_index("item_id").loc["ch4"]
        g = ghg.gwp("ch4", b)
        assert abs(row["activity"] - t_ch4) < 1e-6 and abs(row["co2e_t"] - t_ch4 * g) < 1e-6
        assert abs(r2["emis"] - (base["emis"] - base["emis_ch4"] + t_ch4 * g)) < 1e-6
        seen[b] = g
    assert seen["AR4"] < seen["AR6"] < seen["AR5"] and ghg.rebase({"x": base}, case, "AR6")["x"]["emis"] > 0


def test_code_version_ignores_line_endings(tmp_path):
    """Windows（CRLF）和 Linux（LF）上的代码版本必须一致，否则线上读不到随仓库带去的预处理结果。"""
    from pathlib import Path
    from parkopt import store
    a = store.code_version()
    for sub in ("src/parkopt", "data/reference"):
        (tmp_path / sub).mkdir(parents=True)
    for f in (store.ROOT / "src" / "parkopt").glob("*.py"):
        (tmp_path / "src/parkopt" / f.name).write_bytes(f.read_bytes().replace(b"\r\n", b"\n"))
    for n in ("zero_carbon.csv", "accounting_items.csv", "prices_costs.csv"):
        src = store.ROOT / "data" / "reference" / n
        (tmp_path / "data/reference" / n).write_bytes(src.read_bytes().replace(b"\r\n", b"\n"))
    old = store.ROOT
    try:
        store.ROOT = Path(tmp_path)
        store._VER.clear()
        b = store.code_version()
    finally:
        store.ROOT = old
        store._VER.clear()
    assert a == b
