import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui
from report import build_report
from screen import TEMPLATE, build

case, key = ui.ctx()
ui.header("项目总览", f"{st.session_state['_project']}：{len(case.enterprises)} 个用能单位联合优化的推荐方案。下方是数字大屏，按 F 全屏，数字键 1–4 切换阶段")
res = ui.scenarios()
h, best = ui.headline(res), res[ui.S3]
title = st.session_state["_project"]


@st.cache_data(show_spinner="正在生成大屏…", max_entries=8)
def _html(_case, _res, key, title, demo, brand, fin):
    return build(_case, _res[ui.S0], _res[ui.S3], title, demo, brand, fin)


html = _html(case, res, (key, repr(ui.finance_inputs("owner")), TEMPLATE.stat().st_mtime_ns, st.session_state.get("_basis")), title, ui.is_demo(), ui.BRAND["name"], ui.finance_inputs("owner"))
if h["net"] <= 0 or h["invest"] < 1:
    st.info("按当前数据，没有找到比现状更省钱的投资方案。")
st.iframe(html, height=900)
st.caption("曲线是典型日的模拟值，不是实时监测数据。接入电表、水表以后才能显示实时值。静态回收期 = 总投资 ÷ 每年减少的现金支出，税后结果见“投资收益测算”。")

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
st.markdown("大屏文件下载后双击即可打开，断网也能用。Word 报告包含推荐方案、四个情景对比、分企业台账和数据可信度；本次会话里算过的敏感性分析和成本分摊也会写进去。")
c = st.columns(2)
c[0].download_button("下载数字大屏文件", html.encode("utf-8"), f"{title}_数字大屏.html", "text/html", type="primary", icon=":material/download:", width="stretch")
c[1].download_button("下载 Word 报告",
                     build_report(case, res, h, ui.stored("tornado"), ui.stored("alloc"), ui.is_demo(), [ui.finance_inputs(m) for m in ui.MODES]),
                     file_name=f"{title}_优化方案报告.docx", icon=":material/download:", width="stretch")
