import plotly.graph_objects as go
import streamlit as st

import ui

case, _ = ui.ctx()
n = len(case.enterprises)
ui.header("成本分摊", "联合建设以后，每家该承担多少、能省多少")
if n > 8:
    st.warning("企业超过 8 家，当前算法要算的组合太多，暂不支持。")
    st.stop()
if st.button("计算分摊方案", type="primary", key="alloc_run"):
    out = ui.run_with_progress(ui.compute_allocation)
    if out:
        ui.store("alloc", out)
out = ui.stored("alloc")
if out is None:
    st.info(f"要比较 {2 ** n - 1} 种合作组合（单干、两两合作……全园区联合），约需 1–2 分钟。")
    st.stop()

t = ui.rename_sites(out["table"], case)
total = t["相对现状节约 万元"].sum()
ui.metrics([
    dict(label="全园区年净节约（万元）", value=f"{total:,.0f}"),
    dict(label="其中靠合作得到的（万元）", value=f"{out['grand_saving']:,.0f}", plain=True,
         delta=f"占 {out['grand_saving'] / total:.1%}" if total > 0 else None),
    dict(label="方案是否稳定", value="稳定" if out["in_core"] else "不稳定",
         help="稳定：没有任何一家或几家企业单独行动会更划算。"),
])
if not out["in_core"]:
    st.warning("下面这些组合自己合作会更划算，需要调整分摊：")
    ui.table(ui.rename_sites(out["core_violations"], case))

st.markdown("#### 每家企业每年净节约")
own = t["现状年成本 万元"] - t["单干最优 万元"]
fig = go.Figure([ui.bar(t["企业"], own, "自己改造就能省的", ui.BLUE),
                 ui.bar(t["企业"], t["分到的联合节约 万元"], "联合后多省的", ui.ORANGE)])
fig.update_layout(barmode="stack", bargap=0.6)
ui.chart(fig, unit="万元/年", key="sharing")
ui.table(t)
st.caption("联合节约按 Shapley 值分配：看每家企业加入各种合作组合时平均带来多少节约，带来得多就分得多。")
with st.expander("所有合作组合"):
    ui.table(ui.rename_sites(out["coalitions"], case))
