import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui

case, _ = ui.ctx()
ui.header("投资方案", "四个情景逐级加入措施，比较投入和效果")
res = ui.scenarios()
base = res[ui.S0]

rows = []
for n, r in res.items():
    cash = (base["cash_cost"] - r["cash_cost"]) / 1e4
    rows.append({"情景": ui.SHORT[n], "总投资 万元": r["capex"] / 1e4, "每年少支出 万元": cash,
                 "静态回收期 年": r["capex"] / 1e4 / cash if cash > 1e-6 else None, "年化总成本 万元": r["cost"] / 1e4,
                 "碳排放 t/年": r["emis"], "较现状减碳 %": (1 - r["emis"] / base["emis"]) * 100,
                 "新鲜水 万m³/年": r["water"] / 1e4, "较现状节水 %": (1 - r["water"] / base["water"]) * 100})
ui.table(pd.DataFrame(rows))
st.caption("年化总成本 = 投资按寿命折成的年金 + 运维 + 能源、水和污水处理支出。优化目标就是让它最小。")

name = st.segmented_control("查看情景", list(res), format_func=ui.SHORT.get, default=ui.S3, key="plan_scenario") or ui.S3
r = res[name]

a, b = st.columns([2, 3], gap="large")
with a:
    st.markdown("#### 设备清单")
    if len(r["capacities"]):
        ui.table(ui.rename_sites(r["capacities"], case), 0, height=380)
    else:
        st.info("这个情景不新增投资。")
with b:
    st.markdown("#### 每年的钱花在哪里")
    k = [x for x in r["costs"] if abs(base["costs"][x]) + abs(r["costs"][x]) > 1]
    series = [ui.bar(k, [base["costs"][x] / 1e4 for x in k], "现状", ui.MUTED)]
    if name != ui.S0:
        series.append(ui.bar(k, [r["costs"][x] / 1e4 for x in k], ui.SHORT[name], ui.BLUE))
    fig = go.Figure(series)
    fig.update_layout(barmode="group", bargap=0.45)
    ui.chart(fig, 380, legend=len(series) > 1, unit="万元/年", key="costs")

st.markdown("#### 典型日运行")
names = ui.zh_names(case)
days = dict(zip(case.daytypes["day_type"], case.daytypes["name_zh"]))
c = st.columns(2)
s = c[0].selectbox("企业", case.enterprises, format_func=names.get, key="plan_site")
d = c[1].selectbox("典型日", case.day_types, format_func=lambda x: days.get(x, x), key="plan_day")
sub = r["dispatch"][(r["dispatch"]["site"] == s) & (r["dispatch"]["day_type"] == d)]


def stack(cols: list[tuple[str, str]], title: str, where):
    used = [(x, col) for x, col in cols if sub[x].abs().sum() > 1e-3]
    with where:
        st.markdown(f"**{title}**")
        if not used:
            st.info("这家企业没有这类需求。")
            return
        fig = go.Figure([ui.bar(sub["hour"], sub[x], x, col) for x, col in used])
        fig.update_traces(marker_line_width=1, hovertemplate="%{y:,.0f} kW")
        fig.update_layout(barmode="stack", bargap=0.15, hovermode="x unified")
        fig.update_xaxes(dtick=4, ticksuffix=" 时")
        ui.chart(fig, 320, unit="kW", key=title)


x, y = st.columns(2, gap="large")
stack([("购电", ui.BLUE), ("光伏自用", ui.YELLOW), ("储能放电", ui.GREEN)], "电从哪里来", x)
stack([("锅炉蒸汽", ui.ORANGE), ("管网蒸汽", ui.AQUA), ("锅炉低温热", ui.MAGENTA), ("热泵", ui.VIOLET)], "热从哪里来", y)

with st.expander("分企业年度台账与污水厂运行"):
    ui.table(ui.rename_sites(r["ledger"], case))
    ui.table(pd.DataFrame({"园区污水厂": list(r["park"]), "数值": list(r["park"].values())}), 2)
