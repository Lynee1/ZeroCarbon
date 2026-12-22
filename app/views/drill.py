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

@st.cache_data(show_spinner="正在生成三维校园…", max_entries=8)
def _drill_html(_case, _res, key, title, demo, brand):
    from screen import TEMPLATE, build
    return build(_case, _res[ui.S0], _res[ui.S3], title, demo, brand, mode="drill")


_t = st.session_state["_project"]
st.markdown("**三维校园**　:gray[点楼栋，右边显示它的电耗、设备和碳排放；左上是碳排放前五名，楼顶的柱子是各楼碳排放；拖动旋转；可切换现状和全部措施]")
st.iframe(_drill_html(case, res, (key, st.session_state.get("_basis"), __import__("screen").TEMPLATE.stat().st_mtime_ns), _t, ui.is_demo(), ui.BRAND["name"]), height=760)
st.divider()
st.markdown("**所选楼栋的详细数据**　:gray[上面三维校园里点楼栋看概览；这里选一栋看月度、日、年和与上一年对比]")
with st.container():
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
        st.markdown("**与上一年对比**")
        mn = D.month_names()
        this = {"购电 兆瓦时": m0.values,
                "用水 立方米": D.monthly(D.daily(case, R0, site, "用水 m3")).values,
                "碳排放 吨": (D.monthly(D.daily(case, R0, site, "范围2 t")) + D.monthly(D.daily(case, R0, site, "燃气 t"))).values}
        kk = (key[0], site)
        base_tbl = pd.DataFrame({"月份": mn, **{f"上年{k}": [None] * 12 for k in this}})
        if st.session_state.get("_yoy_key") != kk:
            st.session_state["_yoy_key"], st.session_state["_yoy_tbl"] = kk, base_tbl
        with st.expander("填入上一年的月度实测值（可从 Excel 粘贴）"):
            st.session_state["_yoy_tbl"] = st.data_editor(st.session_state["_yoy_tbl"], hide_index=True, width="stretch", num_rows="fixed",
                                                          disabled=["月份"], key=f"dr_yoy_{site}")
        prev = st.session_state["_yoy_tbl"]
        which = st.segmented_control("对比指标", list(this), default="购电 兆瓦时", key="dr_yoy_m") or "购电 兆瓦时"
        pv = pd.to_numeric(prev[f"上年{which}"], errors="coerce")
        if pv.notna().sum() == 0:
            st.info("还没有上一年的数据。填入上面的表后，这里会画出两年的月度对比和同比变化。本年一栏是模型按典型日推算的现状，不是实测。")
        else:
            fig = go.Figure([ui.bar(mn, pv.values, "上一年（实测）", ui.BLUE), ui.bar(mn, this[which], "本年（模型推算现状）", ui.ORANGE)])
            fig.update_layout(barmode="group", bargap=0.3)
            ui.chart(fig, 280, unit=which, key="dr_yoy")
            tp, tn = float(pv.sum()), float(sum(v for v, p in zip(this[which], pv) if pd.notna(p)))
            ui.metrics([dict(label="有数据月份合计：上年", value=f"{tp:,.0f}", plain=True), dict(label="本年（同月份）", value=f"{tn:,.0f}", plain=True),
                        dict(label="同比变化", value=f"{(tn / tp - 1):+.1%}" if tp else "—", plain=True)])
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
