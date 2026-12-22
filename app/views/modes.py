import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui
from parkopt.finance import FinanceInputs, annual_savings, irr, npv, payback
from parkopt.power import cert_price
from parkopt.zerocarbon import roadmap

case, key = ui.ctx()
ui.header("运营模式对比", "同一套光伏和储能：园区自主管理，还是委托第三方管理？关键不是发电量，而是发电量最终产生的现金流归谁")
res = ui.scenarios()
a, b = res[ui.S0], res[ui.S3]
wan = 1e4
led, flow = b["ledger"], b["pv_flow"]
tg, te, to, tu = float(flow["发电"]), float(led["光伏上网 MWh"].sum()), float(led["光伏自用 MWh"].sum()), float(b["use_MWh"])
if tg < 1:
    st.info("这个方案没有光伏发电，没有可比较的内容。")
    st.stop()

st.markdown(
    "**模式 A：园区自主投资与运营**——园区投资光伏、储能和内部电力设施，负责能源调度和绿电交易，收益全部归园区。　"
    "**模式 B：第三方投资与运营**——第三方能源公司投资建设，负责并网、运营和交易，园区通过购电协议、能源服务费或收益分成获得收益。")
st.caption("**本页口径**：税前简化现金流，重点比较每一笔收益和成本归谁，并检查并网准入比例、绿证和碳信用的归属；不含所得税、增值税、贷款和三免三减半。"
           "税后结果（含贷款、税收政策）见“减碳方案测算”页，那里的模式 B 只按节约分成做简化。两页的第三方收益率不会相同。")
st.caption("政策依据（官方已核实）：发改能源〔2026〕688号允许园区多用户绿电直连项目由园区管委会或第三方机构组建项目主责单位，"
           "主责单位负责连接线路、储能、运营平台、市场交易和电费结算。两种模式如果采用相同的绿电直连架构，准入比例约束相同；"
           "改变的是投资主体、结算主体和收益分配，不是政策上限。")

# ---------------- 设置 ----------------
ref = pd.read_csv(ui.ROOT / "data" / "reference" / "emission_factors_carbon_prices.csv", encoding="utf-8-sig").set_index("param_id")["value"]
with st.expander("合同和假设（都可以改）", expanded=True):
    c = st.columns(4)
    cap = c[0].slider("年上网比例上限（占可用发电 %）", 5, 100, 20, 5, key="md_cap", help="688 号文：一般不超过 20%，各省可以进一步确定。两种模式默认相同。") / 100
    share = c[1].slider("第三方分成：自用节电、储能和其他节约（%）", 0, 100, 80, 5, key="md_share", help="服务方（第三方）默认分 80%，其余 20% 归园区。") / 100
    sh_exp = c[2].slider("余电上网收入归第三方（%）", 0, 100, 100, 10, key="md_exp", help="通常由第三方获得。") / 100
    sh_cert = c[3].slider("绿证收益归第三方（%）", 0, 100, 100, 10, key="md_cert", help="取决于合同和绿证权益归属。") / 100
    c = st.columns(4)
    sh_cred = c[0].slider("碳信用收益归第三方（%）", 0, 100, 100, 10, key="md_cred", help="按您的假设：第三方管理可以获得对应的碳信用。") / 100
    price = c[1].number_input("碳信用价格（元/吨）", 0.0, 1000.0, float(ref.get("price_ccer_2025_avg", 70.76)), 5.0, key="md_price", help="默认：CCER 2025 年成交均价（生态环境部）。")
    elig = c[2].slider("可登记的减排比例（%）", 0, 100, 100, 5, key="md_elig", help="100% 是上限情景：现在国家方法学只覆盖公共建筑围护结构和暖通空调能效提升。") / 100
    mon = c[3].number_input("监测核证成本（万元/年）", 0.0, 10000.0, 0.0, 1.0, key="md_mon")
    c = st.columns(4)
    scope = c[0].segmented_control("减排范围", ["方案内措施", "全路径"], default="方案内措施", key="md_scope",
                                   help="方案内措施：本方案里光伏、储能等设备带来的减碳。全路径：再加上换绿电和用热电气化（它们的成本不在本页现金流里）。") or "方案内措施"
    years = c[1].slider("合同和测算年限（年）", 5, 25, 20, 1, key="md_years")
    gec_use = c[2].toggle("自发自用电量也计绿证收益", value=False, key="md_gecuse", help="自发自用电量现阶段核发绿证但暂不参与交易（二手来源），默认只算上网部分。")
    disc = c[3].number_input("折现率", 0.0, 0.3, float(case.info("discount_rate", 0.06)), 0.005, format="%.3f", key="md_disc")

