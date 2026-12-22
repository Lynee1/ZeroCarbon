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
st.markdown("**三维校园**　:gray[点楼栋，右边显示它的电耗、设备和碳排放；拖动旋转；上方可切换现状和全部措施]")
st.iframe(_drill_html(case, res, (key, st.session_state.get("_basis"), __import__("screen").TEMPLATE.stat().st_mtime_ns), _t, ui.is_demo(), ui.BRAND["name"]), height=760)
st.divider()
left, right = st.columns([5, 4], gap="large")
with left:
    st.markdown("**园区平面图**　:gray[圆越大，碳排放越多；点一下选中楼栋]")
    pos = {str(s.site_id): (float(s.x_m), float(s.y_m)) for s in case.sites.itertuples()}
    co2 = tot["碳排放 t"]
    xs, ys = [p[0] for p in pos.values()], [p[1] for p in pos.values()]
    span = max(max(xs) - min(xs), max(ys) - min(ys), 1.0)
    fig = go.Figure()
    with st.expander("校园平面图底图（可选）"):
        up = st.file_uploader("上传平面图（PNG 或 JPG），只在本次会话里使用，不写入服务器", type=["png", "jpg", "jpeg"], key="dr_img")
        pad = 0.08 * span
        c = st.columns(4)
        bx = [c[0].number_input("左边 X（米）", value=float(min(xs) - pad), key="dr_x0"), c[1].number_input("右边 X（米）", value=float(max(xs) + pad), key="dr_x1"),
              c[2].number_input("下边 Y（米）", value=float(min(ys) - pad), key="dr_y0"), c[3].number_input("上边 Y（米）", value=float(max(ys) + pad), key="dr_y1")]
        st.caption("四个数是图片四条边对应的坐标，调到图上的楼栋和气泡对得上为止。没有底图时，下面用楼栋占地示意。")
    bpos = dict(pos)
    if up is not None:
        import base64
        mime = "image/png" if up.name.lower().endswith("png") else "image/jpeg"
        fig.add_layout_image(source=f"data:{mime};base64," + base64.b64encode(up.getvalue()).decode(), xref="x", yref="y", x=bx[0], y=bx[3],
                             sizex=bx[1] - bx[0], sizey=bx[3] - bx[2], sizing="stretch", opacity=0.65, layer="below")
    else:                                                      # 没有底图：画一张斜轴测的校园模型平面图——草坪、道路、成组的楼栋（有墙面、屋顶、层线）、树；气泡落在各组楼顶
        import math
        import random
        rnd = random.Random(len(sites) * 7919 + int(span))
        K, KZ, SX = 0.62, 0.95, 0.30                           # 斜轴测：y 压扁、z 向上、z 带一点向右的错位，能同时看到南墙、东墙和屋顶

        def P(x, y, z=0.0):
            return (x + SX * z, y * K + KZ * z)

        x0, x1, y0, y1 = min(xs) - 0.14 * span, max(xs) + 0.14 * span, min(ys) - 0.14 * span, max(ys) + 0.14 * span
        zmax = 0.11 * span
        gp = [P(x0, y0), P(x1, y0), P(x1, y1), P(x0, y1)]
        fig.add_shape(type="path", path="M " + " L ".join(f"{a},{b}" for a, b in gp) + " Z", fillcolor="#1a3a26", line=dict(color="#2a5a3a", width=2), layer="below")
        ring = 0.06 * span
        mid = (min(ys) + max(ys)) / 2
        road_lines = [[(x0 + ring, y0 + ring), (x1 - ring, y0 + ring), (x1 - ring, y1 - ring), (x0 + ring, y1 - ring), (x0 + ring, y0 + ring)], [(x0 + ring, mid), (x1 - ring, mid)]]
        for s_ in sites:
            road_lines.append([(pos[s_][0], pos[s_][1]), (pos[s_][0], mid)])
        for pl in road_lines:
            pts = [P(a, b) for a, b in pl]
            fig.add_trace(go.Scatter(x=[p[0] for p in pts], y=[p[1] for p in pts], mode="lines", line=dict(color="#4a5360", width=16), hoverinfo="skip", showlegend=False))
        for pl in road_lines:
            pts = [P(a, b) for a, b in pl]
            fig.add_trace(go.Scatter(x=[p[0] for p in pts], y=[p[1] for p in pts], mode="lines", line=dict(color="#c9d1da", width=1, dash="dash"), hoverinfo="skip", showlegend=False))
        roof_a = {str(r.site_id): float(r.roof_area_m2) for r in case.sites.itertuples()}
        nb = {str(r.site_id): (int(r.n_buildings) if r.n_buildings == r.n_buildings else 1) for r in case.sites.itertuples()} if "n_buildings" in case.sites else {}
        pal = [("#a27fa6", "#7b5f82", "#d9cde0"), ("#b9786c", "#8f5a50", "#e6c5be"), ("#6f93b3", "#547392", "#c9dcec"), ("#6fa28a", "#548069", "#cfe6d8"),
               ("#b3a266", "#8a7c4c", "#e8dcb0"), ("#8a8f9e", "#6a6f7c", "#d8dce6"), ("#b08a64", "#8a6a4a", "#e6cfb4")]
        boxes, top_z = [], {}
        for i, s_ in enumerate(sites):
            cx, cy = pos[s_]
            H = min(max(math.sqrt(max(roof_a.get(s_, 0.0), 1.0)) / 2, 0.035 * span), 0.075 * span)
            k = max(1, min(nb.get(s_, 1), 6))
            cols = math.ceil(math.sqrt(k))
            rows = math.ceil(k / cols)
            cw, ch = 2 * H / cols, 1.6 * H / rows
            base_h = (0.032 + 0.010 * (i % 4)) * span
            hz = 0.0
            for j in range(k):
                gx, gy = j % cols, j // cols
                bx0, by0 = cx - H + gx * cw + 0.07 * cw, cy - 0.8 * H + gy * ch + 0.07 * ch
                h = base_h * rnd.uniform(0.75, 1.3)
                hz = max(hz, h)
                boxes.append((s_, i, bx0, by0, bx0 + 0.86 * cw, by0 + 0.86 * ch, h))
            top_z[s_] = hz
        boxes.sort(key=lambda b: (-b[3], b[2]))                # 远的先画，近的盖在上面
        floor_x, floor_y = [], []
        for s_, i, ax, ay, bx_, by_, h in boxes:
            fc, ec, rc = pal[i % len(pal)]
            ps = lambda pts: "M " + " L ".join(f"{a},{b}" for a, b in pts) + " Z"
            shadow = [P(ax + 0.02 * span, ay - 0.012 * span), P(bx_ + 0.03 * span, ay - 0.012 * span), P(bx_ + 0.03 * span, by_ - 0.012 * span), P(ax + 0.02 * span, by_ - 0.012 * span)]
            fig.add_shape(type="path", path=ps(shadow), fillcolor="rgba(0,0,0,0.30)", line=dict(width=0), layer="below")
            fig.add_shape(type="path", path=ps([P(ax, ay), P(bx_, ay), P(bx_, ay, h), P(ax, ay, h)]), fillcolor=fc, line=dict(color="#0f1a24", width=0.6), layer="below")
            fig.add_shape(type="path", path=ps([P(bx_, ay), P(bx_, by_), P(bx_, by_, h), P(bx_, ay, h)]), fillcolor=ec, line=dict(color="#0f1a24", width=0.6), layer="below")
            fig.add_shape(type="path", path=ps([P(ax, ay, h), P(bx_, ay, h), P(bx_, by_, h), P(ax, by_, h)]), fillcolor=rc, line=dict(color="#0f1a24", width=0.6), layer="below")
            for f_ in range(1, max(int(h / (0.009 * span)), 1)):   # 层线
                z_ = f_ * 0.009 * span
                a_, b_ = P(ax, ay, z_), P(bx_, ay, z_)
                floor_x += [a_[0], b_[0], None]
                floor_y += [a_[1], b_[1], None]
        fig.add_trace(go.Scatter(x=floor_x, y=floor_y, mode="lines", line=dict(color="rgba(255,255,255,0.28)", width=1), hoverinfo="skip", showlegend=False))
        tx, ty, sx_, sy_ = [], [], [], []
        for _ in range(170):                                   # 树：撒在草坪上，避开楼群和道路
            px, py = rnd.uniform(x0 + 0.02 * span, x1 - 0.02 * span), rnd.uniform(y0 + 0.02 * span, y1 - 0.02 * span)
            if all(abs(px - pos[s_][0]) > 0.11 * span or abs(py - pos[s_][1]) > 0.10 * span for s_ in sites) and abs(py - mid) > 0.035 * span \
                    and min(abs(px - (x0 + ring)), abs(px - (x1 - ring)), abs(py - (y0 + ring)), abs(py - (y1 - ring))) > 0.03 * span:
                c_, d_ = P(px, py, 0.0), P(px, py, 0.014 * span)
                sx_.append(c_[0] + 0.006 * span)
                sy_.append(c_[1])
                tx.append(d_[0])
                ty.append(d_[1])
        fig.add_trace(go.Scatter(x=sx_, y=sy_, mode="markers", marker=dict(size=10, color="rgba(0,0,0,0.35)"), hoverinfo="skip", showlegend=False))
        fig.add_trace(go.Scatter(x=tx, y=ty, mode="markers", marker=dict(size=11, color="#2f8a55", opacity=0.9, line=dict(color="#1c5a38", width=1)), hoverinfo="skip", showlegend=False))
        bpos = {s_: P(pos[s_][0], pos[s_][1], top_z.get(s_, 0.0)) for s_ in sites}
        gx0, gx1 = x0, x1 + SX * zmax
        gy0, gy1 = y0 * K, y1 * K + KZ * zmax
    fig.add_trace(go.Scatter(
        x=[bpos[s][0] for s in sites], y=[bpos[s][1] for s in sites], mode="markers+text", text=[names[s] for s in sites], textposition="top center",
        textfont=dict(color=ui.INK, size=12), customdata=sites,
        marker=dict(size=[12 + 26 * (co2[s] / co2.max()) ** 0.5 for s in sites], color=[co2[s] for s in sites], colorscale=[[0, "#1c4a6b"], [1, ui.ORANGE]],
                    line=dict(color=ui.SURFACE, width=2), opacity=0.78),
        hovertemplate="%{text}<br>碳排放 %{marker.color:,.0f} 吨/年<extra></extra>"))
    fig.update_xaxes(visible=False, scaleanchor="y", range=[bx[0], bx[1]] if up is not None else [gx0, gx1])
    fig.update_yaxes(visible=False, range=[bx[2], bx[3]] if up is not None else [gy0, gy1])
    ev = ui.chart(fig, 600, legend=False, key="dr_map", select=True)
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
