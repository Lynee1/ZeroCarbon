import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui
from parkopt import drill as D

case, key = ui.ctx()
ui.header("楼栋下钻", "点地图上的楼栋，看它的用电、碳排放和用水。月度和日历是按典型日推算的，不是实测")
res = ui.scenarios()
names = ui.zh_names(case)
plan_name = st.segmented_control("看哪个方案", ["现状", "全部措施"], default="现状", key="dr_plan") or "现状"
R0, R3 = res[ui.S0], res[ui.S3]
R = R0 if plan_name == "现状" else R3
tot = D.site_totals(case, R).set_index("site")
tot0, tot3 = D.site_totals(case, R0).set_index("site"), D.site_totals(case, R3).set_index("site")
sites = list(tot.index)

left, right = st.columns([5, 4], gap="large")
with left:
    st.markdown("**园区平面图**　:gray[圆越大，碳排放越多；点一下选中楼栋]")
    pos = {str(s.site_id): (float(s.x_m), float(s.y_m)) for s in case.sites.itertuples()}
    co2 = tot["碳排放 t"]
    fig = go.Figure(go.Scatter(
        x=[pos[s][0] for s in sites], y=[pos[s][1] for s in sites], mode="markers+text", text=[names[s] for s in sites], textposition="top center",
        textfont=dict(color=ui.INK, size=12), customdata=sites,
        marker=dict(size=[18 + 46 * (co2[s] / co2.max()) ** 0.5 for s in sites], color=[co2[s] for s in sites], colorscale=[[0, "#1c4a6b"], [1, ui.ORANGE]],
                    line=dict(color=ui.SURFACE, width=2), opacity=0.9),
        hovertemplate="%{text}<br>碳排放 %{marker.color:,.0f} 吨/年<extra></extra>"))
    fig.update_xaxes(visible=False, scaleanchor="y")
    fig.update_yaxes(visible=False)
    ev = ui.chart(fig, 460, legend=False, key="dr_map", select=True)
    pts = (ev.selection.points if ev and getattr(ev, "selection", None) else []) if ev else []
    if pts:
        idx = pts[0].get("point_index")
        if idx is not None and st.session_state.get("_dr_click") != (key[0], idx):
            st.session_state["_dr_click"] = (key[0], idx)
            st.session_state["dr_site"] = sites[idx]

    st.markdown("**碳排放前五名**")
    top = tot["碳排放 t"].sort_values().tail(5)
    f2 = go.Figure(ui.bar([names[s] for s in top.index], top.values, "碳排放", ui.ORANGE, horizontal=True, text=[f"{v:,.0f}" for v in top.values]))
    f2.update_xaxes(visible=False, range=[0, top.max() * 1.3])
    f2.update_layout(bargap=0.45)
    ui.chart(f2, 260, legend=False, unit="吨二氧化碳当量/年", key="dr_top")

with right:
    if st.session_state.get("dr_site") not in sites:
        st.session_state["dr_site"] = sites[0]
    site = st.selectbox("楼栋", sites, format_func=lambda s: names[s], key="dr_site")
    t = tot.loc[site]
    ui.metrics([dict(label="购电（兆瓦时/年）", value=f"{t['购电 MWh']:,.0f}", plain=True), dict(label="用水（万立方米/年）", value=f"{t['用水 万m3']:,.2f}", plain=True)])
    ui.metrics([dict(label="碳排放（吨/年）", value=f"{t['碳排放 t']:,.0f}", plain=True), dict(label="占园区", value=f"{t['碳排放 t'] / tot['碳排放 t'].sum():.0%}", plain=True)])
    grain = st.segmented_control("时间粒度", ["日", "月", "年"], default="月", key="dr_grain") or "月"
    if grain == "日":
        dts = {str(r.day_type): r.name_zh for r in case.daytypes.itertuples()}
        dt = st.selectbox("典型日", list(dts), format_func=dts.get, key="dr_dt")
        p0, p3 = D.day_profile(case, R0, site, dt), D.day_profile(case, R3, site, dt)
        fig = go.Figure()
        for p, nm, col, dash in ((p0, "现状购电", ui.BLUE, "solid"), (p3, "全部措施购电", ui.AQUA, "solid"), (p3.assign(v=p3["光伏自用 kW"]), "光伏自用", ui.YELLOW, "dot")):
            fig.add_trace(go.Scatter(x=p["hour"], y=p["v"] if "v" in p else p["购电 kW"], name=nm, mode="lines", line=dict(color=col, width=2, dash=dash, shape="hv")))
        fig.update_xaxes(title="时", dtick=3)
        ui.chart(fig, 300, unit="千瓦", key="dr_day")
    elif grain == "月":
        m0 = D.monthly(D.daily(case, R0, site, "购电 kWh")) / 1000
        m3 = D.monthly(D.daily(case, R3, site, "购电 kWh")) / 1000
        fig = go.Figure([ui.bar(D.month_names(), m0.values, "现状", ui.BLUE), ui.bar(D.month_names(), m3.values, "全部措施", ui.AQUA)])
        fig.update_layout(barmode="group", bargap=0.3)
        ui.chart(fig, 300, unit="购电，兆瓦时", key="dr_month")
    else:
        rows = [("购电 兆瓦时", tot0.at[site, "购电 MWh"], tot3.at[site, "购电 MWh"]), ("用水 万立方米", tot0.at[site, "用水 万m3"], tot3.at[site, "用水 万m3"]),
                ("碳排放 吨", tot0.at[site, "碳排放 t"], tot3.at[site, "碳排放 t"])]
        d = pd.DataFrame(rows, columns=["指标", "现状", "全部措施"])
        d["变化"] = (d["全部措施"] / d["现状"].where(d["现状"] > 0) - 1)
        st.dataframe(d, hide_index=True, width="stretch", column_config={"变化": st.column_config.NumberColumn(format="percent"), "现状": st.column_config.NumberColumn(format="localized"), "全部措施": st.column_config.NumberColumn(format="localized")})
    st.caption("月度按“典型日落到对应月份”推算，年合计和模型一致。")