# ---------------- 收入池（两种模式相同） ----------------
ps = case.park_series("price_elec")
d = b["dispatch"]
w = d["day_type"].map(case.days)
pr_h = np.array([ps[(x, h)] for x, h in zip(d["day_type"], d["hour"])])
pv_use_val = float((w * d["光伏自用"] * pr_h).sum()) / wan                    # 光伏自用电量按发电时刻电价算的节电
arb = float(((w * d["储能放电"] * pr_h).sum() - (w * d["储能充电"] * pr_h).sum())) / wan   # 储能峰谷套利（放电价值减充电成本）
elec_saving = (a["costs"]["电费"] - b["costs"]["电费"]) / wan
try:
    p_exp = float(case.info("price_pv_market", case.info("price_pv_export")))
except KeyError:
    p_exp = 0.0
exp_eff = min(te, cap * tg)                                                    # 受上网比例限制后可以并网的电量
curt = te - exp_eff                                                            # 超限被弃的电量
R_exp = exp_eff * 1000 * p_exp / wan
exp_full = te * 1000 * p_exp / wan
R_use = pv_use_val
# 电费节约里，扣掉光伏自用和余电上网（按原有上网量算）后，剩下的归为储能与调度（峰谷套利、需量等）
R_store = elec_saving - pv_use_val - exp_full
other_saving = sum(a["costs"][k] - b["costs"][k] for k in ("燃气费", "水费", "污水厂运行")) / wan
fin_in = FinanceInputs.from_case(case)
om = annual_savings(a, b, fin_in)["om"] / wan
cp = float(cert_price())
R_cert = (te + (to if gec_use else 0.0)) * cp / wan
if scope == "全路径":
    rm = roadmap(case, a, b)
    rt = rm["table"].reset_index(drop=True)
    cut = float(rt.at[0, "碳排放 t"] - rt.at[3, "碳排放 t"])
    inten0, inten1 = float(rt.at[0, "单位能耗碳排放"]), float(rt.at[3, "单位能耗碳排放"])
else:
    rm = roadmap(case, a, b)
    rt = rm["table"].reset_index(drop=True)
    cut = max(float(a["emis"] - b["emis"]), 0.0)
    inten0, inten1 = float(rt.at[0, "单位能耗碳排放"]), float(rt.at[1, "单位能耗碳排放"])
R_cred = cut * elig * price / wan - mon
cx = {k: float(v) / wan for k, v in b["capex_by_tech"].items() if v and v > 1}
cx_pv, cx_st = cx.get("屋顶光伏", 0.0), cx.get("储能", 0.0)
cx_all = float(b["capex"]) / wan
cx_other = max(cx_all - cx_pv - cx_st, 0.0)
bundle = R_use + R_store + other_saving                                       # 按分成比例分的那一块
pool = {"光伏自用节电": R_use, "储能与调度（峰谷套利、需量等）": R_store, "其他节约（热泵、用水等）": other_saving, "余电上网收入": R_exp, "绿证收益": R_cert, "碳信用收益": R_cred}
total_pool = sum(pool.values())
yrs = np.arange(1, years + 1)

# 各方分配
A_park = {"光伏自用节电": R_use, "储能与调度": R_store, "其他节约": other_saving, "余电上网收入": R_exp, "绿证收益": R_cert, "碳信用收益": R_cred}
B_third = {"光伏自用节电": share * R_use, "储能与调度": share * R_store, "其他节约": share * other_saving, "余电上网收入": sh_exp * R_exp, "绿证收益": sh_cert * R_cert, "碳信用收益": sh_cred * R_cred}
B_park = {k: A_park[k] - B_third[k] for k in A_park}
oa, ob = sum(A_park.values()) - om, sum(B_third.values()) - om                # 投资主体的年净现金流（税前，未扣投资）
pk_b = sum(B_park.values())                                                    # 第三方管理下，园区每年留下的收益
svc = share * bundle                                                           # 园区支付给第三方的“服务费”（分成部分）


def flows(annual, capex_):
    return [-capex_] + [annual] * years


fa, fb = flows(oa, cx_all), flows(ob, cx_all)
ia, ib = irr(fa), irr(fb)
pa_, pb_ = payback(fa), payback(fb)
na, nb = npv(disc, fa), npv(disc, fb)

