import plotly.graph_objects as go
import streamlit as st

import ui
from parkopt.zerocarbon import params

case, _ = ui.ctx()
ui.header("充电与冷库", "充电站按车辆在站时间安排充电，冷库在允许的温度范围内提前制冷，和光伏、储能一起算")
kinds = case.sites["flex"].astype(str) if "flex" in case.sites else None
ev = [] if kinds is None else case.sites.loc[kinds == "ev", "site_id"].astype(str).tolist()
cold = [] if kinds is None else case.sites.loc[kinds == "cold", "site_id"].astype(str).tolist()
if not ev and not cold:
    st.info("这个项目里没有标注充电站或冷库。在 sites 表的 flex 列填 ev（充电站）或 cold（冷库）后，这里就能计算。示范里的成都物流园已经标好。")
    st.stop()

name = ui.zh_names(case)
c = st.columns([2, 2, 1], vertical_alignment="bottom")
flex = c[0].select_slider("充电最多可以延后多少", [0.2, 0.4, 0.6, 0.8], 0.6, format_func=lambda v: f"{v:.0%}", key="fx_ev",
                          help="每小时的充电量里，最多有这个比例可以挪到车辆在站的其他时段。夜间不进场的车、急着出车的车不能挪。")
buf = c[1].select_slider("冷库可以提前或推后制冷", [1.0, 2.0, 3.0, 4.0], 2.0, format_func=lambda v: f"{v:g} 小时", key="fx_cold",
                         help="按冷库平均用电折算的小时数。库温允许范围越宽、货物越多，这个数越大。")
key = (flex, buf)
if c[2].button("开始计算", type="primary", width="stretch", key="fx_run"):
    out = ui.run_with_progress(ui.compute_flex, flex, buf)
    if out:
        ui.store("flex", out, key)
o, key = ui.latest("flex", key)
flex, buf = key
if o is None:
    st.info("要优化六次，约 1 分钟：现状、只做投资、再逐项加上充电站优化、冷库蓄冷和免基本电费。")
    st.stop()

t = o["table"].set_index("方案")
ui.metrics([
    dict(label="充电站优化，每年多省（万元）", value=f"{o['saving_ev']:,.0f}"),
    dict(label="冷库蓄冷，每年多省（万元）", value=f"{o['saving_cold']:,.0f}"),
    dict(label="两者一起做（万元）", value=f"{o['saving_both']:,.0f}", delta=f"分开相加 {o['saving_ev'] + o['saving_cold']:,.0f}", plain=True),
    dict(label="再加免基本电费（万元）", value=f"{o['saving_exempt']:,.0f}", help="2030 年前，实行两部制电价的集中式充换电设施免收需量（容量）电费。"),
])
st.subheader("每项措施多省多少")
g = t.iloc[1:]
fig = go.Figure(ui.bar(g.index.tolist()[::-1], g["比只做投资多省 万元"].tolist()[::-1], "每年多省", horizontal=True, text=[f"{v:,.0f}" for v in g["比只做投资多省 万元"][::-1]]))
fig.update_xaxes(visible=False, range=[0, max(1.0, g["比只做投资多省 万元"].max() * 1.2)])
fig.update_layout(bargap=0.45)
ui.chart(fig, 300, legend=False, unit="比“只做投资”每年多省，万元（第一行是现状，负数表示不投资更贵）", key="fx_bar")
gap = o["saving_ev"] + o["saving_cold"] - o["saving_both"]
st.markdown(f"“只做投资”已经比现状每年省 {-t.iloc[0]['比只做投资多省 万元']:,.0f} 万元。上面是在这个基础上再多省的部分。"
            + (f"两项一起做比分开相加少省 {gap:,.0f} 万元：它们和储能争的是同一份峰谷差价。" if gap > 1 else "两项一起做和分开相加基本相同，互不抢收益。"))

days = dict(zip(case.daytypes["day_type"], case.daytypes["name_zh"]))
day = st.selectbox("典型日", list(days), format_func=days.get, key="fx_day")
for sid, title in [(s, f"{name[s]}：购电曲线") for s in ev + cold]:
    st.subheader(title)
    fig = go.Figure()
    for n, col in [("只做投资", ui.MUTED), ("充电站和冷库都做", ui.BLUE), ("再加免基本电费", ui.GREEN)]:
        if sid not in ev and n == "再加免基本电费":
            continue
        x = o["results"][n]["dispatch"]
        s = x[(x["site"] == sid) & (x["day_type"] == day)].sort_values("hour")
        fig.add_trace(go.Scatter(x=s["hour"], y=s["购电"], name=n, mode="lines", line=dict(color=col, width=2, shape="hv"),
                                 hovertemplate="%{x} 时：%{y:,.0f} kW<extra>" + n + "</extra>"))
    fig.update_xaxes(title="小时", dtick=4)
    ui.chart(fig, 280, unit="从电网买的功率，kW", key=f"fxline_{sid}")
with st.expander("六种方案的明细"):
    ui.table(o["table"], 1)

with st.expander("怎么算的，哪些是假设"):
    p = params()
    kw = case.tech("ev", "charger_kW", 0.0)
    st.markdown(f"""
- **充电站：** 每天的充电量不变，每小时最多 {flex:.0%} 可以挪到车辆在站的时段（假设夜里 19 点到次日 7 点、中午 11–14 点在站），总功率不超过 {kw:,.0f} kW。没有算电池寿命和车辆出勤风险。
- **冷库：** 提前制冷，把库温压到允许范围的下限，之后少开压缩机。可提前或推后 {buf:g} 小时，压缩机最多多开 {case.tech('cold', 'up_frac', 0.4):.0%}、最多少开 {case.tech('cold', 'dn_frac', 0.6):.0%}，多制的冷量每小时散失 {case.tech('cold', 'loss_per_h', 0.03):.0%}。**库温上下限没有实测，要和冷库运营方确认，食品和药品差别很大。**
- **免基本电费：** 国家政策是 {p['ev_demand_exempt_until']:.0f} 年前，对实行两部制电价的集中式充换电设施用电免收需量（容量）电费。是否适用要看充电站是否独立报装、独立计量。
- **基本电费：** 每家都在“按容量”和“按最高功率”里选便宜的，变压器容量按现状最高负荷反推，充电站的功率不能超过变压器。
- **没有算：** 充电桩和换车的投资、车辆数量变化、充电服务收入。
""")
