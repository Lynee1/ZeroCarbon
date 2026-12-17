import plotly.graph_objects as go
import streamlit as st

import ui
from parkopt import status_quo

case, _ = ui.ctx()
ui.header("用能用水现状", "改造前，各单位用了多少能、多少水，排了多少碳")
sq = status_quo(case)
ent = sq[sq["企业"] != case.wwtp]

ui.metrics([
    dict(label="碳排放（t/年）", value=f"{sq['合计 tCO2'].sum():,.0f}"),
    dict(label="用电（MWh/年）", value=f"{sq['用电 MWh'].sum():,.0f}"),
    dict(label="天然气（万Nm³/年）", value=f"{ent['天然气 万Nm3'].sum():,.0f}"),
    dict(label="取水（万m³/年）", value=f"{ent['取水 万m3'].sum():,.1f}"),
])

acc = case.accounting
if acc is not None:
    more = acc.assign(t=acc["co2e_t"].fillna(acc["co2_t"]))
    more = more[(more["status"] == "已填") & (more["t"] > 0) & ~more["item_id"].astype(str).str.startswith("s3_")]
    if len(more):
        names = {"oil_mobile": "柴油", "refrigerant": "制冷剂", "n2o": "氧化亚氮"}
        st.caption("碳排放只含外购电和燃气。另有" + "、".join(f"{names.get(x.item_id, x.item_id)} {x.t:,.0f} 吨" for x in more.itertuples()) + "，见“零碳园区核算”页。")

a, b = st.columns(2, gap="large")
with a:
    st.markdown("#### 碳排放")
    fig = go.Figure([ui.bar(sq["名称"], sq["范围1 tCO2"], "燃气（范围 1）", ui.ORANGE),
                     ui.bar(sq["名称"], sq["范围2 tCO2"], "外购电（范围 2）", ui.BLUE)])
    fig.update_layout(barmode="stack", bargap=0.6)
    ui.chart(fig, unit="tCO₂/年", key="emis")
with b:
    st.markdown("#### 取水与排水")
    fig = go.Figure([ui.bar(ent["名称"], ent["取水 万m3"], "取水", ui.BLUE, digits=1),
                     ui.bar(ent["名称"], ent["排水 万m3"], "排水", ui.AQUA, digits=1)])
    fig.update_layout(barmode="group", bargap=0.5)
    ui.chart(fig, unit="万m³/年", key="water")

st.markdown("#### 分企业台账")
ui.table(sq.drop(columns=["企业"]), 2)