# ---------------- 结论 ----------------
ui.metrics([
    dict(label="项目年总收入池（万元）", value=f"{total_pool:,.0f}", plain=True, help="两种模式相同：变的是谁拿。"),
    dict(label="模式 A：园区自主，项目收益率（税前）", value=ui.rate(ia), plain=True),
    dict(label="模式 B：第三方，项目收益率（税前）", value=ui.rate(ib), plain=True),
    dict(label="模式 B：园区无需出资，每年留下（万元）", value=f"{pk_b:,.0f}", plain=True),
])
st.warning(f"请看清：模式 B 里第三方出了全部 {cx_all:,.0f} 万元，园区账面“成本”很低，但第三方每年拿走 {sum(B_third.values()):,.0f} 万元（占收入池 {sum(B_third.values()) / total_pool:.0%}），"
           f"持续 {years} 年。园区每年只留下 {pk_b:,.0f} 万元。两种模式的差别是“谁出钱、谁担风险、谁拿钱”，不是发电量。" if total_pool > 0 else "收入池为零，请检查设置。")
st.caption("以下都是税前的简化现金流（不含所得税、增值税、贷款和设备更换），用来比较归属；税后结果见“减碳方案测算”页。")

t1, t2, t3, t4, t5, t6 = st.tabs(["1 光伏", "2 储能", "3 并网限制", "4 碳减排和碳信用", "5 收益和成本分配", "6 投资回报和归属"])

with t1:
    st.markdown("##### 光伏建设与发电收益")
    ui.metrics([dict(label="年发电量（MWh）", value=f"{tg:,.0f}", plain=True), dict(label="光伏投资（万元）", value=f"{cx_pv:,.0f}", plain=True),
                dict(label="自发自用（含存入储能）（MWh）", value=f"{to:,.0f}", plain=True), dict(label="上网（MWh）", value=f"{te:,.0f}", plain=True)])
    st.dataframe(pd.DataFrame([
        {"核算项目": "光伏投资", "园区自主管理": "园区支付", "第三方管理": "第三方支付", "金额": f"{cx_pv:,.0f} 万元"},
        {"核算项目": "发电量", "园区自主管理": "相同资源条件下计算", "第三方管理": "相同资源条件下计算", "金额": f"{tg:,.0f} MWh"},
        {"核算项目": "自用电收益", "园区自主管理": "园区获得节电收益", "第三方管理": f"取决于购电合同价格（这里按第三方分成 {share:.0%}）", "金额": f"{R_use:,.0f} 万元/年"},
        {"核算项目": "余电上网收益", "园区自主管理": "园区获得", "第三方管理": f"通常由第三方获得（这里 {sh_exp:.0%} 归第三方）", "金额": f"{R_exp:,.0f} 万元/年"},
        {"核算项目": "绿证收益", "园区自主管理": "归属取决于绿证权益", "第三方管理": f"取决于合同（这里 {sh_cert:.0%} 归第三方）", "金额": f"{R_cert:,.1f} 万元/年"},
        {"核算项目": "运维成本", "园区自主管理": "园区承担", "第三方管理": "第三方承担或计入服务费", "金额": f"{om:,.0f} 万元/年（含储能等新增运维）"},
    ]), hide_index=True, width="stretch")
    st.caption("光伏自用节电按发电时刻的电价算；上网收入按上网电价和限制后的可并网电量算。关键是发电量产生的现金流归谁。")

