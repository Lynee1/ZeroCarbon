import io

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui
from parkopt.mv import settle, synthetic_monthly

NEED = ["期", "月", "产量", "制冷度日", "用电 MWh"]
case, _ = ui.ctx()
ui.header("收益结算", "用改造前后的电表数据核定节约量，按合同分成")
names = ui.zh_names(case)


def to_xlsx(sheets: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for k, df in sheets.items():
            df.to_excel(w, sheet_name=k, index=False)
    return buf.getvalue()


def read_monthly(file) -> tuple[pd.DataFrame, pd.DataFrame]:
    df = pd.read_excel(file)
    miss = [k for k in NEED if k not in df]
    if miss:
        raise ValueError(f"缺少列：{'、'.join(miss)}")
    df = df[NEED].dropna(subset=["用电 MWh"])
    df[NEED[1:]] = df[NEED[1:]].apply(pd.to_numeric)
    if df.isna().any().any():
        raise ValueError("有用电量的月份，产量和制冷度日也要填")
    base, post = df[df["期"] == "基期"], df[df["期"] == "报告期"]
    if len(base) < 12 or post.empty:
        raise ValueError("基期至少要 12 个月，报告期至少 1 个月")
    return base, post


c = st.columns(3)
s = c[0].selectbox("企业", case.enterprises, format_func=names.get, key="mv_site")
price = c[1].number_input("结算电价（元/MWh）", 0.0, 3000.0, float(case.info("settle_price_elec_per_MWh", 650.0)),
                          key="mv_price")
share = c[2].slider("服务方分成", 0, 100, round(case.info("emc_share", 0.7) * 100), format="%d%%", key="mv_share") / 100

with st.expander("导入电表月度数据"):
    st.markdown("基期至少 12 个月；报告期有几个月就填几个月。")
    blank = pd.DataFrame([{"期": k, "月": m, "产量": None, "制冷度日": None, "用电 MWh": None}
                          for k in ("基期", "报告期") for m in range(1, 13)])
    st.download_button("下载填写模板", to_xlsx({"月度数据": blank}), "收益结算_月度数据模板.xlsx",
                       icon=":material/download:")
    up = st.file_uploader("上传填好的数据", type="xlsx", key="mv_upload")

real = up is not None
if real:
    try:
        base_df, post_df = read_monthly(up)
    except Exception as e:  # 用户文件可能有任何格式问题，统一给出可读提示
        st.error(f"读不了这份数据：{e}")
        st.stop()
else:
    res = ui.scenarios()
    kwh = {k: res[k]["ledger"].set_index("企业").loc[s, "购电 MWh"] for k in (ui.S0, ui.S3)}
    base_df, post_df = synthetic_monthly(kwh[ui.S0], kwh[ui.S3], case.site_attr(s, "annual_output"))
    st.warning("下面用的是**模拟的电表数据**，只演示结算过程，不能作为结算依据。导入真实数据后会自动替换。")

out = settle(base_df, post_df, "用电 MWh", ["产量", "制冷度日"], price, share, case.info("ef_grid_tCO2_per_MWh"))
m, sm, mon = out["model"], out["summary"], out["monthly"]
ui.metrics([
    dict(label="节约电量（MWh）", value=f"{sm['节约量合计']:,.0f}", delta=f"节约率 {sm['节约率']:.1%}", plain=True),
    dict(label="节约金额（万元）", value=f"{sm['节约金额 万元']:,.1f}"),
    dict(label="服务方分成（万元）", value=f"{sm['服务方分成 万元']:,.1f}"),
    dict(label="减排量（t）", value=f"{sm['减排量 tCO2']:,.0f}"),
])
quality = f"误差 {m['cvrmse']:.1%}（上限 15%），偏差 {abs(m['nmbe']):.1%}（上限 5%）。"
if m["ok"]:
    st.success("基线模型达到月度校准要求：" + quality, icon=":material/check_circle:")
else:
    st.error("基线模型没达到要求，不宜用于结算：" + quality, icon=":material/error:")

st.markdown("#### 不改造会用多少电，实际用了多少" + ("" if real else "（模拟数据）"))
fig = go.Figure([
    go.Scatter(x=mon["月"], y=mon[k], name=label, mode="lines+markers", line=dict(color=col, width=2),
               marker=dict(size=8, line=dict(color=ui.SURFACE, width=2)), hovertemplate="%{y:,.0f} MWh")
    for k, label, col in [("调整后基线", "不改造的用电（推算）", ui.ORANGE), ("用电 MWh", "实际用电", ui.BLUE)]])
fig.update_layout(hovermode="x unified")
fig.update_xaxes(dtick=1, ticksuffix=" 月")
fig.update_yaxes(rangemode="tozero")
ui.chart(fig, unit="MWh", key="mv")
with st.expander("逐月结算明细和基线模型"):
    ui.table(mon)
    ui.table(pd.DataFrame({"变量": list(m["coef"]), "系数": list(m["coef"].values())}), 6)

note = pd.DataFrame({
    "项目": ["企业", "数据来源", "结算电价 元/MWh", "服务方分成比例", "基线达标", *sm],
    "内容": [names[s], "用户导入的电表数据" if real else "模拟数据，不可用于结算", price, share,
             "是" if m["ok"] else "否", *sm.values()]})
st.download_button("下载结算单", to_xlsx({"结算汇总": note, "逐月明细": mon}),
                   f"{names[s]}_结算单{'' if real else '_模拟'}.xlsx", type="primary", icon=":material/download:")
