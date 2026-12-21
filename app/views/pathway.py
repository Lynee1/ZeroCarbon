import plotly.graph_objects as go
import streamlit as st

import ui

ui.header("减碳节水路径", "先看每一步减多少，再看该做什么，最后看多减一点要多花多少钱")
from parkopt import advice

res = ui.scenarios()
from parkopt.zerocarbon import roadmap
_rm = roadmap(ui.ctx()[0], res[ui.S0], res[ui.S3])
_rt = _rm["table"].reset_index(drop=True)
st.markdown("#### 一步一步减下来")
_fig = go.Figure(go.Bar(x=_rt["步骤"], y=_rt["碳排放 t"], marker_color=ui.BLUE, text=[f"{v:,.0f}" for v in _rt["碳排放 t"]],
                        textposition="outside", hovertemplate="%{x}<br>%{y:,.0f} t/年<extra></extra>"))
_fig.update_yaxes(rangemode="tozero")
ui.chart(_fig, 320, legend=False, unit="碳排放，tCO2e/年", key="road")
res = ui.scenarios()
st.markdown("#### 该做什么、不做什么")
st.caption("规则判断：净省钱就“现在做”；每吨减碳成本不高于碳价也“值得做”；再贵就按目标取舍。不是另一次优化。")
_rows = advice.build(ui.ctx()[0], res[ui.S0], res[ui.S3])
import pandas as pd
_t = pd.DataFrame([{"事项": a["建议"], "决策": a["决策"], "要点": a["说明"], "投资 万元": a["投资 万元"] or None,
                    "减碳 t": a["减碳 t"] or None, "把握": a["把握"], "下一步": a["下一步"]} for a in _rows])
_t[["投资 万元", "减碳 t"]] = _t[["投资 万元", "减碳 t"]].astype(float)
st.dataframe(_t, hide_index=True, width="stretch", column_config={
    "投资 万元": st.column_config.NumberColumn(format="%.0f"), "减碳 t": st.column_config.NumberColumn(format="%.0f")})

st.divider()
st.markdown("#### 多减一点要多花多少")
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

if df is not None:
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