with t2:
    st.markdown("##### 储能投资与运行收益")
    stor_cap = float(b["capacities"].loc[b["capacities"]["技术"] == "储能", "容量"].sum()) / 1000
    basic0, basic1 = sum(v["费用"] for v in a["basic"].values()) / wan, sum(v["费用"] for v in b["basic"].values()) / wan
    ui.metrics([dict(label="储能容量（MWh）", value=f"{stor_cap:,.1f}", plain=True), dict(label="储能投资（万元）", value=f"{cx_st:,.0f}", plain=True),
                dict(label="存入储能的光伏电量（MWh）", value=f"{float(flow['存入储能']):,.0f}", plain=True)])
    st.dataframe(pd.DataFrame([
        {"收益类型": "光伏消纳", "具体含义": "储存中午多余光伏电量，减少弃光", "本方案": f"存入储能 {float(flow['存入储能']):,.0f} MWh，弃光 {float(flow['弃电']):,.0f} MWh"},
        {"收益类型": "峰谷套利", "具体含义": "低价充电，高价放电", "本方案": f"放电价值减充电成本约 {arb:,.0f} 万元/年（估算）"},
        {"收益类型": "需量管理", "具体含义": "降低最大需量及相关费用（看当地计费规则）", "本方案": f"基本电费 {basic0:,.0f} → {basic1:,.0f} 万元/年（含光伏和调度的共同作用）"},
        {"收益类型": "并网功率管理", "具体含义": "降低与公共电网交换功率波动", "本方案": "没有量化"},
        {"收益类型": "辅助服务", "具体含义": "满足当地市场准入条件时参与相关交易", "本方案": "没有量化，需当地准入"},
    ]), hide_index=True, width="stretch")
    st.markdown(f"- **自主管理**：园区承担储能投资 {cx_st:,.0f} 万元和衰减风险，但保留全部储能运行收益（本方案“储能与调度”约 {R_store:,.0f} 万元/年）。\n"
                f"- **第三方管理**：第三方承担约定的投资和运维责任，园区根据合同获得电价优惠、服务或收益分成（这里第三方拿 {share:.0%}，约 {share * R_store:,.0f} 万元/年）。")
    st.caption("“储能与调度”是电费节约扣掉光伏自用和余电上网后的余项，里面混着峰谷套利和需量下降，无法完全拆开。")

with t3:
    st.markdown("##### 绿电并网与交易限制")
    r1, r2, r3 = to / tg, (to / tu if tu else 0.0), te / tg
    gdir = to / tu if tu else 0.0
    st.dataframe(pd.DataFrame([
        {"指标": "年自发自用电量 ÷ 总可用发电量", "政策要求": "≥ 60%", "本方案": f"{r1:.0%}", "是否满足": "满足" if r1 >= 0.6 else "不满足"},
        {"指标": "年自发自用电量 ÷ 园区总用电量", "政策要求": "≥ 30%（2030 年前 ≥ 35%）", "本方案": f"{r2:.0%}", "是否满足": "满足" if r2 >= 0.3 else "不满足"},
        {"指标": "年上网电量 ÷ 总可用发电量", "政策要求": f"原则上 ≤ 20%（本页设定 {cap:.0%}）", "本方案": f"{r3:.0%}", "是否满足": "满足" if r3 <= cap + 1e-9 else f"超限，约 {curt:,.0f} MWh 被弃"},
        {"指标": "绿色电力直接供应比例（国家级零碳园区）", "政策要求": "原则上 ≥ 50%", "本方案": f"{gdir:.0%}", "是否满足": "满足" if gdir >= 0.5 else "不满足"},
    ]), hide_index=True, width="stretch")
    st.markdown(f"- 两种模式如果采用相同的多用户并网型绿电直连架构，上面 60%、30%、20% 这些约束**原则上相同**：{'超限的上网电量会被弃，少收入约 ' + format((exp_full - R_exp), ',.0f') + ' 万元/年' if curt > 0 else '本方案没有超限'}。\n"
                "- 变的是并网主体、电费结算主体和交易收益的分配：自主管理由园区项目主责单位结算；第三方管理由第三方主责单位统一结算，收益按合同分配。\n"
                "- 这些是**多用户并网型绿电直连项目**的要求，不是所有第三方光伏项目都自动适用。\n"
                "- 最后一项（50%）和绿电直连的 60%、30% 不是同一个指标，不能混用。本方案没有外购绿电直供，所以它和“自发自用占用电”数值相同。\n"
                "- 上网比例上限由省级主管部门进一步确定，湖北的具体值没有核实到。")