st.divider()
c1, c2 = st.columns(2, gap="large")
with c1:
    st.markdown(f"**{names[site]}　碳排放的月度变化**")
    s2 = D.monthly(D.daily(case, R, site, "范围2 t"))
    gs = D.monthly(D.daily(case, R, site, "燃气 t"))
    fig = go.Figure([ui.bar(D.month_names(), s2.values, "外购电（范围 2）", ui.BLUE), ui.bar(D.month_names(), gs.values, "燃气（范围 1）", ui.ORANGE)])
    fig.update_layout(barmode="stack", bargap=0.3)
    ui.chart(fig, 300, unit="吨二氧化碳当量", key="dr_co2")
with c2:
    st.markdown(f"**{names[site]}　用水日历**")
    daily = D.daily(case, R, site, "用水 m3")
    mon = st.select_slider("月份", list(range(1, 13)), value=12, format_func=lambda m: f"{m} 月", key="dr_cal_m")
    z, txt = D.weeks_grid(daily, mon)
    vals = [v for r in z for v in r if v is not None]
    zlo, zhi = (min(vals), max(vals)) if vals else (0, 1)
    if zhi - zlo < 1e-9:
        zlo, zhi = zlo * 0.9, zhi * 1.1 + 1e-9
    fig = go.Figure(go.Heatmap(z=z, text=[[("" if x is None else str(x)) for x in r] for r in txt], texttemplate="%{text}", x=list("一二三四五六日"), y=[f"第{i + 1}周" for i in range(6)],
                               colorscale=[[0, "#2a5db0"], [0.5, "#1f9d8a"], [1, "#d98e04"]], zmin=zlo, zmax=zhi, showscale=True, colorbar=dict(thickness=10, len=0.9, tickfont=dict(size=11)), textfont=dict(color="#ffffff", size=13), xgap=3, ygap=3, hovertemplate="%{text} 日：%{z:,.0f} 立方米<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    ui.chart(fig, 300, legend=False, unit="每天用水：蓝色少、绿色中、橙色多（色条为立方米）", key="dr_cal")

st.divider()
c1, c2 = st.columns(2, gap="large")
with c1:
    st.markdown("**全部措施的收益从哪来**")
    cs = D.cost_split(R0, R3).sort_values("节约 万元/年")
    fig = go.Figure(ui.bar(cs["项目"], cs["节约 万元/年"], "节约", [ui.AQUA if v >= 0 else ui.ORANGE for v in cs["节约 万元/年"]], horizontal=True, text=[f"{v:,.0f}" for v in cs["节约 万元/年"]]))
    fig.update_xaxes(visible=False)
    fig.update_layout(bargap=0.45)
    ui.chart(fig, 300, legend=False, unit="相对现状，万元/年；正数是节约，负数是新增成本（投资年金含运维）", key="dr_split")
with c2:
    st.markdown("**绿色能源**")
    caps = R3["capacities"]
    new_pv = float(caps.loc[caps["技术"] == "屋顶光伏", "容量"].sum())
    old_pv = float(sum(case.pv_existing(s) for s in case.enterprises))
    gen = R3["pv_flow"]["发电"]
    ui.metrics([dict(label="已有光伏（千瓦峰值）", value=f"{old_pv:,.0f}", plain=True), dict(label="方案新增光伏（千瓦峰值）", value=f"{new_pv:,.0f}", plain=True)])
    ui.metrics([dict(label="全部措施年发电（兆瓦时）", value=f"{gen:,.0f}", plain=True), dict(label="其中就地自用占比", value=f"{R3['pv_flow']['当时自用'] / gen:.0%}" if gen else "—", plain=True)])
    st.caption("发电量是按典型日曲线推算的年值。")
