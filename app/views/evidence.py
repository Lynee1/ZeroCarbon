
import pandas as pd
import streamlit as st

import ui
from parkopt import evidence as EV
from parkopt import store as DISK

case, key = ui.ctx()
ui.header("证据链", "结果依赖哪些参数，每个参数从哪来、可不可靠，这次结果是怎么算出来的")
res = ui.scenarios()
h = ui.headline(res)
df = EV.ledger(case)
cnt = EV.grade_counts(df)
dep = EV.dependencies(df)

ui.metrics([dict(label=f"{g}（占比）", value=f"{n} 项 · {p:.0%}", plain=True) for g, (n, p) in cnt.items()]
           + [dict(label="可点开原文的参数", value=f"{int((df['原文链接'] != '').sum())} 项", plain=True)])

st.subheader("核心结果靠什么撑着")
st.caption("每个结论列出它用到的价格、因子、设备参数，再数一数其中有几项是假设。假设多的结论，决策前先去换成实测值。")
ui.table(dep, 0)
weak = dep.sort_values("假设", ascending=False).iloc[0]
if weak["假设"]:
    st.info(f"“{weak['结果']}”用到 {weak['依赖参数']} 项参数，其中 {weak['假设']} 项是假设：{weak['主要假设']}。")

st.subheader("这次结果是怎么算出来的")
recs = DISK.records(key[0], key[1])
c1, c2 = st.columns(2, gap="large")
with c1:
    st.markdown("**运行记录**")
    st.markdown(f"- 案例：{ui.display_name(case.name)}\n- 案例文件指纹（SHA-256）：`{key[0]}`\n- 代码和参考数据版本：`{DISK.code_version()}`\n- 影子碳价：{key[1] if key[1] is not None else '案例默认'} 元/吨")
    st.caption("案例文件、代码或参考数据任何一处变了，指纹或版本就会变，旧结果自动作废，不会拿旧数当新数。")
with c2:
    st.markdown("**已保存的结果**")
    if recs:
        TASK = {"scenarios": "四个情景", "alloc": "内部交易分摊", "tornado": "敏感性", "pareto": "成本—碳排放", "bill": "电费", "green": "绿电", "surplus": "余电", "flex": "充电与冷库"}
        r = pd.DataFrame(recs)
        r["任务"] = r["task"].map(lambda t: TASK.get(t, t))
        r["种类"] = r["kind"].map({"pre": "预先算好", "last": "最近一次"})
        r["状态"] = r.apply(lambda x: "有效" if x["valid"] else f"作废：{x['why']}", axis=1)
        st.dataframe(r[["任务", "种类", "at", "secs", "状态"]].rename(columns={"at": "求解时间", "secs": "用时 秒"}), hide_index=True, width="stretch")
    else:
        st.caption("这个案例还没有保存的结果。打开各页并点计算后，结果会记在这里。")

st.subheader("参数清单")
f = st.columns([2, 2, 3], vertical_alignment="bottom")
sel = f[0].multiselect("分级", list(EV.GRADE.values()), default=list(EV.GRADE.values()), key="ev_grade")
tabs = f[1].multiselect("表", sorted(df["表"].unique()), default=["价格与因子", "设备参数"], key="ev_sheet")
q = f[2].text_input("搜索名称或出处", key="ev_q")
v = df[df["分级"].isin(sel) & df["表"].isin(tabs)]
if q:
    v = v[v.apply(lambda r: q in " ".join(map(str, r.values)), axis=1)]
st.dataframe(v[["表", "名称", "数值", "单位", "分级", "出处", "原文链接", "查阅日期"]], hide_index=True, width="stretch", height=420,
             column_config={"原文链接": st.column_config.LinkColumn("原文", display_text="打开"), "数值": st.column_config.NumberColumn(format="localized")})
st.caption("分级对应 A/B/C：已核实 = 官方文件或实测；可信二手 = 行业报告或可靠转引；假设 = 模型或经验取值。出处写了参考库编号的，原文链接和查阅日期取自 data/reference。")

st.subheader("导出证据包")
hl = {k: (None if isinstance(x, float) and x == float("inf") else x) for k, x in h.items()}
blob = EV.pack(case.name, key[0], key[1], DISK.code_version(), recs, df, hl)
st.download_button("下载证据包（JSON）", blob, f"证据包_{case.name}.json", "application/json", icon=":material/download:",
                   help="含案例指纹、代码版本、核心结果、全部参数和出处，并附整包哈希，留档或交给审核方用。")