with t4:
    st.markdown("##### 碳减排量与碳信用收益")
    ui.metrics([dict(label="减排前碳排放（吨/年）", value=f"{float(rt.at[0, '碳排放 t']) if scope == '全路径' else float(a['emis']):,.0f}", plain=True),
                dict(label="减排量（吨/年）", value=f"{cut:,.0f}", plain=True), dict(label="年碳信用收益（万元，税前）", value=f"{R_cred:,.0f}", plain=True)])
    st.dataframe(pd.DataFrame([
        {"比较项目": "园区碳排放减少", "自主管理": "按园区核算边界计算", "第三方管理": "同样按园区核算边界计算"},
        {"比较项目": "减排量开发", "自主管理": "园区或授权机构", "第三方管理": "取决于项目产权和合同"},
        {"比较项目": "CCER 申请主体", "自主管理": "符合资格的项目业主", "第三方管理": "符合资格的项目业主"},
        {"比较项目": "CCER 收入", "自主管理": f"园区获得 {R_cred:,.0f} 万元/年", "第三方管理": f"按您的假设归第三方 {sh_cred:.0%}（{sh_cred * R_cred:,.0f} 万元/年），园区 {(1 - sh_cred) * R_cred:,.0f}"},
        {"比较项目": "绿证收益", "自主管理": "取决于绿证权益", "第三方管理": "取决于合同"},
        {"比较项目": "企业绿色用电声明", "自主管理": "按属性归属和核销情况确定", "第三方管理": "同样需要明确属性归属"},
    ]), hide_index=True, width="stretch")
    st.warning("园区的碳排放降低了，不代表园区一定拥有对应的碳信用。这里按您的假设：第三方管理可以获得对应的碳信用。"
               "同一份减排量不能既拿 CCER 又卖绿证。可登记量是上限情景，国家方法学目前只覆盖公共建筑围护结构和暖通空调能效提升。")

with t5:
    st.markdown("##### 经济收益与成本分配（每年，万元，税前）")
    rows = []
    for k in A_park:
        rows.append({"项目": k, "年金额": A_park[k], "自主管理：园区": A_park[k], "第三方管理：园区": B_park[k], "第三方管理：第三方": B_third[k]})
    rows.append({"项目": "运维成本", "年金额": -om, "自主管理：园区": -om, "第三方管理：园区": 0.0, "第三方管理：第三方": -om})
    tot = pd.DataFrame(rows)
    tot.loc[len(tot)] = {"项目": "合计（年净）", "年金额": tot["年金额"].sum(), "自主管理：园区": tot["自主管理：园区"].sum(), "第三方管理：园区": tot["第三方管理：园区"].sum(), "第三方管理：第三方": tot["第三方管理：第三方"].sum()}
    st.dataframe(tot, hide_index=True, width="stretch", column_config={c_: st.column_config.NumberColumn(format="%.1f") for c_ in tot.columns if c_ != "项目"})
    st.caption(f"分成规则：自用节电、储能和其他节约按第三方 {share:.0%} 分；余电上网 {sh_exp:.0%}、绿证 {sh_cert:.0%}、碳信用 {sh_cred:.0%} 归第三方；运维成本模式 B 由第三方承担。上面的比例都在页面上方可以改。")

