import plotly.graph_objects as go
import streamlit as st

import ui

ui.header("减碳节水路径", "比成本最优再多减一点，要多花多少钱")
c = st.columns([2, 2, 1], vertical_alignment="bottom")
metric = c[0].segmented_control("目标", ["emissions", "water"], default="emissions", key="path_metric",
                                format_func={"emissions": "减碳", "water": "节水"}.get) or "emissions"
n = c[1].slider("方案数", 3, 10, 6, key="path_n")
p = (metric, n)
if c[2].button("开始计算", type="primary", width="stretch", key="path_run"):
    with st.spinner("逐个方案求解，可能需要几分钟…"):
        try:
            ui.store("pareto", ui.compute_pareto(n, metric), p)
        except RuntimeError as e:
            st.error(f"计算没有完成：{e}")
df, p = ui.latest("pareto", p)
metric, n = p
if df is None:
    st.info("选好目标，点“开始计算”。图上每个点都是一套完整的投资方案。")
    st.stop()

carbon = metric == "emissions"
col, unit, u = ("碳排放 tCO2e", "t/年", "元/t") if carbon else ("新鲜水 万m3", "万m³/年", "元/m³")
fig = go.Figure(go.Scatter(
    x=df[col], y=df["年化总成本 万元"], mode="lines+markers", name="方案", line=dict(color=ui.BLUE, width=2),
    marker=dict(size=10, line=dict(color=ui.SURFACE, width=2)), customdata=df[["总投资 万元", "所选技术"]],
    hovertemplate=f"%{{x:,.1f}} {unit}<br>年化成本 %{{y:,.0f}} 万元<br>投资 %{{customdata[0]:,.0f}} 万元"
                  "<br>%{customdata[1]}<extra></extra>"))
fig.update_xaxes(autorange="reversed", title=("碳排放" if carbon else "新鲜水用量") + f"（{unit}，越往右越少）")
ui.chart(fig, 400, legend=False, unit="年化总成本，万元", key="front")
t = df.rename(columns={"边际成本 元/单位": f"再多减一单位的成本 {u}", "点": "方案"})
t["方案"] += 1
ui.table(t[[c for c in t if c != "所选技术"] + ["所选技术"]])
st.caption("方案 1 是成本最低的方案。“再多减一单位的成本”是从上一个方案走到这一个，平均每多减一单位要多花的钱，可以和碳价或水价比较。")
