from dataclasses import replace

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui
from parkopt.finance import emc_breakeven, evaluate, irr, payback, policy_effects
from parkopt.zerocarbon import roadmap

case, key = ui.ctx()
ui.header("减碳方案测算", "算上税、贷款和补贴以后，投资方实际能拿到多少")
st.caption("**本页口径**：税后——含所得税、增值税、贷款、补助和三免三减半；模式 B（第三方）只按“年真实节约 × 分成比例 × 合同年限”简化，不拆光伏和储能，也不管并网比例限制。"
           "六个核算模块、并网准入比例、绿证和碳信用的归属、园区和项目两本账，见“运营模式对比”页（那里是税前的简化口径）。两页的第三方收益率不会相同。")
res = ui.scenarios()

c = st.columns([3, 2], vertical_alignment="bottom")
mode = c[0].segmented_control("谁来投资", list(ui.MODES), format_func=ui.MODES.get, default="owner", key="fin_mode") or "owner"
name = c[1].selectbox("减碳方案", [ui.S3, ui.S2, ui.S1], format_func=ui.SHORT.get, key="fin_scenario")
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
st.caption("以上收益率不含碳信用；含碳信用的结果见下面“碳信用收益”。")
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
st.markdown("#### 碳信用收益（估算）")
st.caption("把本方案的碳减排折成信用收入。默认“全部减排都能登记”，是**上限情景**：国家方法学目前只覆盖公共建筑围护结构和暖通空调能效提升，"
           "光伏、绿电、储能都不在内，真能登记的会少得多。数字仅供估算，不是可签发的信用。")
_ref = pd.read_csv(ui.ROOT / "data" / "reference" / "emission_factors_carbon_prices.csv", encoding="utf-8-sig").set_index("param_id")["value"]
_p0 = float(_ref.get("price_ccer_2025_avg", 70.76))
_k = f"{mode}_{key[0][:8]}"
cc = st.columns(4)
price = cc[0].number_input("信用价格（元/吨）", 0.0, 1000.0, _p0, 5.0, key=f"cr_price_{_k}", help="默认：CCER 2025 年成交均价（生态环境部）。")
elig = cc[1].slider("可登记的减排比例", 0, 100, 100, 5, format="%d%%", key=f"cr_elig_{_k}", help="100% 是上限情景。") / 100
mon = cc[2].number_input("监测核证成本（万元/年）", 0.0, 10000.0, 0.0, 1.0, key=f"cr_mon_{_k}", help="审定、核查、监测、登记费用；暂无可靠数字，默认 0，请自行填写。")
own = cc[3].slider("归项目方的比例", 0, 100, 100, 5, format="%d%%", key=f"cr_own_{_k}", help="合同约定，没有规则自动给平台。") / 100
scope = st.segmented_control("减排范围", ["全路径", "方案内措施"], default="全路径", key=f"cr_scope_{_k}",
                             help="全路径：节能回用、换绿电、用热电气化三步的全部减碳（和大屏、减碳节水路径页一致）。方案内措施：只算本页投资方案里的设备带来的减碳（模型口径）。") or "全路径"
if scope == "全路径":
    _rt = roadmap(case, res[ui.S0], res[ui.S3])["table"].reset_index(drop=True)
    e0, e1 = float(_rt.at[0, "碳排放 t"]), float(_rt.at[3, "碳排放 t"])
    extra = (float(_rt.at[2, "年成本变化 元"]) + float(_rt.at[3, "年成本变化 元"])) / wan
    st.caption(f"全路径里的换绿电和用热电气化，每年还要多花（或少花）{extra:,.0f} 万元，这笔钱不在下面的现金流里，看信用收益时请一起考虑。")
else:
    e0, e1 = float(res[ui.S0]["emis"]), float(res[name]["emis"])
cut = max(e0 - e1, 0.0)
credit_pre = (cut * elig * price / wan - mon) * own                 # 万元/年，税前
credit_post = credit_pre * (1 - inp.cit_rate)                       # 万元/年，按所得税率扣税
eq0 = [float(v) for v in flow["资本金净现金流"]]
eq1 = [v + (credit_post * wan if i > 0 else 0.0) for i, v in enumerate(eq0)]
pb0, pb1 = payback(eq0), payback(eq1)
ui.metrics([
    dict(label="减排前（现状）碳排放 t/年", value=f"{e0:,.0f}", plain=True),
    dict(label="减排后碳排放 t/年", value=f"{e1:,.0f}", plain=True, delta=f"-{(cut / e0 if e0 else 0):.0%}"),
    dict(label="年碳信用收益（税前，万元）", value=f"{credit_pre:,.1f}", plain=True),
    dict(label="占年真实节约", value=f"{credit_pre / (r['saving_net'] / wan):.1%}" if r["saving_net"] else "—", plain=True),
])
ui.metrics([
    dict(label="资本金收益率：不含信用", value=ui.rate(irr(eq0)), plain=True),
    dict(label="资本金收益率：含信用", value=ui.rate(irr(eq1)), plain=True),
    dict(label="税后回收期：不含信用", value=ui.years(pb0).replace(" 年", ""), plain=True),
    dict(label="税后回收期：含信用", value=ui.years(pb1).replace(" 年", ""), plain=True),
])

st.markdown("#### 投资方的现金流")
yrs = flow["年"]
credit_year = [0.0 if y == 0 else credit_post for y in yrs]
cum0 = pd.Series(eq0).cumsum() / wan
cum1 = pd.Series(eq1).cumsum() / wan
from plotly.subplots import make_subplots
fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.65, 0.35], vertical_spacing=0.1)
fig.add_trace(ui.bar(yrs, flow["资本金净现金流"] / wan, "当年净现金流（不含信用）", ui.BLUE), row=1, col=1)
fig.add_trace(go.Scatter(x=yrs, y=cum0, name="累计（不含碳信用）", mode="lines+markers", line=dict(color=ui.ORANGE, width=2),
                         marker=dict(size=7, line=dict(color=ui.SURFACE, width=2))), row=1, col=1)
fig.add_trace(go.Scatter(x=yrs, y=cum1, name="累计（含碳信用）", mode="lines+markers", line=dict(color=ui.AQUA, width=2),
                         marker=dict(size=7, line=dict(color=ui.SURFACE, width=2))), row=1, col=1)
fig.add_trace(ui.bar(yrs, credit_year, "每年碳信用收益（税后）", ui.YELLOW), row=2, col=1)
fig.update_traces(hovertemplate="%{y:,.0f} 万元")
fig.update_layout(hovermode="x unified", bargap=0.4)
fig.update_xaxes(dtick=1 if r["years"] <= 12 else 2, title="年（0 为投资年）", row=2, col=1)
fig.update_yaxes(title_text="累计现金流，万元", row=1, col=1)
fig.update_yaxes(title_text="碳信用，万元/年", row=2, col=1)
fig.add_hline(y=0, line=dict(color=ui.AXIS, width=1), row=1, col=1)
ui.chart(fig, 560, unit="上图：扣除贷款本息和所得税后；下图：碳信用税后收入（两个量级不同，所以分成上下两幅，共用横轴）", key="fin_flow")
st.caption("园区自主管理和第三方管理的对比（六个核算模块、两本账），见“运营模式对比”页。")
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
