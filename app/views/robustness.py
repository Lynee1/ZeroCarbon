import plotly.graph_objects as go
import streamlit as st

import ui
from parkopt.sensitivity import FACTORS

ui.header("风险与敏感性", "价格和造价估错了，结论还站得住吗")
t1, t2 = st.tabs(["哪个因素影响最大", "单个因素的临界点"])

with t1:
    c = st.columns([3, 1], vertical_alignment="bottom")
    pct = c[0].select_slider("每个因素上下变动", [0.1, 0.2, 0.3, 0.5], 0.3, format_func=lambda v: f"±{v:.0%}",
                             key="tor_pct")
    if c[1].button("开始分析", type="primary", width="stretch", key="tor_run"):
        out = ui.run_with_progress(ui.compute_tornado, pct)
        if out:
            ui.store("tornado", {**out, "pct": pct})
    out = ui.stored("tornado")
    if out is None:
        st.info(f"逐个改变 {len(FACTORS)} 个因素并重新优化，约需 2 分钟。")
    else:
        df, base, pct = out["table"], out["base"]["年净节约 万元"], out["pct"]
        worst, changed = df.loc[df["年净节约 万元"].idxmin()], df[df["技术组合变化"] != "不变"]
        ui.metrics([
            dict(label="基准年净节约（万元）", value=f"{base:,.0f}"),
            dict(label="最不利情形（万元）", value=f"{worst['年净节约 万元']:,.0f}", delta=f"{worst['因素']} {worst['变动']}",
                 plain=True),
            dict(label="会改变技术组合的因素", value=f"{changed['因素'].nunique()} / {df['因素'].nunique()}"),
        ])
        st.markdown(f"#### 各因素变动 ±{pct:.0%} 时，年净节约的变化")
        piv = df.pivot(index="因素", columns="倍数", values="节约变化 万元")
        piv = piv.loc[piv.abs().max(axis=1).sort_values().index]
        lo, hi = sorted(piv.columns)
        fig = go.Figure([ui.bar(piv.index, piv[lo], f"下降 {pct:.0%}", ui.ORANGE, horizontal=True),
                         ui.bar(piv.index, piv[hi], f"上升 {pct:.0%}", ui.BLUE, horizontal=True)])
        fig.update_layout(barmode="overlay", bargap=0.4)
        fig.add_vline(x=0, line=dict(color=ui.AXIS, width=1))
        ui.chart(fig, 440, unit="万元/年，相对基准", key="tornado")
        with st.expander("明细"):
            ui.table(df.drop(columns=["倍数"]))
    st.caption("每个点都重新优化了现状和方案，表示“如果价格本来就是这样，最优方案能省多少”，不表示建成后价格突变的损失。")

with t2:
    c = st.columns([2, 2, 1], vertical_alignment="bottom")
    f = c[0].selectbox("因素", list(FACTORS), index=list(FACTORS).index("自来水价"), key="sw_factor")
    top = c[1].select_slider("最高到基准值的几倍", [1.5, 2.0, 3.0, 4.0], 4.0, key="sw_top")
    p = (f, top)
    if c[2].button("开始扫描", type="primary", width="stretch", key="sw_run"):
        mults = [round(0.5 + k * (top - 0.5) / 7, 2) for k in range(8)]
        df = ui.run_with_progress(ui.compute_sweep, f, mults)
        if df is not None:
            ui.store("sweep", df, p)
    df = ui.stored("sweep", p)
    if df is None:
        st.info("用来找某项技术从“不值得建”变成“值得建”的价格。例如：水价涨到多少，再生水厂才划算。约需 1 分钟。")
    else:
        fig = go.Figure(go.Scatter(
            x=df["倍数"], y=df["年净节约 万元"], mode="lines+markers", line=dict(color=ui.BLUE, width=2),
            marker=dict(size=10, line=dict(color=ui.SURFACE, width=2)), customdata=df["技术组合变化"],
            hovertemplate="基准值 ×%{x}<br>年净节约 %{y:,.0f} 万元<br>技术组合：%{customdata}<extra></extra>"))
        fig.update_xaxes(title=f"{f}（基准值的倍数）")
        ui.chart(fig, 360, legend=False, unit="年净节约，万元", key="sweep")
        ui.table(df, 2)
