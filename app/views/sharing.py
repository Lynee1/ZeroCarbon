import plotly.graph_objects as go
import streamlit as st

import ui

case, _ = ui.ctx()
n = len(case.enterprises)
ui.header("平台内部交易系统", "联合建设后，各家在平台内部如何结算：每家分到多少，设施全生命周期总价是多少")
import pandas as pd
st.markdown("### 第三方机构同时管理多个园区：怎么联合建设")
st.caption("选几个由同一家第三方机构管理的园区或设施，比较五种联合建设方案。各设施的投资和节约来自预先算好的“全部措施”结果；"
           "采购降价、储能共享、聚合增收这几个比例是**假设值**，没有可靠的行业数据，请按询价和实测调整。")
from pathlib import Path
from parkopt import SCENARIOS as _SC, store as _store


def _joint_row(path, cp):
    """一个设施“全部措施”相对现状的投资、年节约、光伏自发自用情况，来自预处理结果；没有就返回 None。（写在页面里，不依赖会被缓存的旧模块）"""
    hit = _store.load(_store.file_digest(path), cp, "scenarios")
    if not hit:
        return None
    names = list(_SC)
    a_, b_ = hit[0][names[0]], hit[0][names[-1]]
    fl = b_.get("pv_flow") or {}
    return {"capex": b_["capex"] / 1e4, "saving": (a_["cash_cost"] - b_["cash_cost"]) / 1e4, "storage": float(b_["capex_by_tech"].get("储能", 0.0)) / 1e4,
            "gen": float(fl.get("发电", 0.0)), "own": float(fl.get("当时自用", 0.0) + fl.get("存入储能", 0.0)), "use": float(b_.get("use_MWh") or 0.0)}


_cp = st.session_state.get("_key", (None, None))[1]
_cands = {}
for _p in ui.case_files():
    _r = _joint_row(_p, _cp)
    if _r:
        _cands[ui.display_name(_p.stem)] = _r
_pick = st.multiselect("选择园区或设施", list(_cands), default=list(_cands)[:4], key="jt_pick")
if len(_pick) < 2:
    st.info("至少选两个。没有预处理结果的案例不会出现在这里。")
else:
    _c = st.columns(3)
    _buy = _c[0].slider("统一采购降价（%）", 0, 15, 5, key="jt_buy", help="假设值：几个园区合并招标、统一设计，设备和施工单价能降多少。") / 100
    _sto = _c[1].slider("共享储能可少装（%）", 0, 40, 20, key="jt_sto", help="假设值：各园区的用电高峰不同时，合用储能总容量能少装多少。需要有共享或租赁的运营方式。") / 100
    _agg = _c[2].slider("聚合运营增收（占年节约 %）", 0, 15, 3, key="jt_agg", help="假设值：作为一个整体参与电力市场的额外收益。政策允许聚合参与，但没有条文保证收益更高。") / 100
    S = {k: _cands[k] for k in _pick}
    cap0, sav0 = sum(v["capex"] for v in S.values()), sum(v["saving"] for v in S.values())
    sto0 = sum(v["storage"] for v in S.values())
    gen, own, use = (sum(v[k] for v in S.values()) for k in ("gen", "own", "use"))
    own_gen, own_use = (own / gen if gen else 0.0), (own / use if use else 0.0)
    ok_dc = own_gen >= 0.6 and own_use >= 0.3
    rows = [
        ("A 各园区各自建设（基准）", cap0, sav0, "—", "各自备案、各自招标、各自运维。"),
        ("B 统一采购、统一设计", cap0 * (1 - _buy), sav0, "无专门政策，属常规商务做法。", "各园区设备标准不一、工期不同步时，降价空间会缩小。"),
        ("C 共享储能", cap0 - sto0 * _sto, sav0, "分布式光伏可通过微电网、源网荷储一体化、虚拟电厂聚合参与调度（国能发新能规〔2025〕7号第三十四条，官方已核实）。",
         "要有跨园区的共享或租赁方式；储能放电不一定能核发绿证（2025 年征求意见稿，未核实最终效力）。"),
        ("D 聚合运营（统一参与电力市场）", cap0, sav0 * (1 + _agg), "电源和负荷不是同一主体时，可分别注册并以聚合形式参与市场（发改能源〔2025〕650号第十二条，官方已核实）。",
         "聚合收益没有条文保证；仍要承担输配电费、系统运行费和政策性交叉补贴。"),
        ("E 多用户绿电直连（统一绿电）", cap0, sav0, "发改能源〔2026〕688号：园区、零碳园区可组成多用户绿电直连，主责单位可由园区管委会或第三方机构组建；自发自用占可用发电量不低于 60%、占总用电量不低于 30%（2030 年前不低于 35%）（官方已核实）。",
         "设施管理公司没有被点名，只能算“第三方机构”（解读）；不满足比例就不能按绿电直连。"),
        ("F 组合：B＋C＋D", cap0 * (1 - _buy) - sto0 * _sto * (1 - _buy), sav0 * (1 + _agg), "同 B、C、D。", "三项假设叠加，不确定性也叠加。"),
    ]
    jt = pd.DataFrame([{"方案": n, "总投资 万元": a, "年节约 万元": b, "静态回收期 年": a / b if b > 1e-9 else None,
                        "比各自建设：投资少 万元": cap0 - a, "比各自建设：年多省 万元": b - sav0, "政策依据": pol, "主要风险": risk} for n, a, b, pol, risk in rows])
    ui.metrics([dict(label="所选设施合计投资（万元）", value=f"{cap0:,.0f}", plain=True), dict(label="合计年节约（万元）", value=f"{sav0:,.0f}", plain=True),
                dict(label="光伏自发自用占发电量", value=f"{own_gen:.0%}", plain=True, help="自发自用含存入储能再用掉的部分。"),
                dict(label="光伏自发自用占总用电量", value=f"{own_use:.0%}", plain=True)])
    (st.success if ok_dc else st.warning)(
        f"按绿电直连的比例条件（占发电量 ≥ 60%，占用电量 ≥ 30%）：{'合并后满足' if ok_dc else '合并后不满足，方案 E 不成立'}。"
        "这是用预算结果里的光伏自用量估的，正式申请要按项目的实际接线和电量核算。")
    st.dataframe(jt, hide_index=True, width="stretch", column_config={
        "总投资 万元": st.column_config.NumberColumn(format="%.0f"), "年节约 万元": st.column_config.NumberColumn(format="%.0f"),
        "静态回收期 年": st.column_config.NumberColumn(format="%.1f"), "比各自建设：投资少 万元": st.column_config.NumberColumn(format="%.0f"),
        "比各自建设：年多省 万元": st.column_config.NumberColumn(format="%.0f")})
    _g = go.Figure([ui.bar(jt["方案"], jt["静态回收期 年"].fillna(0), "静态回收期", ui.BLUE, text=[f"{v:.1f}" if v == v and v is not None else "—" for v in jt["静态回收期 年"]])])
    _g.update_layout(bargap=0.4)
    ui.chart(_g, 300, legend=False, unit="静态回收期，年（不含税和贷款）", key="jt_chart")
    st.caption("方案 C、D、F 的比例是假设值；E 不改变投资，影响的是绿电来源、合规和结算方式。几个园区之间要有物理或合同上的联接，才能真正“联合”。")
