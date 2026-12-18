import plotly.graph_objects as go
import streamlit as st

import ui
from parkopt.zerocarbon import params, roadmap

case, _ = ui.ctx()
ui.header("零碳园区核算", "按国家级零碳园区的核算方法，算现在差多少、怎么达标")
res = ui.scenarios()
rm = roadmap(case, res[ui.S0], res[ui.S3])
t, b, p = rm["table"], rm["base"], rm["plan"]
last = t.iloc[-1]

ui.metrics([
    dict(label="现在，吨CO₂/吨标准煤", value=f"{b['intensity']:.2f}"),
    dict(label="投资方案后", value=f"{p['intensity']:.2f}", delta=f"{p['intensity'] - b['intensity']:.2f}", delta_color="inverse"),
    dict(label="国家目标", value=f"≤ {rm['target']:.1f}"),
    dict(label="全年碳排放，现在（吨）", value=f"{b['co2']:,.0f}"),
])
if b["tce"] < 2e5:
    st.info(f"本园区年能耗 {b['tce'] / 1e4:.1f} 万吨标准煤。国家目标针对 20 万吨以上的园区，这里按 {rm['target']:.1f} 作参考。")

st.subheader("达标路径")
fig = go.Figure(ui.bar(t["步骤"], t["单位能耗碳排放"], color=ui.BLUE, text=[f"{v:.2f}" for v in t["单位能耗碳排放"]], digits=2))
fig.add_hline(y=rm["target"], line=dict(color=ui.GREEN, width=2, dash="dash"), annotation_text=f"目标 {rm['target']:.1f}", annotation_position="top right")
ui.chart(fig, 320, legend=False, unit="吨CO₂/吨标准煤", key="zc_path")
show = t.copy()
show["年成本变化 万元"], show["投资 万元"] = show.pop("年成本变化 元") / 1e4, show.pop("投资 元") / 1e4
ui.table(show[["步骤", "单位能耗碳排放", "碳排放 t", "能耗 tce", "投资 万元", "年成本变化 万元", "说明"]], 2)
note = "每一步的成本都是相对上一步的变化，负数表示省钱。后两步是估算，不是优化结果：绿电只算环境溢价；"
if rm["last"] == "heat":
    note += (f"用热电气化按热泵 {case.info('steam_hp_capex', 4000):,.0f} 元/kW，如果按国外报价 {case.info('steam_hp_capex_high', 12000):,.0f} 元/kW，"
             f"投资是 {rm['capex_high'] / 1e4:,.0f} 万元，年成本变化 {rm['cost_high'] / 1e4:+,.0f} 万元。")
elif rm["last"] == "district":
    note += f"供暖电气化按空气源热泵能效比 {params()['bldg_hp_cop']:g} 计算，没有扣减热费。"
else:
    note += "车辆电动化只比较油费和电费，没有算换车和充电桩的投资。"
st.caption(note)
if not rm["reached"]:
    st.warning("做完以上几步仍达不到目标，需要处理工业过程、燃油等其他排放。")
share = p["pv"] / (p["pv"] + p["grid"]) if p["pv"] + p["grid"] else 0
if share < 0.5:
    st.warning(f"官方要求绿电直接供应比例原则上不低于 50%。投资方案后，屋顶光伏自用占用电的 {share:.0%}，只买绿证不够，要多装光伏或做绿电直连，见“余电怎么用”页。")

st.subheader("国家指标")
plan_first = st.segmented_control("看哪个时点", ["投资方案后", "现在"], default="投资方案后", key="zc_when") or "投资方案后"
a = p if plan_first == "投资方案后" else b
ind = a["indicators"].copy()


def verdict(r):
    if r["数值"] != r["数值"] or r["数值"] is None:
        return "缺数据"
    return "达标" if (r["数值"] <= r["目标"] if r["方向"] == "≤" else r["数值"] >= r["目标"]) else "未达标"


ind["结果"] = ind.apply(verdict, axis=1)
ind["目标值"] = [f"{r['方向']} {r['目标']:g}" if r["目标"] == r["目标"] and r["目标"] is not None else r["方向"] for _, r in ind.iterrows()]
ui.table(ind[["类型", "指标", "数值", "目标值", "单位", "结果", "说明"]], 2)

st.subheader("排放源清单")
st.markdown(f"国家口径共 {a['official_total']} 类，{a['official_done']} 类已经算清或确认不涉及。"
            f"甲烷、氧化亚氮和制冷剂另计 **{a['other_ghg']:,.0f} 吨**二氧化碳当量，不进入核心指标。")
d = a["table"].rename(columns={"group": "类别", "name_zh": "项目", "scope": "口径", "status": "状态", "activity": "活动量", "unit": "单位", "co2_t": "二氧化碳 t",
                               "co2e_t": "二氧化碳当量 t", "tce": "折标煤 t", "method": "算法", "data_needed": "需要的数据", "source": "数据来源"})
for tab, scope in zip(st.tabs(["国家口径", "自愿披露", "引导指标"]), ["官方", "扩展", "指标"]):
    with tab:
        cols = ["类别", "项目", "状态", "活动量", "单位"] + (["二氧化碳 t", "折标煤 t"] if scope == "官方" else ["二氧化碳当量 t"] if scope == "扩展" else [])
        ui.table(d[d["口径"] == scope][cols + ["算法", "需要的数据", "数据来源"]], 1)
st.caption("待填的项目在填报模板的 accounting 工作表里填写。")
with st.expander("核算口径"):
    st.markdown("""
- 依据：发改环资〔2025〕910 号，附件 3（指标体系）和附件 4（核算方法）。
- 只算二氧化碳，范围是能源活动加工业过程。
- 外购电按全国化石电力因子 0.8325 千克/千瓦时；直供绿电、绿电交易和绿证电量按 0。其他页面用的是省级平均电力因子，所以那里的碳排放较低。
- 外购热力缺省值 0.11 吨/吉焦。
- 电力按等价值折标煤。官方没有给系数，这里用全国供电煤耗 305.4 克/千瓦时（2025 年 1–9 月）。
- 官方没有定义“清洁能源”，这里只算光伏、沼气和绿电，不算天然气。
""")
