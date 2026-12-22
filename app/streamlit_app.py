"""园区水能碳优化平台 入口。运行：streamlit run app/streamlit_app.py"""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

APP = Path(__file__).resolve().parent
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))
import ui  # noqa: E402

st.set_page_config(page_title=ui.BRAND["name"], page_icon=":material/eco:", layout="wide")
ui.brand()
ui.style()

V = APP / "views"
page = st.navigation({
    "总览": [st.Page(V / "portfolio.py", title="设施总览", icon=":material/domain:", default=True),
           st.Page(V / "screen.py", title="项目总览", icon=":material/dashboard:")],
    "诊断": [st.Page(V / "baseline.py", title="用能用水现状", icon=":material/monitoring:")],
    "零碳园区": [
        st.Page(V / "zerocarbon.py", title="零碳园区核算", icon=":material/verified:"),
        st.Page(V / "boundaries.py", title="碳排放归谁", icon=":material/account_tree:"),
        st.Page(V / "ghg.py", title="温室气体盘查", icon=":material/co2:"),
        st.Page(V / "drill.py", title="楼栋下钻", icon=":material/location_city:"),
    ],
    "方案": [
        st.Page(V / "plan.py", title="减碳方案", icon=":material/construction:"),
        st.Page(V / "finance.py", title="减碳方案测算", icon=":material/payments:"),
        st.Page(V / "modes.py", title="运营模式对比", icon=":material/compare_arrows:"),
        st.Page(V / "calc.py", title="实时测算", icon=":material/calculate:"),
        st.Page(V / "bill.py", title="电费怎么省", icon=":material/electric_bolt:"),
        st.Page(V / "flex.py", title="充电与冷库", icon=":material/ev_station:"),
        st.Page(V / "response.py", title="可调资源与响应", icon=":material/bolt:"),
        st.Page(V / "green.py", title="绿电怎么配", icon=":material/energy_savings_leaf:"),
        st.Page(V / "surplus.py", title="余电怎么用", icon=":material/battery_charging_full:"),
        st.Page(V / "pathway.py", title="减碳节水路径", icon=":material/trending_down:"),
        st.Page(V / "robustness.py", title="风险与敏感性", icon=":material/tune:"),
        st.Page(V / "carbon_sens.py", title="降碳方案敏感性分析", icon=":material/stacked_line_chart:"),
    ],
    "落地与结算": [
        st.Page(V / "actions.py", title="行动看板", icon=":material/task_alt:"),
        st.Page(V / "sharing.py", title="平台内部交易系统", icon=":material/handshake:"),
        st.Page(V / "settlement.py", title="收益结算", icon=":material/receipt_long:"),
    ],
    "设置": [st.Page(V / "data.py", title="数据安全与管理", icon=":material/database:"),
           st.Page(V / "evidence.py", title="证据链", icon=":material/fact_check:")],
}, expanded=True)

with st.sidebar:
    files = ui.case_files()
    if not files:
        st.error("没有案例文件。先运行 python scripts/build_demo_case.py")
        st.stop()
    path = st.selectbox("项目", files, key="case_file",
                        format_func=lambda p: ("示范 · " if p.parent.name == "cases" else "") + ui.display_name(p.stem))
    up = st.file_uploader("上传项目数据", type="xlsx", key="case_upload",
                          help="用“数据安全与管理”页的模板填写。文件只在内存中处理，不会写入服务器磁盘。")
    basis = st.segmented_control("全球增温潜势（GWP）版本", ["AR4", "AR5", "AR6"], default="AR6", key="gwp_basis",
                                 help="IPCC 第几次评估报告的 100 年 GWP。切换后，核算、路线图、建议和温室气体盘查里的甲烷等气体都按所选版本重算。") or "AR6"
    with st.expander("高级设置"):
        cp = st.number_input("影子碳价（元/tCO2e）", 0.0, 1000.0, None, 10.0, key="carbon_price",
                             help="计入优化目标。留空则用案例数据里的值。")
    st.caption("  \n".join(x for x in [ui.BRAND.get("tagline"), ui.BRAND.get("company")] if x))

try:
    if up is not None:
        case, digest = ui.load_case(up.getvalue(), Path(up.name).stem)
    else:
        case, digest = ui.load_case(path.read_bytes(), path.stem)
    blocking = [m for m in case.validate() if "可信度" not in m]
except Exception as e:  # 用户文件可能有任何格式问题，统一给出可读提示
    st.error(f"读不了这份数据：{e}")
    st.info("请用“数据安全与管理”页提供的模板填写，保留所有工作表和列名。移除上传的文件即可回到原来的项目。")
    st.stop()

from parkopt import ghg
st.session_state["_case_raw"] = case
st.session_state["_case"], st.session_state["_key"] = ghg.apply_basis(case, basis), (digest, cp)
st.session_state["_basis"] = basis
st.session_state["_project"] = ui.display_name(case.name)
st.session_state["_demo"] = up is None and path.parent.name == "cases"
st.session_state["_persist"] = up is None            # 上传的数据不写服务器磁盘，结果也只留在本次会话
if blocking and page.title != "数据安全与管理":
    st.error("数据有问题，修正后才能计算：\n\n" + "\n".join(f"- {m}" for m in blocking))
    st.stop()
page.run()