st.divider()
st.markdown("### 单个园区内：几家企业联合建设，怎么分摊")
if n > 8:
    st.warning("企业超过 8 家，当前算法要算的组合太多，暂不支持。")
    st.stop()
if st.button("生成内部结算方案", type="primary", key="alloc_run"):
    out = ui.run_with_progress(ui.compute_allocation)
    if out:
        ui.store("alloc", out)
out = ui.stored("alloc")
if out is None:
    st.info(f"要比较 {2 ** n - 1} 种合作组合（单干、两两合作……全园区联合），实测约需 5–10 分钟（企业越多越久）。计算期间请停在本页，切到别的页面会中断，要重新开始。")
    st.stop()

t = ui.rename_sites(out["table"], case)
YEARS = float(ui.finance_inputs("owner").years)
RATE = float(case.info("discount_rate", 0.08))
PVF = YEARS if RATE <= 0 else (1 - (1 + RATE) ** -YEARS) / RATE          # 年金现值系数
t["全生命周期总价 万元"] = t["相对现状节约 万元"] * PVF
total = t["相对现状节约 万元"].sum()
ui.metrics([
    dict(label="全园区年净节约（万元）", value=f"{total:,.0f}"),
    dict(label="其中靠合作得到的（万元）", value=f"{out['grand_saving']:,.0f}", plain=True,
         delta=f"占 {out['grand_saving'] / total:.1%}" if total > 0 else None),
    dict(label=f"设施全生命周期总价（万元，{YEARS:g} 年，折现率 {RATE:.0%}）", value=f"{total * PVF:,.0f}", plain=True,
         help="把每年的净节约按折现率折成现值后累加。用来比较一次性投资和各家分到的总价值。"),
    dict(label="方案是否稳定", value="稳定" if out["in_core"] else "不稳定",
         help="稳定：没有任何一家或几家企业单独行动会更划算。"),
])
if not out["in_core"]:
    st.warning("下面这些组合自己合作会更划算，需要调整分摊：")
    ui.table(ui.rename_sites(out["core_violations"], case))

st.markdown("#### 每家企业的内部结算")
own = t["现状年成本 万元"] - t["单干最优 万元"]
fig = go.Figure([ui.bar(t["企业"], own, "自己改造就能省的", ui.BLUE),
                 ui.bar(t["企业"], t["分到的联合节约 万元"], "联合后多省的", ui.ORANGE)])
fig.update_layout(barmode="stack", bargap=0.6)
ui.chart(fig, unit="万元/年", key="sharing")
ui.table(t)
st.caption(f"“全生命周期总价”是每年净节约按 {YEARS:g} 年、折现率 {RATE:.0%} 折成现值后的合计。联合节约按 Shapley 值分配：看每家企业加入各种合作组合时平均带来多少节约，带来得多就分得多。")
with st.expander("所有合作组合"):
    ui.table(ui.rename_sites(out["coalitions"], case))
