from pathlib import Path

import pandas as pd
import streamlit as st

import ui
from parkopt.portfolio import FOCUS, TYPES, quick_stats
from screen import build

if st.session_state.pop("_opened", False):
    st.switch_page("views/screen.py")
ui.header("设施总览", "工厂、园区、校园、政府机关放在一起看：现状有多大差距，哪里最值得先做")
rows = ui.portfolio_rows()
if not rows:
    st.info("没有可用的项目。")
    st.stop()
df = pd.DataFrame([r["stats"] for r in rows])
df["路径"] = [str(r["path"]) for r in rows]
ui.metrics([
    dict(label="设施数量", value=f"{len(df)}"),
    dict(label="建筑", value=f"{df['建筑数'].sum():,.0f} 栋"),
    dict(label="年用电（GWh）", value=f"{df['用电 GWh'].sum():,.0f}"),
    dict(label="年碳排放（万吨）", value=f"{df['碳排放 t'].sum() / 1e4:,.1f}", help="国家零碳园区口径：外购电按 0.8325，已有光伏自用的电不计，燃气、外购热力、柴油另计。"),
])


@st.cache_data(show_spinner=False)
def _returns(path: str, mtime: int, cp) -> dict:
    """从预处理结果库取“全部措施”相对现状的投资和节约；没有预处理结果就留空，不现场求解。"""
    from parkopt import store
    hit = store.load(store.file_digest(path), cp, "scenarios")
    if not hit:
        return {}
    res = hit[0]
    a, b = res[ui.S0], res[ui.S3]
    cash = (a["cash_cost"] - b["cash_cost"]) / 1e4
    return {"投资 万元": b["capex"] / 1e4, "年节约 万元": cash, "回收期 年": b["capex"] / 1e4 / cash if cash > 1e-6 else None,
            "减碳 %": (1 - b["emis"] / a["emis"]) * 100 if a["emis"] else None}


cp = st.session_state.get("_key", (None, None))[1]
ret = pd.DataFrame([_returns(p, Path(p).stat().st_mtime_ns, cp) for p in df["路径"]], columns=["投资 万元", "年节约 万元", "回收期 年", "减碳 %"])
df = pd.concat([df, ret], axis=1)
if df["投资 万元"].notna().any():
    ok = df[df["投资 万元"].notna() & (df["年节约 万元"] > 0)]
    ui.metrics([
        dict(label="建议投资合计（万元）", value=f"{df['投资 万元'].sum():,.0f}", plain=True),
        dict(label="每年少支出合计（万元）", value=f"{df['年节约 万元'].sum():,.0f}", plain=True),
        dict(label="合计静态回收期", value=ui.years(ok["投资 万元"].sum() / ok["年节约 万元"].sum()) if len(ok) else "—", plain=True),
        dict(label="平均减碳", value=f"{df['减碳 %'].mean():.0f}%", plain=True),
    ])
    st.caption("以上是各设施“全部措施”情景相对现状的合计（静态回收期，不含税和贷款），来自预先算好的结果；"
               "示范和情景模拟案例用的是示范数据或假设值，仅供演示。")
have = [t for t in TYPES if (df["类型"] == t).any()]
kind = st.segmented_control("设施类型", have, default=have[0], key="pf_type") or have[0]
st.caption(f"{kind}：{FOCUS[kind]}")
sub = df[df["类型"] == kind].reset_index(drop=True)
cols = ["名称", "城市", "建筑数", "面积 万m²", "用电 GWh", "单位面积用电 kWh/m²", "碳排放 t", "单位能耗碳排放", "投资 万元", "年节约 万元", "回收期 年", "减碳 %", "已有光伏 kWp"]
show = sub.assign(名称=sub["名称"].map(ui.display_name))[[c for c in cols if sub[c].notna().any()]]
ui.table(show, 2)
st.caption("单位能耗碳排放的国家目标是 0.2，数字越小越好。没有填面积的项目不显示单位面积数字。")

st.subheader("看一个设施")
pick = st.selectbox("选择设施", sub["路径"].tolist(), format_func=lambda p: ui.display_name(sub.loc[sub["路径"] == p, "名称"].iloc[0]), key="pf_pick")
c = st.columns([1, 1, 3], vertical_alignment="center")
c[0].button("进入这个项目", type="primary", key="pf_open", on_click=ui.open_project, args=(pick,), width="stretch")
if c[1].button("看三维场景和节能潜力", key="pf_scene", width="stretch"):
    ui.store("pf_scene", pick, ("scene", pick))
if ui.stored("pf_scene", ("scene", pick)):
    case, base, plan = ui.two_scenarios(pick)
    st.iframe(build(case, base, plan, ui.display_name(case.name), pick.startswith(str(ui.ROOT / "data" / "cases")), mini=True), height=440)
    saving, capex = (base["cash_cost"] - plan["cash_cost"]) / 1e4, plan["capex"] / 1e4
    ui.metrics([
        dict(label="建议投资（万元）", value=f"{capex:,.0f}"),
        dict(label="每年少支出（万元）", value=f"{saving:,.0f}"),
        dict(label="静态回收期", value=ui.years(capex / saving) if saving > 0 else "—"),
        dict(label="碳排放（模型口径）", value=f"{plan['emis']:,.0f} t", delta=f"{plan['emis'] / base['emis'] - 1:.0%}", delta_color="inverse"),
    ])
    st.caption("结果来自模型的“全部措施”情景，是示范数据上的演示，不代表任何真实设施。")
