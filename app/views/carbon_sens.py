import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui
from parkopt import zerocarbon
from parkopt.advice import _decide
from parkopt.zerocarbon import roadmap

case, _ = ui.ctx()
ui.header("降碳方案敏感性分析", "绿电价格、碳价、排放因子口径变了，每一步“做不做”的结论会不会翻转")
res = ui.scenarios()
rm = roadmap(case, res[ui.S0], res[ui.S3])
t = rm["table"].reset_index(drop=True)
EF0 = float(zerocarbon.params()["zc_ef_grid"])                       # 国家核算口径的电网因子，路线图按它算
c = [float(v) for v in t["碳排放 t"]]
cost = [float(v) for v in t["年成本变化 元"]]
steps = [str(s) for s in t["步骤"]]
d = [max(c[i - 1] - c[i], 1e-9) for i in (1, 2, 3)]
mwh = d[1] / EF0                                                     # 第 2 步换成绿电的外购电量（兆瓦时/年），与口径无关
prem0 = float(case.info("green_premium_per_MWh", 0.0))

ref = pd.read_csv(ui.ROOT / "data" / "reference" / "emission_factors_carbon_prices.csv", encoding="utf-8-sig").set_index("param_id")["value"]
ref = {k: float(v) for k, v in ref.items() if k in ("price_cea_2025_avg", "price_ccer_2025_avg", "price_ccer_2026_latest")}
CP = {"不计碳价": 0.0, f"全国碳市场 2025 年均价 {ref.get('price_cea_2025_avg', 62.36):.1f}": ref.get("price_cea_2025_avg", 62.36),
      f"CCER 2025 年均价 {ref.get('price_ccer_2025_avg', 70.76):.1f}": ref.get("price_ccer_2025_avg", 70.76)}

st.markdown("#### 一、绿电这一步：每减 1 吨碳要花多少钱")
st.caption(f"换绿电的外购电量约 {mwh:,.0f} 兆瓦时/年。每吨成本 = 绿电溢价 ÷ 电网排放因子，所以因子口径一变，同一笔钱买到的“吨数”就变了。")
c1, c2 = st.columns([3, 2])
prems = c1.multiselect("绿电环境溢价（元/兆瓦时）", [5, 6.16, 10, 16.65, 21.71, 28.48, 40, 50], default=[6.16, 10, 21.71, 50], key="cs_prem",
                       help="6.16：全国绿证 2026 年电量均价；16.65–28.48：江苏 2026 年度绿电交易的价格区间，21.71 是均价；案例现用 " + f"{prem0:g}" + "。")
EFS = {"国家核算口径（910 号）": EF0, "全国电网平均 0.6096": 0.6096, "较低口径 0.58": 0.58}
cp_pick = c2.selectbox("对照的碳价（元/吨）", list(CP), index=1, key="cs_cp")
cpv = CP[cp_pick]
rows = []
for p in sorted(prems):
    row = {"溢价 元/兆瓦时": p, "每年多花 万元": mwh * p / 1e4}
    for k, ef in EFS.items():
        per = p / ef
        row[f"每吨成本 元｜{k}"] = per
    rows.append(row)
df = pd.DataFrame(rows)
st.dataframe(df, hide_index=True, width="stretch", column_config={c_: st.column_config.NumberColumn(format="%.1f") for c_ in df.columns})
if cpv > 0:
    be = {k: cpv * ef for k, ef in EFS.items()}
    st.info("按所选碳价，这一步“值得做”的最高溢价（每吨成本不超过碳价）：" + "；".join(f"{k} 约 {v:.0f} 元/兆瓦时" for k, v in be.items()) + "。")
else:
    st.info("没有选碳价时，换绿电只增加成本，是否做取决于是否必须达标。")

fig = go.Figure()
xs = [x for x in range(0, 61, 2)]
for k, ef in EFS.items():
    fig.add_trace(go.Scatter(x=xs, y=[x / ef for x in xs], mode="lines", name=k, line=dict(width=2)))
if cpv > 0:
    fig.add_hline(y=cpv, line=dict(color=ui.ORANGE, width=1.5, dash="dash"), annotation_text=f"碳价 {cpv:.1f}", annotation_font=dict(color=ui.ORANGE))
fig.update_xaxes(title="绿电溢价（元/兆瓦时）")
ui.chart(fig, 320, unit="每减 1 吨碳的成本，元", key="cs_line")

st.markdown("#### 二、整条路线：碳价从 0 涨到多少，结论会变")
cp_x = st.slider("碳价（元/吨）", 0, 300, int(ref.get("price_cea_2025_avg", 62)), 5, key="cs_cp_slider",
                 help="拖动看每一步的决策怎么变。")
rows = []
for i, nm in enumerate(steps[1:], 1):
    tons = d[i - 1]
    rows.append({"步骤": nm, "减碳 t": tons, "年成本变化 万元": cost[i] / 1e4, "每吨 元": cost[i] / tons, "决策": _decide(cost[i], tons, float(cp_x))})
st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
             column_config={"减碳 t": st.column_config.NumberColumn(format="%.0f"), "年成本变化 万元": st.column_config.NumberColumn(format="%.1f"), "每吨 元": st.column_config.NumberColumn(format="%.1f")})
st.caption("“值得做”：每吨成本不高于所选碳价；“现在做”：本身就省钱；“按目标取舍”：更贵，取决于是否必须达标。用热电气化一步的成本是估算，区间很宽。")

st.markdown("#### 三、这个页面没有重新优化")
st.markdown("这里只改价格和口径，不重新选设备。要看电价、气价、水价、设备造价变化后，最优方案本身会不会变，请到“风险与敏感性”页。")
