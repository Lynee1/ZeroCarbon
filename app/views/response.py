import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui
from parkopt import evidence as EV
from parkopt import response as RS

case, key = ui.ctx()
ui.header("可调资源与响应", "每栋楼能调多少，电网临时要求削峰时怎么分配、大约能收多少钱")
res = ui.scenarios()
plan = res[ui.S3]
names = ui.zh_names(case)
has_ev = "flex" in case.sites and (case.sites["flex"].astype(str) == "ev").any()
has_cold = "flex" in case.sites and (case.sites["flex"].astype(str) == "cold").any()

with st.expander("可调比例（假设，可以改）", icon=":material/tune:"):
    a = st.columns(3)
    shift = a[0].slider("可转移负荷占最高负荷 %", 0, 30, 10, 1, key="rs_shift", help="空调、照明等可以错开几个小时的用电。默认 10%，和“电费怎么省”页的默认值一致，不是实测。") / 100
    ev = a[1].slider("充电桩可调比例 %", 0, 100, 60, 5, key="rs_ev", disabled=not has_ev, help="只对案例里标了充电站的楼栋有效。") / 100
    cold = a[2].slider("冷库可暂停比例 %", 0, 60, 30, 5, key="rs_cold", disabled=not has_cold, help="只对案例里标了冷库的楼栋有效。") / 100
adj = RS.adjustable(case, plan, shift, ev, cold)
adj["楼栋"] = adj["site"].map(names)

ui.metrics([dict(label="额定负荷合计（千瓦）", value=f"{adj['额定 kW'].sum():,.0f}", plain=True), dict(label="可调容量合计（千瓦）", value=f"{adj['可调 kW'].sum():,.0f}", plain=True),
            dict(label="可调容量占额定负荷",help="储能放电算在可调容量里，所以可能超过 100%", value=f"{adj['可调 kW'].sum() / adj['额定 kW'].sum():.0%}", plain=True), dict(label="储能可放电量（千瓦时）", value=f"{adj['储能 kWh'].sum():,.0f}", plain=True)])
st.subheader("每栋楼的可调能力")
fig = go.Figure()
for r_, col in zip(RS.RES_ORDER, (ui.BLUE, ui.AQUA, ui.YELLOW, ui.VIOLET)):
    if adj[r_].sum() > 0:
        fig.add_trace(ui.bar(adj["楼栋"], adj[r_], r_, col))
fig.add_trace(go.Scatter(x=adj["楼栋"], y=adj["额定 kW"], mode="markers", name="额定负荷", marker=dict(symbol="line-ew", size=26, line=dict(color=ui.INK, width=2))))
fig.update_layout(barmode="stack", bargap=0.35)
ui.chart(fig, 340, unit="千瓦（白线是各楼最高用电负荷）", key="rs_adj")
st.caption("储能只算功率和电量的余量：方案里已经按电价放电的部分，不再重复当作响应资源。可转移负荷是假设值，接入分项电表后换成实测的空调、照明负荷。")

st.subheader("紧急响应模拟")
disp = plan["dispatch"]
pk = disp.groupby(["day_type", "hour"])["购电"].sum()
dts = {str(r.day_type): r.name_zh for r in case.daytypes.itertuples()}
peak_dt = pk.groupby("day_type").max().idxmax()
peak_h = int(pk[peak_dt].idxmax())
a = st.columns(4, vertical_alignment="bottom")
dt = a[0].selectbox("响应日", list(dts), index=list(dts).index(peak_dt), format_func=dts.get, key="rs_dt")
start = a[1].number_input("开始时刻（点）", 0, 23, min(peak_h, 22), key="rs_start")
hours = a[2].number_input("持续（小时）", 1, 6, 2, key="rs_hours")
cap_total = float(adj["可调 kW"].sum())
target = a[3].number_input("电网要求削减（千瓦）", 0, int(max(cap_total * 2, 100)), int(cap_total * 0.5), 50, key="rs_target")

ref = EV.reference().table
dr = ref[ref["category"] == "demand_response"]
CITY = {"jiangsu": ("南京", "苏州", "无锡", "常州", "南通", "徐州"), "zhejiang": ("杭州", "宁波", "温州", "嘉兴"), "guangdong": ("广州", "佛山", "东莞", "珠海"), "shenzhen": ("深圳",),
        "shanghai": ("上海",), "wuhan": ("武汉",)}
