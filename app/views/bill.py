import plotly.graph_objects as go
import streamlit as st

import ui

case, _ = ui.ctx()
ui.header("电费怎么省", "用电总量不变，换个时间用、换个方式计费、把功率因数提上来")

c = st.columns([2, 3, 1], vertical_alignment="bottom")
shift = c[0].select_slider("有多少用电可以错峰", [0.0, 0.05, 0.1, 0.15, 0.2, 0.3], 0.1, format_func=lambda v: f"{v:.0%}", key="bl_shift",
                           help="每小时最多能挪走的比例，只能挪到同一天。制冷、蓄冷、清洗、充电一般可以挪，连续生产线不行。")
now = c[1].segmented_control("现在的基本电费怎么交", ["demand", "capacity"], default="demand", key="bl_now",
                             format_func={"demand": "按最高功率（需量）", "capacity": "按变压器容量"}.get) or "demand"
key = (shift, now)
if c[2].button("开始计算", type="primary", width="stretch", key="bl_run"):
    out = ui.run_with_progress(ui.compute_bill, shift, now)
    if out:
        ui.store("bill", out, key)
o, key = ui.latest("bill", key)
if o is None:
    st.info("要优化五次，约 1 分钟：现状、只错峰、再选计费方式、只做投资、全部一起做。")
