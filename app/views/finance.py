from dataclasses import replace

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui
from parkopt.finance import emc_breakeven, evaluate, policy_effects

case, key = ui.ctx()
ui.header("投资收益测算", "算上税、贷款和补贴以后，投资方实际能拿到多少")
res = ui.scenarios()

c = st.columns([3, 2], vertical_alignment="bottom")
mode = c[0].segmented_control("谁来投资", list(ui.MODES), format_func=ui.MODES.get, default="owner", key="fin_mode") or "owner"
name = c[1].selectbox("投资方案", [ui.S3, ui.S2, ui.S1], format_func=ui.SHORT.get, key="fin_scenario")
emc = mode == "emc"
d = ui.finance_inputs(mode)          # 上次在本页设过的值；没设过就用案例数据


def wid(field: str, value):
    """控件初值只设一次；项目和投资方换了就换一组控件。"""
    k = f"fin_{mode}_{field}_{key[0][:8]}"
    st.session_state.setdefault(k, value)
    return k


def pct(box, label, field, hi, step=0.5, help=None):
    return box.number_input(label, 0.0, hi, step=step, format="%.2f", key=wid(field, round(getattr(d, field) * 100, 4)), help=help) / 100


with st.expander("测算条件", icon=":material/tune:", expanded=True):
    a = st.columns(4)
    v = {"cit_rate": pct(a[0], "所得税税率 %", "cit_rate", 25.0, 1.0, "一般企业 25%，高新技术企业 15%。"),
         "loan_rate": pct(a[1], "贷款年利率 %", "loan_rate", 15.0, 0.1,
                          "默认取五年期以上 LPR。2026 年 9 月新发放企业贷款平均利率为 2.96%，以银行报价为准。"),
         "debt_ratio": pct(a[2], "贷款占投资 %", "debt_ratio", 90.0, 5.0),
         "loan_years": a[3].number_input("贷款期限（年）", 1, 20, key=wid("loan_years", int(d.loan_years)), help="等额本金。")}
    a = st.columns(4)
    if emc:
        v["emc_years"] = a[0].number_input("合同年限", 2, 25, key=wid("emc_years", int(d.emc_years)))
        v["emc_share"] = pct(a[1], "服务方分成 %", "emc_share", 100.0, 5.0)
        v["equity_hurdle"] = pct(a[2], "资本金要求收益率 %", "equity_hurdle", 30.0, 0.5, "用来反推最低分成比例。")
    else:
        v["years"] = a[0].number_input("测算年限", 5, 30, key=wid("years", int(d.years)), help="期内寿命到期的设备按原价更换。")
    st.markdown("**政策优惠**　:gray[默认不计入：需要申报、即将到期，或者各地执行口径不一]")
    a = st.columns(4, vertical_alignment="bottom")
    v["grant_rate"] = a[0].selectbox("投资补助", [0.0, 0.15, 0.20], key=wid("grant_rate", d.grant_rate),
                                     format_func={0.0: "不计入", 0.15: "15%（设备更新国债）", 0.20: "20%（节能降碳专项）"}.get,
                                     help="竞争申报，不保证拿到；两项不能重复申请。已完工项目不支持。")
    v["interest_subsidy"] = 0.015 if a[1].toggle(
        "贷款贴息 1.5 个百分点", key=wid("subsidy", d.interest_subsidy > 0),
        help="最多 2 年。现行政策实施到 2026-12-31，是否延长未定。") else 0.0
    v["one_off_deduction"] = a[2].toggle("设备一次性扣除", key=wid("one_off", d.one_off_deduction),
                                         help="只适用于单价不超过 500 万元、2027 年底前购进的设备。这里按全部投资计算，是上限。")
    v["credit_base"] = a[3].number_input(
        "可抵免的专用设备（万元）", 0.0, step=50.0, key=wid("credit", d.credit_base / 1e4),
        help="投资额的 10% 抵免所得税。目录里有热交换器、工业锅炉、优于 1 级能效的水（地）源热泵等，没有光伏和储能。按实际采购清单填。") * 1e4
    if emc:
        a = st.columns(2)
        v["emc_holiday"] = a[0].toggle("目录内项目三免三减半", key=wid("holiday", d.emc_holiday),
                                       help="余热热泵、工业废水处理在 2021 年版目录里。热泵能效须达到 2 级以上并通过验收。")
        v["pv_holiday"] = a[1].toggle("光伏也享受三免三减半", key=wid("pv_holiday", d.pv_holiday), disabled=not v["emc_holiday"],
                                      help="备案制分布式光伏能否享受，各地税务机关口径不一，已有补税案例。先取得主管税务机关的书面意见。")

inp = replace(d, **v)
ui.store(f"fin_{mode}", inp)
try:
    r = evaluate(case, res[ui.S0], res[name], inp)
except ValueError as e:
    st.info(str(e))
    st.stop()

