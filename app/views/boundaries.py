import plotly.graph_objects as go
import streamlit as st

import ui
from parkopt.boundaries import UNKNOWN, boundaries

case, _ = ui.ctx()
ui.header("碳排放归谁", "同一份用能数据，园区、运营方、企业三种算法，总数对得上")
res = ui.scenarios()
when = st.segmented_control("看哪个时点", ["现在", "投资方案后"], default="现在", key="bd_when") or "现在"
b = boundaries(case, res[ui.S0 if when == "现在" else ui.S3])
op = b["operator"]
own = op["范围 1（燃料和甲烷）"] + op["范围 2（外购电）"]

ui.metrics([
    dict(label="园区一共（吨/年）", value=f"{b['total']:,.0f}"),
    dict(label="运营方自己的，范围 1 和 2", value=f"{own:,.0f}"),
    dict(label="租户的，范围 3 第 13 类", value=f"{op['范围 3 第 13 类（租户）']:,.0f}"),
    dict(label="独立企业的，不归运营方", value=f"{op['独立企业，不归运营方']:,.0f}"),
])
if max(abs(b[k]) for k in ("gap_operator", "gap_enterprise", "gap_model")) < 1:
    st.success("三种算法的合计一致，没有漏算，也没有重复算。")
else:
    st.error("三种算法的合计对不上，请检查数据。")
if op["控制权未确认"] > 0:
    st.warning(f"有 {op['控制权未确认']:,.0f} 吨还不知道归谁。请在 sites 表的 control 列填：运营方、租户或独立企业。")

st.subheader("三种算法并排看")
e = b["enterprise"]
parts = {"园区边界": {"燃气": b["table"]["燃气"].sum(), "外购电": b["table"]["外购电"].sum(), "甲烷": b["table"]["甲烷"].sum()},
         "运营方边界": {k: v for k, v in op.items() if v > 0}, "企业边界": dict(zip(e["企业"], e["分摊后"]))}
for (name, p), c in zip(parts.items(), st.columns(3, gap="medium")):
    with c:
        st.markdown(f"#### {name}")
        items = sorted(p.items(), key=lambda kv: kv[1])
        fig = go.Figure(ui.bar([k for k, _ in items], [v for _, v in items], name, horizontal=True, text=[f"{v:,.0f}" for _, v in items]))
        fig.update_xaxes(visible=False, range=[0, max(p.values()) * 1.35])
        fig.update_layout(bargap=0.45)
        ui.chart(fig, 300, legend=False, unit="吨二氧化碳当量/年", key=f"bd_{name}")

st.subheader("每家企业的账")
ui.table(e, 0)
with st.expander("怎么算的"):
    st.markdown(f"""
- **园区边界：** 围墙内的燃气、外购电和污水厂甲烷全部计入。电力用省级平均因子，和申报国家级零碳园区的口径不同，申报看“零碳园区核算”页。
- **运营方边界：** 运营方控制的设施算范围 1 和 2。出租的厂房由租户控制用能，算范围 3 第 13 类。自有厂房的独立企业不是运营方的租赁资产，单独列出。
- **企业边界：** 每家自己的燃气和外购电，加上按污水量分摊的公共污水厂排放。按污水量分摊是本平台的约定，标准没有规定。
- **{UNKNOWN}的** 单独列出，不替客户判断。制冷剂、车辆等待填项目还没有计入。
- 依据：GHG Protocol 企业标准、范围 3 标准第 13 类、ISO 14064-1。
""")
    if ui.is_demo():
        st.markdown("- 示范园区里谁是租户、谁由运营方管，都是假设。")
