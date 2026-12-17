import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui
from report import build_report
from screen import build

case, _ = ui.ctx()
ui.header("项目总览", f"{st.session_state['_project']}：{len(case.enterprises)} 个用能单位联合优化的推荐方案")
res = ui.scenarios()
h, best = ui.headline(res), res[ui.S3]
st.iframe(build(case, res[ui.S0], best, st.session_state["_project"], ui.is_demo(), mini=True), height=440)

if h["net"] <= 0 or h["invest"] < 1:
    st.info("按当前数据，没有找到比现状更省钱的投资方案。")
else:
    st.subheader(f"投资 {h['invest']:,.0f} 万元，每年少支出 {h['cash']:,.0f} 万元，约 {ui.years(h['payback'])}收回")

ui.metrics([
    dict(label="总投资（万元）", value=f"{h['invest']:,.0f}"),
    dict(label="静态回收期", value=ui.years(h["payback"]),
         help="总投资 ÷ 每年减少的现金支出（能源、水、污水处理费减去新增运维）。未计税收、补贴和融资成本，税后结果见“投资收益测算”。"),
    dict(label="碳排放（t/年）", value=f"{best['emis']:,.0f}", delta=f"{-h['co2_pct']:.1%} 较现状", delta_color="inverse"),
    dict(label="新鲜水（万m³/年）", value=f"{best['water'] / 1e4:,.1f}", delta=f"{-h['water_pct']:.1%} 较现状",
         delta_color="inverse"),
])

left, right = st.columns([3, 2], gap="large")
with left:
    st.markdown("#### 园区布局与共建管网")
    ui.chart(ui.park_map(case, best), 400, key="map")
    st.caption("鼠标停在站点上可看该处的新增设备。位置按坐标示意，管线按直线绘制。")
with right:
    st.markdown("#### 钱投在哪里")
    inv = pd.Series(best["capex_by_tech"]).div(1e4)
    inv = inv[inv > 0.1].sort_values()
    if len(inv):
        fig = go.Figure(ui.bar(inv.index, inv.values, "投资", horizontal=True, text=[f"{v:,.0f}" for v in inv]))
        fig.update_xaxes(visible=False, range=[0, inv.max() * 1.2])
        fig.update_layout(bargap=0.5)
        ui.chart(fig, 400, legend=False, unit="万元", key="invest")

st.markdown("#### 交付物")
st.markdown("报告包含推荐方案、四个情景对比、分企业台账和数据可信度。本次会话里算过的敏感性分析和成本分摊也会写进去。")
st.download_button("下载 Word 报告",
                   build_report(case, res, h, ui.stored("tornado"), ui.stored("alloc"), ui.is_demo(),
                                [ui.finance_inputs(m) for m in ui.MODES]),
                   file_name=f"{st.session_state['_project']}_优化方案报告.docx", type="primary", icon=":material/download:")