wan = 1e4
ui.metrics([
    {"label": "项目收益率（税后）", "value": ui.rate(r["irr_post"]), "help": f"全部投资口径，不考虑贷款。税前 {ui.rate(r['irr_pre'])}。"},
    {"label": "资本金收益率（税后）", "value": ui.rate(r["irr_equity"]), "help": "只看投资方自己掏的钱，已扣除贷款本息。"},
    {"label": "税后净现值 万元", "value": f"{r['npv_post'] / wan:,.0f}", "help": f"折现率 {inp.discount_rate:.1%}。"},
    {"label": "税后回收期 年", "value": ui.years(r["payback_post"]).replace(" 年", ""),
     "help": f"从投产算起。考虑资金时间价值后为 {ui.years(r['payback_dynamic'])}。"},
    {"label": "最低偿债倍数", "value": "—" if r["dscr_min"] is None else f"{r['dscr_min']:.2f}",
     "help": "还款期内，当年可用于还款的现金 ÷ 当年应还本息的最小值。低于 1 就还不上，银行通常要求 1.2 以上。"},
])
gap = (r["saving_gross"] - r["saving_net"]) / wan
st.markdown(
    f"总投资 {r['capex'] / wan:,.0f} 万元（不含税），其中贷款 {r['loan'] / wan:,.0f} 万元；投资方自己出 {r['equity'] / wan:,.0f} 万元，"
    f"含先垫付的进项税 {r['vat_in'] / wan:,.0f} 万元。能源和水费账单每年少 {r['saving_gross'] / wan:,.0f} 万元，"
    f"扣掉其中本来就能抵扣的增值税 {gap:,.0f} 万元，真实节约 {r['saving_net'] / wan:,.0f} 万元。")
if emc:
    st.markdown(f"合同期内，用能企业第一年净得 **{r['client_saving'] / wan:,.0f} 万元**，不用出资也不承担运维；期满后设备和全部节约归企业。")
    if r["irr_equity"] is None or r["irr_equity"] < inp.equity_hurdle:
        st.warning("按这组条件，服务方达不到要求的收益率。可以延长合同或提高分成。")

flow = r["flow"]
st.markdown("#### 投资方的现金流")
fig = go.Figure([
    ui.bar(flow["年"], flow["资本金净现金流"] / wan, "当年净现金流", ui.BLUE),
    go.Scatter(x=flow["年"], y=flow["累计"] / wan, name="累计", mode="lines+markers", line=dict(color=ui.ORANGE, width=2),
               marker=dict(size=8, line=dict(color=ui.SURFACE, width=2)), hovertemplate="%{y:,.0f} 万元")])
fig.update_traces(hovertemplate="%{y:,.0f} 万元", selector=dict(type="bar"))
fig.update_layout(hovermode="x unified", bargap=0.4)
fig.update_xaxes(dtick=1 if r["years"] <= 12 else 2, title="年（0 为投资年）")
fig.add_hline(y=0, line=dict(color=ui.AXIS, width=1))
ui.chart(fig, 360, unit="万元，扣除贷款本息和所得税后", key="fin_flow")
with st.expander("逐年明细（万元）"):
    show = flow.copy()
    show[[x for x in show if x != "年"]] /= wan
    ui.table(show.loc[:, (show != 0).any()], 0)

if emc:
    st.markdown("#### 合同怎么定")
    st.caption(f"服务方资本金收益率要达到 {inp.equity_hurdle:.1%}，至少要分多少节约。空白表示分走全部节约也达不到。")
    be = emc_breakeven(case, res[ui.S0], res[name], inp, sorted({5, 6, 8, 10, 12, 15, int(inp.emc_years)}))
    be["用能企业最多可留 %"] = 100 - be["服务方最低分成 %"]
    ui.table(be)

st.markdown("#### 每项政策值多少")
st.caption("在当前条件上单独改变一项，看收益变化。已经打开的项目变化为 0。")
ui.table(policy_effects(case, res[ui.S0], res[name], inp), 2)

st.markdown("#### 政策和参数依据")
ref = ui.finance_reference()
st.dataframe(ref, hide_index=True, width="stretch", placeholder="—", column_config={
    "原文": st.column_config.LinkColumn(display_text="打开", width="small"), "说明": st.column_config.TextColumn(width="large"),
    "可信度": st.column_config.TextColumn(width="small", help="A 官方原文，B 可靠二手，C 估算或有争议")})
with st.expander("计算口径"):
    st.markdown("""
- 价格不随时间上涨；节约额每年按固定比例衰减。测算期末不计设备残值。
- 用能企业按一般纳税人处理，能源和水的进项税可以抵扣，所以节约按不含税价计算。按简易办法计税的企业，实际节约会更高。
- 设备造价按不含税价处理。企业自投假设第一年就能抵完投资的进项税，并且有其他利润可以抵亏损；服务公司只用本项目的收入抵扣，亏损最多结转 5 年。
- 服务公司按税法最低年限折旧；合同期更短时，在合同期内提完。期满无偿移交的税务处理需请税务师确认。
- 企业自己用掉的再生水、沼气和余热不产生对外销售，所以没有计增值税即征即退。
- 结果用于方案比选，不构成税务意见或投资建议。
""")