city = str(case.meta.get("city", ""))
default_id = next((f"dr_price_{k}" for k, v in CITY.items() if city in v and f"dr_price_{k}" in dr.index), "dr_price_default")
ids = list(dr.index)
b = st.columns([3, 2, 3], vertical_alignment="bottom")
pid = b[0].selectbox("补贴单价参考", ids, index=ids.index(default_id), format_func=lambda i: f"{dr.at[i, 'name_zh']}（{dr.at[i, 'quality']} 级）", key="rs_pid")
price = b[1].number_input("补贴单价（元/千瓦时）", 0.0, 20.0, float(dr.at[pid, "value_num"]), 0.1, key=f"rs_price_{pid}")
b[2].caption(f"出处：{dr.at[pid, 'source']}。{dr.at[pid, 'note']}")
if dr.at[pid, "quality"] != "A":
    st.warning("需求响应单价目前没有查到 A 级（官方原文）数据，都是媒体转述或搜索摘要，且各省规则还在调整。这里只用来估算量级，正式申报以当地最新文件为准。")

sim = RS.simulate(case, plan, adj, dt, int(start), int(hours), float(target), price)
c = sim["commands"].copy()
ok = sim["delivered_kw"] / target if target else 1.0
ui.metrics([dict(label="电网要求（千瓦）", value=f"{target:,.0f}", plain=True), dict(label="能调出（千瓦）", value=f"{sim['delivered_kw']:,.0f}", plain=True),
            dict(label="达成率", value=f"{ok:.0%}", plain=True), dict(label="补贴（元）", value=f"{c['补贴 元'].sum():,.0f}", plain=True),
            dict(label="净收益（元）", value=f"{c['净收益 元'].sum():,.0f}", plain=True)])
if sim["short_kw"] > 1:
    st.warning(f"还差 {sim['short_kw']:,.0f} 千瓦调不出：这个时段各楼的可调资源或电网购电量已经用尽。可以放宽上面的可调比例，或缩短持续时间。")

fig = go.Figure()
fig.add_trace(go.Scatter(x=list(range(24)), y=sim["baseline"].values, name="基线（方案里原本的购电）", mode="lines", line=dict(color=ui.BLUE, width=2, shape="hv")))
fig.add_trace(go.Scatter(x=list(range(24)), y=sim["plan"].values, name="响应后（计划）", mode="lines", line=dict(color=ui.ORANGE, width=2, shape="hv")))
fig.add_vrect(x0=start - 0.5, x1=start + hours - 0.5, fillcolor=ui.ORANGE, opacity=0.12, line_width=0)
fig.update_xaxes(title="时", dtick=3)
ui.chart(fig, 320, unit="全园区购电，千瓦", key="rs_curve")
st.caption("没有“实际”这条线：要接入电表实时数据以后才有。现在是计划值。")

if len(c):
    c["楼栋"] = c["楼栋"].map(names)
    g = c.groupby("楼栋")[["指令 kW", "净收益 元"]].sum().sort_values("指令 kW")
    d1, d2 = st.columns([3, 4], gap="large")
    with d1:
        st.markdown("**指令分到哪些楼**")
        f2 = go.Figure(ui.bar(g.index, g["指令 kW"], "指令", ui.AQUA, horizontal=True, text=[f"{v:,.0f}" for v in g["指令 kW"]]))
        f2.update_xaxes(visible=False, range=[0, g["指令 kW"].max() * 1.3])
        f2.update_layout(bargap=0.45)
        ui.chart(f2, 300, legend=False, unit="千瓦", key="rs_split")
    with d2:
        st.markdown("**调度指令明细**　:gray[按成本从低到高依次分配]")
        ui.table(c[["楼栋", "资源", "指令 kW", "削减电量 kWh", "补贴 元", "少付电费 元", "补回电费 元", "净收益 元"]], 0)
with st.expander("这个收益是怎么算的", icon=":material/calculate:"):
    st.markdown("""
- **补贴** = 削减的电量 × 补贴单价。
- **少付电费** = 响应时段少买的电 × 该时段的分时电价（取案例里的电价曲线）。
- **补回电费**：转移的负荷当天补回，按当天最便宜的 3 个小时的电价；储能放出的电要再充回来，按最低电价除以往返效率。
- 没有计入：基线认定误差、响应不到位的考核扣减、聚合商分成、设备损耗。这些在真实结算里都会减少收益。
- 单价是情景值，不是对你们项目的承诺。
""")
