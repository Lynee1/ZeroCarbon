import plotly.graph_objects as go
import streamlit as st

import ui
from parkopt.surplus import SHARE, WAYS
from parkopt.zerocarbon import params

case, _ = ui.ctx()
ui.header("余电怎么用", "光伏用不完的电，存起来、卖给电网，还是分给园区里其他工厂")
p, res = params(), ui.scenarios()

f = res[ui.S3]["pv_flow"]
if f["发电"]:
    ui.metrics([
        dict(label="当前方案光伏发电（MWh/年）", value=f"{f['发电']:,.0f}"),
        dict(label="本厂当时用掉", value=f"{f['当时自用'] / f['发电']:.0%}"),
        dict(label="存进储能", value=f"{f['存入储能'] / f['发电']:.0%}"),
        dict(label="卖给电网", value=f"{f['上网'] / f['发电']:.0%}"),
    ])
    st.markdown("当前方案只用屋顶，余电不多。要把绿电直供比例提高到 50%，就得多装光伏，余电也会跟着变多。下面比较多装以后怎么处理最划算。")

c = st.columns([3, 2, 1], vertical_alignment="bottom")
scales = c[0].multiselect("光伏装机是屋顶上限的几倍", [1.0, 1.5, 2.0, 2.5, 3.0], [1.0, 1.5, 2.0, 3.0], format_func=lambda v: f"{v:g} 倍", key="sp_scale",
                          help="超过 1 倍的部分要装在车棚、空地或附近的直连电站，这里按同样的单价计算。")
price = c[1].number_input("余电上网电价（元/kWh）", 0.0, 1.0, round(case.info("price_pv_market", case.info("price_pv_export")), 3), 0.01, format="%.3f", key="sp_price",
                          help="默认取案例里的光伏市场价（江苏示范为 2026 年度交易均价）。绿电直连项目的上网电量按市场价结算，不享受机制电价。")
key = (tuple(sorted(scales)), price)
if c[2].button("开始比较", type="primary", width="stretch", key="sp_run", disabled=not scales):
    out = ui.run_with_progress(ui.compute_surplus, sorted(scales), price)
    if out is not None:
        ui.store("surplus", out, key)
d, key = ui.latest("surplus", key)
scales = list(key[0])
if d is None:
    st.info(f"每个装机倍数要比较 {len(WAYS)} 种处理方式，共约 1–2 分钟。")
else:
    st.subheader("哪种方式最省钱")
    colors = dict(zip(WAYS, [ui.MUTED, ui.ORANGE, ui.YELLOW, ui.BLUE, ui.AQUA]))
    fig = go.Figure([go.Scatter(x=g["光伏倍数"], y=g["比不投资每年节省 万元"], name=w, mode="lines+markers",
                                line=dict(color=colors[w], width=2), marker=dict(size=9, line=dict(color=ui.SURFACE, width=2)),
                                hovertemplate="%{x:g} 倍：%{y:,.0f} 万元<extra>" + w + "</extra>")
                     for w, g in ((w, d[d["处理方式"] == w]) for w in WAYS)])
    fig.update_xaxes(title="光伏装机，屋顶上限的倍数", tickvals=sorted(scales))
    ui.chart(fig, 360, unit="每年比不投资节省，万元（已扣投资年金）", key="sp_save")
    ok = d[d["符合绿电直连比例"] == "符合"]
    if len(ok):
        b = ok.loc[ok["比不投资每年节省 万元"].idxmax()]
        st.markdown(f"符合政策比例的方案里，最省的是 **{b['光伏倍数']:g} 倍光伏，{b['处理方式']}**：每年节省 {b['比不投资每年节省 万元']:,.0f} 万元，"
                    f"储能 {b['储能 MWh']:,.1f} MWh，光伏供应 {b['光伏占用电 %']:.0f}% 的用电。")

    st.subheader("光伏电去了哪里")
    x = st.segmented_control("光伏装机", sorted(scales), default=sorted(scales)[-1], format_func=lambda v: f"{v:g} 倍", key="sp_x") or sorted(scales)[-1]
    g = d[d["光伏倍数"] == x].iloc[::-1]
    fig = go.Figure([ui.bar(g["处理方式"], g[f"{k} MWh"] / 1000, k, col, horizontal=True, digits=1)
                     for k, col in [("当时自用", ui.YELLOW), ("存入储能", ui.AQUA), ("园区共享", ui.BLUE), ("上网", ui.ORANGE), ("弃电", ui.MUTED)]])
    fig.update_layout(barmode="stack")
    ui.chart(fig, 320, unit="GWh/年", key="sp_flow")
    s = d[d["处理方式"] == SHARE].set_index("光伏倍数")["比不投资每年节省 万元"] - d[d["处理方式"] == WAYS[3]].set_index("光伏倍数")["比不投资每年节省 万元"]
    st.markdown("园区共享比各厂自己存、自己卖，每年多省：" + "，".join(f"{i:g} 倍时 {v:+,.0f} 万元" for i, v in s.items())
                + "。这还没扣专线投资和新增的输配电费，超过这个数就不值得做。负数是因为共享要遵守上网上限，多出的电只能弃掉。")
    with st.expander("全部结果"):
        ui.table(d)

big = res[ui.S3]["capacities"]
big = big[(big["技术"] == "屋顶光伏") & (big["容量"] > p["pv_small_limit"] * 1000)]
if len(big):
    n = "、".join(ui.zh_names(case)[s] for s in big["位置"])
    st.warning(f"{n}的光伏超过 {p['pv_small_limit']:g} 兆瓦（这里是组件容量，备案按逆变器容量算）。超过后按大型工商业项目管理，原则上要全部自用；"
               "江苏的规定是，现货市场连续运行前想卖余电，要按集中式电站备案。")
with st.expander("政策依据和没有算进去的内容"):
    st.markdown(f"""
- **各厂自己装、余电上网：** 国能发新能规〔2025〕7 号；江苏对一般工商业的自用比例暂不作要求（苏发改规发〔2025〕2 号）。
- **园区共享：** 属于多用户绿电直连，依据发改能源〔2026〕688 号。自用至少占发电的 {p['direct_min_self_use']:g}%、占用电的 {p['direct_min_load_share']:g}%（2030 年前不低于 35%），上网一般不超过发电的 {p['direct_max_export']:g}%；电网消纳困难时段不能上网。
- **绿电直连的电费：** 输配电费改按接入容量缴纳，上网电量按市场价结算（发改价格〔2025〕1192 号）。这部分电费变化没有计算。
- **余电可能被低估：** 光伏用平均日曲线，没有区分晴天和阴天；也没有单独考虑春节等长假停产。拿到逐时负荷后要重算。
- 储能只放电给本厂，不向电网放电；同时也在做峰谷套利，所以“存进储能”省的钱不全来自余电。
""")
