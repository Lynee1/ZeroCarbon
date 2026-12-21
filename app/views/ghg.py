import io

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui
from parkopt import ghg
from parkopt.zerocarbon import account

case, key = ui.ctx()
ui.header("温室气体盘查", "范围 1、2 按两种方法披露；范围 3 先做数据入口和核算，只披露，不进优化，也不计入国家核心指标")
res = ui.scenarios()
names = ui.zh_names(case)

c = st.columns([2, 2, 3])
stage = c[0].segmented_control("情景", [ui.S0, ui.S3], format_func=ui.SHORT.get, default=ui.S3, key="gh_stage") or ui.S3
basis = st.session_state.get("_basis", "AR6")
c[1].caption(f"GWP 版本：**{basis}**（在左侧栏切换，全站同步）")
R = res[stage]
acc = account(case, R)
tab = acc["table"].set_index("item_id")
co2 = lambda ids: float(sum((tab.at[i, "co2_t"] if i in tab.index and pd.notna(tab.at[i, "co2_t"]) else 0.0) for i in ids))

# ---------------- 范围 2 ----------------
st.markdown("### 范围 2：外购电和热")
opts = ghg.residual_options(case)
grn_default = float(sum(R.get("green", {}).values())) if R.get("green") else 0.0
c = st.columns([2, 2, 3])
green = c[0].number_input("有凭证的绿电量（MWh/年）", 0.0, 1e7, round(grn_default, 1), 100.0, key=f"gh_green_{stage}",
                          help="绿电直供、绿电交易、绿证对应的电量。默认取优化方案里的绿电；想看全部换绿电，填成外购电总量。")
pick = c[1].selectbox("剩余电量因子（基于市场法用）", list(opts), key="gh_res")
ef_res, note_res = opts[pick]
c[2].caption(f"这个因子：**{ef_res:g}** tCO2/MWh。{note_res}。中国暂时没有官方发布的剩余电量因子，这是代理值，对外披露要注明。")
S2 = ghg.scope2(case, R, green, ef_res)
heat_co2 = co2(["heat_in"])
ui.metrics([
    dict(label=f"基于地点（t）", value=f"{S2['loc'] + heat_co2:,.0f}", help=f"外购电 × 本地电网平均因子 {S2['ef_loc']:g}，不看绿电凭证。外购热力 {heat_co2:,.0f} t 已计入。", plain=True),
    dict(label="基于市场（t）", value=f"{S2['mkt'] + heat_co2:,.0f}", help=f"（外购电 − 绿电凭证）× 剩余电量因子 {S2['ef_res']:g}", plain=True),
    dict(label="零碳园区口径（t）", value=f"{S2['zc'] + heat_co2:,.0f}", help=f"（外购电 − 绿电凭证）× {S2['ef_zc']:g}，发改环资〔2025〕910 号规定，只用于零碳园区指标", plain=True),
    dict(label="绿电凭证占外购电", value=f"{S2['green'] / max(S2['table']['购电 MWh'].sum(), 1e-9):.0%}", plain=True),
])
t2 = S2["table"].copy()
t2["单位"] = t2["单位"].map(lambda x: names.get(x, x))
fig = go.Figure([ui.bar(t2["单位"], t2["基于地点 tCO2"], "基于地点", ui.BLUE), ui.bar(t2["单位"], t2["基于市场 tCO2"], "基于市场", ui.GREEN),
                 ui.bar(t2["单位"], t2["零碳园区口径 tCO2"], "零碳园区口径", ui.ORANGE)])
fig.update_layout(barmode="group", bargap=0.3)
ui.chart(fig, 320, unit="吨二氧化碳", key="gh_s2")
with st.expander("分单位明细"):
    ui.table(t2, 1)
st.caption("两种方法回答不同的问题：基于地点看“这片电网有多脏”，基于市场看“你买了什么电”。GHG Protocol 要求同时披露。"
           "外购电全是电网电、没有绿电凭证时，基于市场法等于“剩余电量因子 × 电量”，不一定等于基于地点。")