with t6:
    st.markdown("##### 投资回报与收益归属：两本账")
    st.markdown("**账本 A：园区视角——园区采用这种模式后，实际获得了什么？**")
    inten = inten1
    led_a = pd.DataFrame([
        {"指标": "园区光伏节电收益", "自主管理": R_use, "第三方管理": (1 - share) * R_use},
        {"指标": "园区购电成本下降（自用节电+储能与调度）", "自主管理": R_use + R_store, "第三方管理": (1 - share) * (R_use + R_store)},
        {"指标": "储能收益分成", "自主管理": R_store, "第三方管理": (1 - share) * R_store},
        {"指标": "余电上网收益", "自主管理": R_exp, "第三方管理": B_park["余电上网收入"]},
        {"指标": "绿证收益", "自主管理": R_cert, "第三方管理": B_park["绿证收益"]},
        {"指标": "碳信用收益", "自主管理": R_cred, "第三方管理": B_park["碳信用收益"]},
        {"指标": "第三方服务费用（分成部分）", "自主管理": 0.0, "第三方管理": -svc},
        {"指标": "运维成本", "自主管理": -om, "第三方管理": 0.0},
        {"指标": "园区自身投资（一次性）", "自主管理": -cx_all, "第三方管理": 0.0},
        {"指标": "园区年净现金流（不含一次性投资）", "自主管理": oa, "第三方管理": pk_b},
    ])
    st.dataframe(led_a, hide_index=True, width="stretch", column_config={"自主管理": st.column_config.NumberColumn(format="%.1f"), "第三方管理": st.column_config.NumberColumn(format="%.1f")})
    st.caption(f"园区单位能耗碳排放：两种模式相同，{inten0:.2f} → {inten:.2f}（吨二氧化碳/吨标煤）。表中“购电成本下降”“光伏节电”“储能分成”是同一笔钱的不同切法，不要加总；第三方管理列里，服务费是分成部分，已经从上面几行里扣除，只在单独一行显示。")
    st.markdown("**账本 B：项目视角——光伏、储能和绿电项目本身有没有投资价值？**")
    led_b = pd.DataFrame([
        {"指标": "光伏投资 CAPEX", "自主管理（园区）": cx_pv, "第三方管理（第三方）": cx_pv},
        {"指标": "储能投资 CAPEX", "自主管理（园区）": cx_st, "第三方管理（第三方）": cx_st},
        {"指标": "其他投资", "自主管理（园区）": cx_other, "第三方管理（第三方）": cx_other},
        {"指标": "年发电和自用收入（光伏自用节电）", "自主管理（园区）": A_park["光伏自用节电"], "第三方管理（第三方）": B_third["光伏自用节电"]},
        {"指标": "年售电收入（余电上网）", "自主管理（园区）": A_park["余电上网收入"], "第三方管理（第三方）": B_third["余电上网收入"]},
        {"指标": "储能运营收益", "自主管理（园区）": A_park["储能与调度"], "第三方管理（第三方）": B_third["储能与调度"]},
        {"指标": "其他节约", "自主管理（园区）": A_park["其他节约"], "第三方管理（第三方）": B_third["其他节约"]},
        {"指标": "绿证收入（权益持有人）", "自主管理（园区）": A_park["绿证收益"], "第三方管理（第三方）": B_third["绿证收益"]},
        {"指标": "碳信用收入（符合资格的项目业主）", "自主管理（园区）": A_park["碳信用收益"], "第三方管理（第三方）": B_third["碳信用收益"]},
        {"指标": "运维成本", "自主管理（园区）": -om, "第三方管理（第三方）": -om},
        {"指标": "年净现金流", "自主管理（园区）": oa, "第三方管理（第三方）": ob},
    ])
    st.dataframe(led_b, hide_index=True, width="stretch", column_config={c_: st.column_config.NumberColumn(format="%.1f") for c_ in led_b.columns if c_ != "指标"})
    ui.metrics([
        dict(label=f"自主管理：投资回收期", value=ui.years(pa_).replace(" 年", "") if pa_ != float("inf") else "无法回收", plain=True),
        dict(label="自主管理：项目收益率（税前）", value=ui.rate(ia), plain=True),
        dict(label=f"自主管理：净现值（折现率 {disc:.1%}，万元）", value=f"{na:,.0f}", plain=True),
    ])
    ui.metrics([
        dict(label="第三方管理：第三方投资回收期", value=ui.years(pb_).replace(" 年", "") if pb_ != float("inf") else "无法回收", plain=True),
        dict(label="第三方管理：第三方项目收益率（税前）", value=ui.rate(ib), plain=True),
        dict(label=f"第三方管理：第三方净现值（折现率 {disc:.1%}，万元）", value=f"{nb:,.0f}", plain=True),
    ])
    # 累计净现金流对比
    cum_a, cum_b = np.cumsum(fa) , np.cumsum(fb)
    cum_pk = np.cumsum([0.0] + [pk_b] * years)
    fig = go.Figure([go.Scatter(x=list(range(years + 1)), y=cum_a, name="自主管理：园区累计", mode="lines", line=dict(color=ui.BLUE, width=2)),
                     go.Scatter(x=list(range(years + 1)), y=cum_b, name="第三方管理：第三方累计", mode="lines", line=dict(color=ui.ORANGE, width=2)),
                     go.Scatter(x=list(range(years + 1)), y=cum_pk, name="第三方管理：园区累计（无需出资）", mode="lines", line=dict(color=ui.AQUA, width=2, dash="dot"))])
    fig.add_hline(y=0, line=dict(color=ui.AXIS, width=1))
    fig.update_xaxes(title="年", dtick=2)
    ui.chart(fig, 340, unit="累计净现金流，万元（税前，不折现）", key="md_cum")
    if ob > 0 and pk_b > 0 and pa_ != float("inf"):
        st.markdown(f"**怎么读**：模式 B 里园区每年稳拿 {pk_b:,.0f} 万元、不用出 {cx_all:,.0f} 万元，看起来很划算；但同样的项目在模式 A 里园区每年能拿 {oa:,.0f} 万元，"
                    f"{ui.years(pa_)}回本，之后全部是自己的。模式 B 是用“少赚”换“不出资、不担风险、不管运营”；第三方则用长期的分成、余电上网、绿证和碳信用收回投资。")
