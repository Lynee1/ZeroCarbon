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


TITLES = {"bill": "电费怎么省", "green": "绿电怎么配", "boundaries": "碳排放归谁", "surplus": "余电怎么用", "zerocarbon": "零碳园区核算", "screen": "数字大屏", "overview": "项目总览", "baseline": "用能用水现状", "plan": "投资方案", "finance": "投资收益测算", "pathway": "减碳节水路径",
          "robustness": "风险与敏感性", "sharing": "成本分摊", "settlement": "收益结算", "data": "数据管理"}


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
    at.button(key=button).click().run()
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