# ---------------- 其他温室气体 ----------------
st.markdown("### 范围 1：燃料之外的温室气体")
fuel = co2(["coal", "oil_mobile", "gas", "lpg", "process", "process_other"])
m = ghg.ch4_from_model(case, R, basis)
SRC = ["制冷剂泄漏（数量填补充量，千克）", "六氟化硫泄漏（数量填补充量，千克）", "污水处理 N2O（数量填进水总氮，吨）", "其他（数量填千克）"]
pre = pd.DataFrame([{"来源": SRC[0], "气体": "r410a", "数量": None, "备注": ""}, {"来源": SRC[1], "气体": "sf6", "数量": None, "备注": ""}])
ek = f"_gh_other_{key[0]}"
st.session_state.setdefault(ek, pre)
gas_names = ghg.refrigerant_choices()
ed = st.data_editor(st.session_state[ek], num_rows="dynamic", hide_index=True, width="stretch", key=f"gh_ed_{key[0]}",
                    column_config={"来源": st.column_config.SelectboxColumn(options=SRC, required=True, width="large"),
                                   "气体": st.column_config.SelectboxColumn(options=list(gas_names), format_func=gas_names.get, required=True),
                                   "数量": st.column_config.NumberColumn(min_value=0.0, format="%.2f")})
st.session_state[ek] = ed
oth = ghg.other_ghg(ed.to_dict("records"), basis)
oth_t = float(oth["tCO2e"].sum()) if len(oth) else 0.0
ui.metrics([
    dict(label="燃料燃烧和工业过程 CO₂（t）", value=f"{fuel:,.0f}", help="天然气来自优化模型；煤、油、液化气、工业过程来自案例的 accounting 表，没填就是 0", plain=True),
    dict(label=f"污水和沼气甲烷（tCO2e，{basis}）", value=f"{m['co2e']:,.0f}", help=f"模型算出 {m['tCH4']:,.1f} tCH4，GWP 取 {basis} 的 {ghg.gwp('ch4', basis):g}", plain=True),
    dict(label="你填的其他气体（tCO2e）", value=f"{oth_t:,.0f}", plain=True),
    dict(label="范围 1 合计（tCO2e）", value=f"{fuel + m['co2e'] + oth_t:,.0f}", plain=True),
])
if len(oth):
    ui.table(oth.assign(气体=oth["气体"].map(gas_names)), 2)
with st.expander(f"GWP 取值表（100 年，三个版本）"):
    ui.table(ghg.gwp_table(), 2)
    st.caption("取自 GHG Protocol 汇总的 IPCC AR4、AR5、AR6 数值（原文已存档在 data/sources/files/S011.pdf）。AR4 没有区分化石甲烷。六氟化硫的 AR6 值，IPCC 正文表和补充表可能不同（GHG Protocol 取 24,300），对外披露前请核对 IPCC 原文。"
               "混合制冷剂按组分质量比加权，组成比例是行业通用配方，尚未对照原文，可信度 C。")
    st.caption("国内各核算指南和国家清单用哪一版 GWP，我没能在公开网页上核实。搜索到的转述是：企业核算指南长期沿用第二次评估报告（甲烷 21、氧化亚氮 310），"
               "国家清单正向 AR5 过渡。这只是转述，对外披露前请对照适用的指南原文，再选上面的版本。")

# ---------------- 范围 3 ----------------
st.markdown("### 范围 3：价值链（只披露）")
f3 = ghg.factors3()
if f3.empty:
    st.info("默认因子表还是空的。先自己填因子和出处，这样也能算；因子表补充后可以从下拉里直接选。")
else:
    st.caption(f"默认因子表有 {len(f3)} 条（建材、货运、废弃物、通勤、差旅、供水），每条带发布机构、文件、年份、网址和可信度；原文还没有存档核对，"
               "多数是国家标准或地方碳普惠文件里读到的缺省值，有企业或产品自己的碳足迹数据时请优先用后者。没有的因子（如中国外购电上游、天然气上游、铁路和航班）会留空，请自行补充。")
rk = f"_gh_s3_{key[0]}"
cols3 = ghg.COLS3
st.session_state.setdefault(rk, pd.DataFrame([{c: None for c in cols3}]).iloc[0:0])
c = st.columns([3, 2])
with c[0].popover("下载和上传范围 3 数据", icon=":material/upload_file:"):
    buf = io.BytesIO()
    st.session_state[rk].reindex(columns=cols3).to_excel(buf, index=False, sheet_name="范围3")
    st.download_button("下载当前数据（xlsx）", buf.getvalue(), "范围3数据.xlsx", icon=":material/download:")
    up = st.file_uploader("上传填好的文件", type="xlsx", key="gh_s3_up")
    if up is not None and st.button("用上传的数据替换", key="gh_s3_apply"):
        try:
            x = pd.read_excel(up)
            if list(x.columns) != cols3:
                raise ValueError("列和模板不一致：" + "、".join(cols3))
            st.session_state[rk] = x
            st.rerun()
        except Exception as e:  # 上传文件可能有任何问题，统一提示
            st.error(f"读不了：{e}")