else:
    t = o["table"]
    ui.metrics([
        dict(label="只错峰，每年省（万元）", value=f"{o['shift_save']:,.0f}"),
        dict(label="再选对计费方式，多省（万元）", value=f"{o['basic_save']:,.0f}"),
        dict(label="和投资方案一起做，每年共省（万元）", value=f"{o['joint']:,.0f}", delta=f"比只做投资多 {o['joint'] - o['invest']:,.0f}", plain=True),
    ])
    _b0 = o["bills"]["现状"]
    _dem, _cap = float(_b0["若按最高功率 万元"].sum()), float(_b0["若按容量 万元"].sum())
    if o["basic_save"] < 0.5:
        st.info(f"“再选计费方式”没有多省，不是没算：这个案例里每家都是“按最高功率”比“按变压器容量”便宜（全园区按最高功率 {_dem:,.0f} 万元/年，按容量 {_cap:,.0f} 万元/年），"
                f"原来就按最高功率交费的话，已经是更省的方式，所以“只错峰”和“错峰＋选计费方式”结果一样。"
                f"如果现在是按变压器容量交费，改按最高功率每年能省约 {max(_cap - _dem, 0):,.0f} 万元；把上面“现在的基本电费怎么交”选成“按变压器容量”再点一次“开始计算”，就能看到这一项。")
    else:
        st.success(f"选对计费方式每年多省 {o['basic_save']:,.0f} 万元：按最高功率 {_dem:,.0f} 万元/年，按容量 {_cap:,.0f} 万元/年（现状用电，未错峰）。")
    with st.expander("每家企业：两种计费方式各要多少钱"):
        _c = _b0[["site_id", "变压器 kVA", "最高购电 kW", "若按最高功率 万元", "若按容量 万元"]].copy()
        _c["更便宜的是"] = ["按最高功率" if a <= b else "按变压器容量" for a, b in zip(_c["若按最高功率 万元"], _c["若按容量 万元"])]
        _c["每年差额 万元"] = (_c["若按最高功率 万元"] - _c["若按容量 万元"]).abs()
        ui.table(ui.rename_sites(_c.rename(columns={"site_id": "企业"}), case), 1)
        _dc, _cc = case.info("demand_charge_per_kW_month", 0.0), case.info("capacity_charge_per_kVA_month", 0.0)
        st.caption(f"按最高功率交费，最高购电低于变压器容量的 {(_cc / _dc if _dc else 0):.0%}（= 容量电价 {_cc:g} ÷ 需量电价 {_dc:g}）时更便宜。容量是按最高负荷、70% 负载率反推的假设值，请填实际变压器容量。")
    st.subheader("几种做法比一比")
    g = t.iloc[1:].iloc[::-1]
    fig = go.Figure(ui.bar(g["方案"], g["比现状每年省 万元"], "每年省", horizontal=True, text=[f"{v:,.0f}" for v in g["比现状每年省 万元"]]))
    fig.update_xaxes(visible=False, range=[0, g["比现状每年省 万元"].max() * 1.15])
    fig.update_layout(bargap=0.45)
    ui.chart(fig, 260, legend=False, unit="每年比现状省，万元（已扣投资年金）", key="bl_cmp")
    d = o["overlap"]
    if d > 5:
        st.markdown(f"分开算再相加会多算 {d:,.0f} 万元：错峰和储能赚的是同一份峰谷差价，一起做时不能重复计。")
    elif d < -5:
        st.markdown(f"一起做比分开做再相加还多省 {-d:,.0f} 万元：改按变压器容量交费后，储能可以在低谷多充电，不用担心推高最高功率。")
    with st.expander("五种做法的明细"):
        ui.table(t)

    st.subheader("挪完以后，一天的购电曲线")
    days = dict(zip(case.daytypes["day_type"], case.daytypes["name_zh"]))
    day = st.selectbox("典型日", list(days), format_func=days.get, key="bl_day")
    fig = go.Figure()
    for n, col in [("现状", ui.MUTED), ("只错峰", ui.YELLOW), ("投资、错峰、计费一起优化", ui.BLUE)]:
        x = o["results"][n]["dispatch"]
        s = x[x["day_type"] == day].groupby("hour")["购电"].sum() / 1000
        fig.add_trace(go.Scatter(x=s.index, y=s.values, name=n, mode="lines", line=dict(color=col, width=2, shape="hv"), hovertemplate="%{x} 时：%{y:.1f} MW<extra>" + n + "</extra>"))
    fig.update_xaxes(title="小时", dtick=4)
    ui.chart(fig, 320, unit="各企业合计购电，MW", key="bl_curve")

    st.subheader("每家的基本电费和功率因数")
    which = st.segmented_control("看哪种情况", ["现状", "只做投资方案", "投资、错峰、计费一起优化"], default="投资、错峰、计费一起优化", key="bl_which") or "现状"
    b = ui.rename_sites(o["bills"][which].rename(columns={"site_id": "企业"}), case)
    loss, cap, save = b["功率因数增减 万元"].sum(), b["补偿投资 万元"].sum(), b["补偿后每年省 万元"].sum()
    if loss > 1:
        st.warning(f"功率因数低于 0.90 的企业每年要多交约 {loss:,.0f} 万元，上面的节省还没有扣掉这笔钱。光伏减少了从电网买的电，无功却没有减少，所以功率因数会下降。"
                   f"装无功补偿约需 {cap:,.0f} 万元，每年可省 {save:,.0f} 万元；光伏逆变器也能承担一部分。")
    ui.table(b.drop(columns=["容量为假设", "功率因数为假设"]), 2)
    guess = [n for n, k in (("变压器容量", "容量为假设"), ("功率因数", "功率因数为假设")) if b[k].any()]
    if guess:
        st.caption(f"{'和'.join(guess)}是假设值：容量按最高负荷、70% 负载率反推，现在的功率因数按 0.90。请在 sites 表的 transformer_kVA 和 power_factor 列填实际值。")
with st.expander("怎么算的"):
    cc, dc = case.info("capacity_charge_per_kVA_month", 0.0), case.info("demand_charge_per_kW_month", 0.0)
    st.markdown(f"""
- **错峰：** 同一天内挪动，用电总量不变。没有计算夜班补贴等人工成本。
- **基本电费：** 按容量 {cc:g} 元/kVA·月，或按最高功率 {dc:g} 元/kW·月。最高功率低于变压器容量的 {cc / dc if dc else 0:.1%} 时，按最高功率更便宜。合同需量不能低于容量的 40%，每季度可以换一次（发改办价格〔2016〕1583 号）。
- **功率因数：** 标准 0.90，每低 0.01 加收 0.5%，达到 0.95 减收 0.75%（（83）水电财字第 215 号）。按全年平均估算，实际按月计算；加收的基数没有剔除政府性基金，略微偏高。
- 无功补偿按 200 元/kvar 估算，正式方案要询价。
""")
