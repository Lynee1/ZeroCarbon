import io

import pandas as pd
import streamlit as st

import ui
from parkopt import actions as A

case, key = ui.ctx()
ui.header("行动看板", "把优化结果变成要做的事：派工、审批、验收，最后用实测数据闭环")
res = ui.scenarios()
base, plan = res[ui.S0], res[ui.S3]
names = ui.zh_names(case)
SK = f"_act_{key[0]}"

df0 = A.build(case, base, plan, names)
if df0.empty:
    st.info("这个案例的优化方案没有新增设备，也没有调度或采购指令。")
    st.stop()
if SK not in st.session_state:
    st.session_state[SK] = df0
df = st.session_state[SK]

with st.expander("保存和恢复进度"):
    st.markdown("进度只存在这次打开的页面里，**关掉就没了**（上传的数据不写服务器磁盘）。需要保留就下载，下次再上传。")
    buf = io.BytesIO()
    df.to_excel(buf, index=False, sheet_name="行动清单")
    st.download_button("下载进度", buf.getvalue(), "行动清单.xlsx", icon=":material/download:")
    up = st.file_uploader("上传之前下载的进度", type="xlsx", key="act_up")
    if up is not None and st.button("用上传的进度替换"):
        try:
            x = pd.read_excel(up).fillna("")
            if list(x.columns) != A.COLS:
                raise ValueError("列和当前格式不一致")
            if set(x["编号"]) != set(df0["编号"]):
                raise ValueError("编号和当前方案对不上，可能是换了案例或方案变了")
            if not x["状态"].isin(A.STATUS).all():
                raise ValueError("状态必须是：" + "、".join(A.STATUS))
            st.session_state[SK] = x
            st.rerun()
        except Exception as e:  # 上传文件可能有任何问题，统一提示
            st.error(f"读不了：{e}")

b = A.board(df)
cols = st.columns(len(A.STATUS))
for c, s in zip(cols, A.STATUS):
    c.metric(s, b["counts"][s], border=True, height="stretch")
ui.metrics([
    dict(label="总投资（万元）", value=f"{b['invest']:,.0f}", plain=True),
    dict(label="已放行投资（万元）", value=f"{b['released']:,.0f}", delta=f"占 {b['released'] / b['invest']:.0%}" if b["invest"] else None, plain=True),
    dict(label="已投运的分摊年回报（万元）", value=f"{b['live_saving']:,.0f}", plain=True),
    dict(label="已投运的分摊减碳（t/年）", value=f"{b['live_cut']:,.0f}", plain=True),
])
st.progress(sum(b["counts"][s] * (i + 1) for i, s in enumerate(A.STATUS)) / (len(df) * len(A.STATUS)), text="整体进度（每条按所处阶段计）")

st.markdown("#### 行动清单")
st.caption("在表里直接改“状态”“审批人”“日期”“备注”。“分摊”列是按投资额占比把方案总数摊下来的，不是单项测算。")
ed = st.data_editor(df, hide_index=True, width="stretch", key=f"act_ed_{key[0]}", disabled=[c for c in A.COLS if c not in ("状态", "审批人", "日期", "备注")],
                    column_config={"状态": st.column_config.SelectboxColumn(options=A.STATUS, required=True),
                                   "投资 万元": st.column_config.NumberColumn(format="%.0f"),
                                   "分摊年回报 万元": st.column_config.NumberColumn(format="%.1f"),
                                   "设施全生命周期总价 万元": st.column_config.NumberColumn(format="%.0f", help="年回报按 20 年、案例折现率折成现值后的合计"),
                                   "分摊减碳 t/年": st.column_config.NumberColumn(format="%.0f")})
if not ed.equals(df):
    st.session_state[SK] = ed
    st.rerun()
if ((ed["状态"] != A.STATUS[0]) & (ed["审批人"].astype(str).str.strip() == "")).any():
    st.warning("有的条目已经离开“待审批”，但还没写审批人。", icon=":material/warning:")

st.markdown("#### 投运后闭环")
live = ed[ed["状态"].isin(A.STATUS[3:])]
if live.empty:
    st.info("还没有“已投运”的条目。投运以后，在这里填实测的年节约，和预计对比、算分成。")
else:
    exp = float(live["分摊年回报 万元"].sum())
    c = st.columns(3)
    meas = c[0].number_input("实测年节约（万元）", 0.0, 1e6, 0.0, 10.0, key="act_meas",
                             help="用电表、气表按“收益结算”页的方法核定，不要拿账单直接减。")
    share = c[1].slider("服务方分成", 0, 100, round(case.info("emc_share", 0.7) * 100), format="%d%%", key="act_share") / 100
    c[2].metric("预计年节约（万元）", f"{exp:,.0f}", help="已投运条目的分摊年回报合计")
    if meas > 0:
        z = A.closure(exp, meas, share)
        ui.metrics([dict(label="达成率", value="—" if z["rate"] is None else f"{z['rate']:.0%}", plain=True),
                    dict(label="结论", value=z["verdict"], plain=True),
                    dict(label="服务方分成（万元）", value=f"{z['provider']:,.1f}", plain=True),
                    dict(label="业主留存（万元）", value=f"{z['owner']:,.1f}", plain=True)])
        st.caption("达成率不低于 90% 算通过，80%–90% 关注，低于 80% 要查原因（天气、产量、设备故障、参数假设）。"
                   "分成按实测节约算，实测核定请用“收益结算”页，那里有基线模型的合格检查。")
    else:
        st.caption("填入实测值后显示达成率和分成。")
    st.caption("把已投运条目改成“已验证”，表示节约量已经用实测数据核定。")