with c[1].popover("从默认因子里选一个", icon=":material/list:"):
    if f3.empty:
        st.write("暂无默认因子。")
    else:
        i = st.selectbox("因子", f3.index, format_func=lambda j: f"{f3.at[j, 'name_zh']}（{f3.at[j, 'value']:g} {f3.at[j, 'unit']}，可信度 {f3.at[j, 'quality']}）", key="gh_f3_pick")
        cat = st.selectbox("放到哪一类", ghg.CATEGORIES, key="gh_f3_cat")
        if st.button("加一行", key="gh_f3_add"):
            r = f3.loc[i]
            new = pd.DataFrame([{"类别": cat, "活动项": r["name_zh"], "活动量": None, "单位": str(r["unit"]).split("/")[-1], "因子 kgCO2e/单位": float(r["value"]),
                                 "因子出处": str(r["source"]), "可信度": str(r["quality"])}])
            st.session_state[rk] = pd.concat([st.session_state[rk], new], ignore_index=True)
            st.rerun()
e3 = st.data_editor(st.session_state[rk].reindex(columns=cols3), num_rows="dynamic", hide_index=True, width="stretch", key=f"gh_ed3_{key[0]}",
                    column_config={"类别": st.column_config.SelectboxColumn(options=ghg.CATEGORIES, required=True, width="large"),
                                   "活动量": st.column_config.NumberColumn(min_value=0.0), "因子 kgCO2e/单位": st.column_config.NumberColumn(min_value=0.0, format="%.4f"),
                                   "可信度": st.column_config.SelectboxColumn(options=["A", "B", "C"])})
st.session_state[rk] = e3
r3 = ghg.scope3(e3.to_dict("records"))
tot3 = float(r3["排放量 tCO2e"].sum()) if len(r3) else 0.0
n_ok = int((r3["状态"] == "已算").sum()) if len(r3) else 0
ui.metrics([dict(label="范围 3 已填合计（tCO2e）", value=f"{tot3:,.0f}", plain=True),
            dict(label="已算 / 已填行数", value=f"{n_ok} / {len(r3)}", plain=True),
            dict(label="覆盖的类别数（共 15 类）", value=f"{r3.loc[r3['状态'] == '已算', '类别'].nunique() if len(r3) else 0}", plain=True)])
if len(r3) and n_ok:
    by = r3[r3["状态"] == "已算"].groupby("类别")["排放量 tCO2e"].sum().sort_values()
    ui.chart(go.Figure(ui.bar(by.index, by.values, "范围 3", ui.VIOLET, horizontal=True, text=[f"{v:,.0f}" for v in by.values])).update_layout(bargap=0.4), 260, legend=False,
             unit="tCO2e", key="gh_s3")
st.caption("范围 3 没填的类别不等于没有排放，只是没算。对外披露时要写明哪些类别纳入、用的什么因子、数据是实测还是估算。")

# ---------------- 汇总与披露 ----------------
st.markdown("### 披露摘要")
s1 = fuel + m["co2e"] + oth_t
summary = pd.DataFrame([
    {"范围": "范围 1", "tCO2e": s1, "方法和边界": f"燃料燃烧、工业过程、甲烷、你填的其他气体；GWP 用 {basis}"},
    {"范围": "范围 2（基于地点）", "tCO2e": S2["loc"] + heat_co2, "方法和边界": f"外购电 × {S2['ef_loc']:g}（本地电网平均）+ 外购热力"},
    {"范围": "范围 2（基于市场）", "tCO2e": S2["mkt"] + heat_co2, "方法和边界": f"（外购电 − 绿电凭证 {S2['green']:,.0f} MWh）× {S2['ef_res']:g}（{pick}）+ 外购热力"},
    {"范围": "范围 3（已填类别）", "tCO2e": tot3, "方法和边界": f"{r3.loc[r3['状态'] == '已算', '类别'].nunique() if len(r3) else 0} 类，只披露，不计入国家核心指标"},
])
ui.table(summary, 0)
st.caption(f"情景：{ui.SHORT[stage]}。国家零碳园区核心指标只看二氧化碳的能源活动和工业过程，用 0.8325，见“零碳园区核算”页。这里的数字口径不同，不要和那一页直接相减。")
