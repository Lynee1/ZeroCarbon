import streamlit as st

import ui
from screen import build

case, key = ui.ctx()
ui.header("数字大屏", "下载后双击打开，断网也能用；按 F 全屏，数字键 1–4 切换阶段")
res = ui.scenarios()
title = st.session_state["_project"]
html = build(case, res[ui.S0], res[ui.S3], title, ui.is_demo(), ui.BRAND["name"], ui.finance_inputs("owner"))
st.download_button("下载大屏文件", html.encode("utf-8"), f"{title}_数字大屏.html", "text/html", type="primary", icon=":material/download:")
st.iframe(html, height=700)
st.caption("曲线是典型日的模拟值，不是实时监测数据。接入电表、水表以后才能显示实时值。")
