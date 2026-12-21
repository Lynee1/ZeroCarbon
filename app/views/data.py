import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui
from parkopt.params import ParamStore

case, _ = ui.ctx()
ui.header("数据安全与管理", "当前项目用了哪些数据，每个数字从哪里来、可不可靠，以及这些数据怎么被保护")
with st.expander("数据安全说明", expanded=False):
    st.markdown("""
- **上传的数据只在服务器内存里处理，不写磁盘**；关闭页面或会话结束后即丢弃。上传项目的计算结果也只留在本次会话。
- **示范案例和本机案例**的默认结果存在服务器的结果库，里面只有计算结果，没有上传的原始数据。
- **真实企业数据**放在 `data/private/`，不进 Git，不会随代码上传到 GitHub。
- **参考资料原文**有版权，只保存在本机，仓库里只放登记表（网址、校验码）。
- 页面没有登录功能；对外部署时，请用访问控制限制谁能打开，并避免上传真实企业数据到公开网址。
- 每个结果都记录案例文件的校验码和代码版本，可在“证据链”页核对结果是否被改动。""")
q = case.quality_summary()
n = q["rows"].sum()
errors = [m for m in case.validate() if "可信度" not in m]
ui.metrics([dict(label="数据检查", value="通过" if not errors else f"{len(errors)} 处问题")]
           + [dict(label=label, value=f"{q[g].sum() / n:.0%}")
              for g, label in [("A", "官方或实测（A）"), ("B", "可靠二手（B）"), ("C", "估算（C）")]])
for m in errors:
    st.error(m)
if q["C"].sum():
    st.warning("估算数据会影响结论，正式决策前请优先换成实测值：先换企业年度用能用水，再换设备报价。")
st.download_button("下载数据填报模板", ui.TEMPLATE.read_bytes(), ui.TEMPLATE.name, type="primary",
                   icon=":material/download:")

ZH = {"key": "编号", "value": "数值", "unit": "单位", "name_zh": "名称", "source": "来源", "quality": "可信度",
      "note": "备注", "site_id": "企业编号", "tech_id": "设备", "param": "参数", "industry": "行业", "product": "产品",
      "annual_output": "年产量", "output_unit": "产量单位", "roof_area_m2": "屋顶面积 m²", "boiler_eff": "锅炉效率",
      "type": "类型", "x_m": "X 坐标 m", "y_m": "Y 坐标 m", "elec_MWh": "用电 MWh", "steam_GJ": "蒸汽 GJ",
      "lt_heat_GJ": "低温热 GJ", "lt_supply_T_C": "低温供热温度 ℃", "water_P_m3": "只能用自来水 m³",
      "water_U_m3": "可用再生水 m³", "water_L_m3": "可用再生水或梯级水 m³", "ww_m3": "排水 m³",
      "ww_cod_mgL": "排水 COD mg/L", "clean_effluent_m3": "清净排水 m³", "waste_heat_GJ": "余热 GJ",
      "waste_heat_T_C": "余热温度 ℃"}


def show(df):
    ui.table(df.rename(columns=ZH), 4)


tabs = st.tabs(["价格与排放因子", "企业", "年度用能用水", "设备参数", "典型日曲线", "公开参考库", "来源核对"])
for tab, df in zip(tabs, [case.info_df, case.sites, case.annual, case.tech_df]):
    with tab:
        show(df)
with tabs[4]:
    days = dict(zip(case.daytypes["day_type"], case.daytypes["name_zh"]))
    d = st.selectbox("典型日", case.day_types, format_func=lambda x: days.get(x, x), key="data_day")
    a, b = st.columns(2, gap="large")
    for col, car, title, unit, color in [(a, "price_elec", "分时电价", "元/kWh", ui.BLUE),
                                         (b, "pv", "光伏出力", "kW/kWp", ui.YELLOW)]:
        ser = case.park_series(car)
        with col:
            st.markdown(f"**{title}**")
            fig = go.Figure(go.Scatter(x=list(range(24)), y=[ser.get((d, h), 0) for h in range(24)], mode="lines",
                                       line=dict(color=color, width=2, shape="hv" if car == "price_elec" else "linear"),
                                       hovertemplate="%{x} 时：%{y:.3f}<extra></extra>"))
            fig.update_xaxes(dtick=4, ticksuffix=" 时")
            fig.update_yaxes(rangemode="tozero")
            ui.chart(fig, 280, legend=False, unit=unit, key=car)
with tabs[5]:
    ps = ParamStore(ui.ROOT / "data" / "reference")
    k = st.text_input("搜索", placeholder="例如：电网、水价、储能", key="ref_q")
    t = ps.search(k) if k else ps.table
    st.dataframe(t.drop(columns=["value_num"], errors="ignore"), width="stretch", hide_index=True)
with tabs[6]:
    src = ui.ROOT / "data" / "sources"
    read = lambda f: pd.read_csv(src / f, encoding="utf-8-sig", keep_default_na=False)
    tr, reg = read("trace.csv"), read("register.csv")
    n = tr["status"].value_counts()
    ui.metrics([dict(label="参考参数", value=f"{len(tr)} 条"), dict(label="原文已核对", value=f"{n.get('原文已核对', 0)} 条"),
                dict(label="估算，没有原文", value=f"{n.get('估算，无原文', 0)} 条"), dict(label="原文下载不了", value=f"{n.get('原文未存档', 0)} 条")])
    pick = st.selectbox("核对结果", ["全部"] + list(n.index), key="trace_status")
    t = tr if pick == "全部" else tr[tr["status"] == pick]
    t = t.merge(reg[["source_id", "url", "downloaded"]], on="source_id", how="left")
    st.dataframe(t.rename(columns={"param_id": "编号", "name_zh": "名称", "value": "数值", "unit": "单位", "quality": "可信度", "status": "核对结果",
                                   "source_id": "原文编号", "locator": "页码或表号", "excerpt": "原文片段", "note": "说明", "url": "网址", "downloaded": "下载日期"})[
        ["名称", "数值", "单位", "可信度", "核对结果", "原文编号", "页码或表号", "原文片段", "说明", "网址", "下载日期", "编号"]],
        width="stretch", hide_index=True, column_config={"网址": st.column_config.LinkColumn(display_text="打开")})
    st.markdown("**参数修改记录**")
    log = read("changelog.csv").rename(columns={"date": "日期", "name_zh": "名称", "old_value": "旧值", "new_value": "新值", "unit": "单位",
                                                "old_quality": "旧可信度", "new_quality": "新可信度", "reason": "原因", "source_url": "网址", "param_id": "编号"})
    st.dataframe(log[["日期", "名称", "旧值", "新值", "单位", "旧可信度", "新可信度", "原因", "网址", "编号"]], width="stretch", hide_index=True,
                 column_config={"网址": st.column_config.LinkColumn(display_text="打开")})
