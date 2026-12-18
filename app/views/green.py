import plotly.graph_objects as go
import streamlit as st

import ui
from parkopt.power import cert_price
from parkopt.zerocarbon import params

case, _ = ui.ctx()
p = params()
ui.header("绿电怎么配", "先定绿电比例，再找最便宜的搭配：屋顶光伏、车棚光伏、绿电交易、绿证")

c = st.columns(3)
direct = c[0].select_slider("直供比例至少", [0.0, 0.2, 0.3, 0.4, 0.5, 0.6], 0.5, format_func=lambda v: f"{v:.0%}", key="gr_direct", help="国家级零碳园区要求绿电直供比例原则上不低于 50%。这里把光伏自用算作直供。")
extra = c[1].select_slider("屋顶以外还能装多少光伏", [0.0, 0.25, 0.5, 0.75, 1.0], 0.5, format_func=lambda v: f"屋顶的 {v:g} 倍", key="gr_extra", help=f"车棚、厂区空地。单价按比屋顶贵 {p['pv_extra_premium']:g}% 估算。")
certs = c[2].segmented_control("能不能单独买绿证", [True, False], default=True, format_func=lambda v: "可以" if v else "不买，只用绿电交易", key="gr_cert")
certs = True if certs is None else certs
c = st.columns([2, 2, 1], vertical_alignment="bottom")
trade = c[0].number_input("绿电交易环境溢价（元/MWh）", 0.0, 200.0, float(case.info("green_premium_per_MWh", p["green_power_premium_jiangsu"])), 1.0, key="gr_trade")
cert = c[1].number_input("绿证价格（元/MWh）", 0.0, 200.0, float(cert_price()), 1.0, key="gr_price", disabled=not certs)
key = (direct, extra, certs, trade, cert)
if c[2].button("开始计算", type="primary", width="stretch", key="gr_run"):
    out = ui.run_with_progress(ui.compute_green, direct, extra, certs, trade, cert)
    if out is not None:
        ui.store("green", out, key)
d, key = ui.latest("green", key)
direct, extra, certs, trade, cert = key
if d is None:
    st.info("分别计算不设目标，以及绿电 50%、70%、90%、100% 的最低成本搭配，约 1 分钟。")
else:
    ok = d[d["结果"] == "可行"]
    bad = d[d["结果"] != "可行"]["绿电目标"].tolist()
    if bad:
        st.warning(f"绿电 {'、'.join(bad)} 做不到：能装的光伏不够，直供达不到 {direct:.0%}。可以增加车棚空地光伏、降低直供比例，或者引入园区外的绿电直连。")
    b, top = ok.iloc[0], ok.iloc[-1]
    if len(ok) > 1:
        ui.metrics([
            dict(label="不设目标时，绿电已占", value=f"{b['绿电占比 %']:.0f}%"),
            dict(label=f"做到 {top['绿电目标']}，每年多花（万元）", value=f"{top['比不设目标多花 万元']:,.0f}"),
            dict(label="直供比例", value=f"{top['直供占比 %']:.0f}%"),
            dict(label="单位能耗碳排放", value=f"{top['单位能耗碳排放']:.2f}", delta=f"目标 ≤ {p['zc_target_small']:g}", plain=True),
        ])
    st.subheader("每个目标用哪些电")
    fig = go.Figure([ui.bar(ok["绿电目标"], ok[k] / 1000, n, col, digits=1) for k, n, col in
                     [("直供 MWh", "光伏直供", ui.YELLOW), ("绿电交易 MWh", "绿电交易", ui.AQUA), ("绿证 MWh", "网电配绿证", ui.BLUE), ("其余网电 MWh", "普通网电", ui.MUTED)]])
    fig.update_layout(barmode="stack", bargap=0.5)
    fig.update_xaxes(type="category")
    ui.chart(fig, 360, unit="GWh/年", key="gr_mix")
    if len(ok) > 1:
        more, buy = top["比不设目标多花 万元"], top["买绿电和绿证 万元"]
        st.markdown(f"做到 {top['绿电目标']} 每年多花 {more:,.0f} 万元，占年总成本的 {more / b['年总成本 万元']:.1%}：其中买绿电或绿证 {buy:,.0f} 万元，其余 {max(0, more - buy):,.0f} 万元是满足直供比例的代价。")
        use = lambda r: r["直供 MWh"] + r["绿电交易 MWh"] + r["绿证 MWh"] + r["其余网电 MWh"]
        if use(top) < 0.995 * use(b):
            st.warning(f"为了凑够直供比例，方案少用了 {(use(b) - use(top)) / 1000:,.1f} GWh 电，主要是少装或少开热泵，燃气会多烧一些。直供比例卡得太紧不一定更减碳，优先想办法多装光伏。")
    if len(ok) and top["单位能耗碳排放"] > p["zc_target_small"]:
        st.markdown("绿电配得再满，燃气的排放还在，所以单靠绿电达不到国家目标，还要把燃气用热改成用电，见“零碳园区核算”页。")
    with st.expander("全部结果"):
        ui.table(d, 2)
with st.expander("怎么算的，哪些没算"):
    st.markdown(f"""
- 每个目标都重新优化光伏、储能、热泵和逐时运行，其他节能措施照常参加。
- **直供：** 光伏发出后在厂内用掉的电，含先存后用。绿电交易和绿证不算直供。
- **价格：** 绿电溢价默认取江苏 2026 年度绿电交易的环境均价，其他省要换成当地成交价；绿证是 2026 年电量的单独交易均价。两者都会波动。
- **车棚空地光伏：** 比屋顶贵 {p['pv_extra_premium']:g}% 是估计值，没有查到单独报价，要询价。每家厂自己装、自己用，余电按市场价上网。
- **没有算：** 园区外的绿电直连（专线投资和按容量交的输配电费）、单厂光伏超过 6 兆瓦后的上网限制、光伏造成的功率因数下降（见“电费怎么省”页）。
- 国家核算方法允许绿证电量按零碳计算；出口客户或 RE100 等可能有更严的要求，需另行确认。
""")
