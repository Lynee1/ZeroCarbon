import pandas as pd
import streamlit as st

import ui
from parkopt import instant
from parkopt.finance import evaluate

case, key = ui.ctx()
ui.header("实时测算", "拖动价格和投资额，马上看到收益变化；需要时再重新优化")
res = ui.scenarios()
base, plan = res[ui.S0], res[ui.S3]
inp = ui.finance_inputs("owner")
try:
    ref = evaluate(case, base, plan, inp)
except ValueError:
    st.info("这个案例的方案没有新增投资，不需要测算。")
    st.stop()

LAB = {"A": "已核实", "B": "可信二手", "C": "假设", "—": "无记录"}
ROWS = [("elec", "电价", -0.3, 0.3), ("gas", "天然气价", -0.3, 0.3), ("water", "自来水价", -0.3, 0.3)]
st.markdown("#### 调这些参数")
st.caption("标签是这个参数在案例里的可信度：**假设**的参数最该先去核实，它们动一动，结论可能就变。")
mv = {}
c = st.columns(3)
for i, (k, name, lo, hi) in enumerate(ROWS):
    g = instant.grade(case, k)
    mv[k] = c[i].slider(f"{name} 〔{LAB[g]}〕", int(lo * 100), int(hi * 100), 0, 5, format="%+d%%", key=f"calc_{k}") / 100
c = st.columns(3)
mv["capex"] = c[0].slider(f"投资额 〔光伏 {LAB[instant.grade(case, 'pv')]}，储能 {LAB[instant.grade(case, 'bess')]}〕", -30, 50, 0, 5,
                          format="%+d%%", key="calc_capex") / 100
mv["realise"] = c[1].slider("节约兑现率", 50, 120, 100, 5, format="%d%%", key="calc_real",
                            help="方案建成后实际拿到的节约，占模型预测的比例。100% 表示完全按预测。") / 100
if c[2].button("恢复默认", icon=":material/restart_alt:"):
    for k in ("elec", "gas", "water", "capex", "real"):
        st.session_state.pop(f"calc_{k}", None)
    st.rerun()

f = instant.quick(case, base, plan, inp, mv["elec"], mv["gas"], mv["water"], mv["capex"], mv["realise"])
a, b = instant.summary(ref), instant.summary(f)


def delta(k, unit="", d=1, inv=False):
    if a[k] is None or b[k] is None:
        return None
    x = b[k] - a[k]
    return f"{x:+,.{d}f}{unit}" if abs(x) > 1e-9 else None


ui.metrics([
    dict(label="投资（万元）", value=f"{b['投资 万元']:,.0f}", delta=delta("投资 万元", "", 0), plain=True),
    dict(label="每年少支出（万元）", value=f"{b['年节约 万元']:,.0f}", delta=delta("年节约 万元", "", 0), plain=True),
    dict(label="税后收益率", value="—" if b["税后收益率 %"] is None else f"{b['税后收益率 %']:.1f}%", delta=delta("税后收益率 %", " 个百分点"), plain=True),
    dict(label="税后回收期", value="收不回" if b["税后回收期 年"] is None else f"{b['税后回收期 年']:.1f} 年", delta=delta("税后回收期 年", " 年"), plain=True),
    dict(label=f"{int(ref['years'])} 年净现值（万元）", value=f"{b['净现值 万元']:,.0f}", delta=delta("净现值 万元", "", 0), plain=True),
])
st.caption("这一行是**推算**：沿用已算好的方案，只改价格、投资额和兑现率，再过财务模型。括号里的变化是相对默认值。"
           "方案没有重新选，所以价格大变时会略低估最优方案的收益。")

parts = [f"{n}{mv[k] * 100:+.0f}%" for k, n, *_ in ROWS if mv[k]]
if mv["capex"]:
    parts.append(f"投资额{mv['capex'] * 100:+.0f}%")
if mv["realise"] != 1:
    parts.append(f"节约兑现 {mv['realise'] * 100:.0f}%")
if parts:
    st.markdown("**当前设定**：" + "，".join(parts))

st.markdown("#### 重新优化")
st.caption("把上面的价格改进案例，现状和全部措施各求解一次（小案例约 10 秒，大案例可能要 1 分钟，占内存较大，别同时开别的大程序）。"
           "兑现率只用于上面的推算，不进优化。")
if st.button("按当前价格重新优化", icon=":material/refresh:", key="calc_go", disabled=not any(mv[k] for k in ("elec", "gas", "water")) and not mv["capex"]):
    pv_bess = {"pv": mv["capex"], "bess": mv["capex"]}
    moves = {k: mv[k] for k in ("elec", "gas", "water")} | pv_bess
    out = ui.run_with_progress(lambda prog: instant.reoptimise(case, moves, ui.ctx()[1][1], inp, prog))
    if out:
        st.session_state["_calc_out"] = (key, dict(mv), out["fin"], out["base"], out["plan"])
hit = st.session_state.get("_calc_out")
if hit and hit[0] == key:
    _, m0, f2, b2, p2 = hit
    c2 = instant.summary(f2)
    q = {k: m0[k] for k in ("elec", "gas", "water", "capex")}
    st.markdown("设定：" + "，".join([f"{n}{m0[k] * 100:+.0f}%" for k, n, *_ in ROWS if m0[k]] + ([f"投资额{m0['capex'] * 100:+.0f}%"] if m0["capex"] else [])))
    c1 = instant.summary(instant.quick(case, base, plan, inp, **q))
    t = pd.DataFrame({"指标": list(a), "默认": list(a.values()), "推算（方案不变）": list(c1.values()), "重新优化": list(c2.values())})
    ui.table(t, 1)
    tech = lambda r: {k for k, v in r["capex_by_tech"].items() if v > 1}
    ch = tech(p2) ^ tech(plan)
    st.write("设备种类" + ("没有变化" if not ch else "有变化：" + "、".join(sorted(ch))) +
             f"；投资从 {c1['投资 万元']:,.0f} 万元调整为 {c2['投资 万元']:,.0f} 万元。")
    gain = c2["净现值 万元"] - c1["净现值 万元"]
    st.write(f"重新选方案以后，净现值比“方案不变”多 **{gain:,.0f}** 万元（价格变了，换个规模更划算）。" if gain > 0.5
             else "重新选方案没有带来额外净现值，原方案已经是这组价格下的最优。")
