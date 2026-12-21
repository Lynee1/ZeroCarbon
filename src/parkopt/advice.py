"""减碳节水建议：按优化结果和核算数据，用固定规则生成，每条都带数字和依据。

这不是另一个优化，也不是大模型写的话：每条建议的数字都来自已有结果（路线图、台账、参数可信度），
规则写在下面，任何一条都能追到出处。价格类参数是假设值时，建议里会写明“把握”偏低。
"""
from __future__ import annotations

from . import drill
from .instant import grade
from .zerocarbon import roadmap

LAB = {"A": "已核实", "B": "可信二手", "C": "假设", "—": "无记录"}


def _wan(x: float) -> str:
    return f"{abs(x) / 1e4:,.0f}"


def _signed(x: float) -> str:
    """年成本变化：负数是省钱。"""
    return f"每年少花 {abs(x) / 1e4:,.0f} 万元" if x < 0 else f"每年多花 {x / 1e4:,.0f} 万元"


def _sure(*kinds: str, case) -> tuple[str, str]:
    """把握程度：用到的价格参数里有“假设”就是中，全部已核实或可信二手才是高。"""
    gs = [grade(case, k) for k in kinds]
    names = {"elec": "电价", "gas": "气价", "water": "水价", "pv": "光伏单价", "bess": "储能单价"}
    low = [names[k] for k, g in zip(kinds, gs) if g in ("C", "—")]
    return ("中" if low else "高"), (f"其中{'、'.join(low)}是假设值，先核实" if low else "用到的价格参数都有出处")


def _per(cost: float, tons: float) -> str:
    return f"每吨省 {abs(cost) / tons:,.0f} 元" if cost < 0 else f"每吨花 {cost / tons:,.0f} 元"


def _decide(cost: float, tons: float, cp: float) -> str:
    """决策规则：净省钱就做；每吨成本不高于碳价也做；再贵就看是否一定要达标。"""
    if cost <= 0:
        return "现在做"
    return "值得做" if cost / tons <= cp else "按目标取舍"


def build(case, base: dict, plan: dict) -> list[dict]:
    rm = roadmap(case, base, plan)
    t = rm["table"].reset_index(drop=True)
    target = rm["target"]
    cp = float(case.info("carbon_price_shadow", 0.0))
    out: list[dict] = []

    def add(topic, title, dec, text, basis, sure=("高", ""), nxt="", capex=0.0, dcost=0.0, tons=0.0):
        out.append({"方面": topic, "建议": title, "决策": dec, "说明": text, "依据": basis, "把握": sure[0],
                    "把握说明": sure[1], "下一步": nxt, "投资 万元": capex / 1e4, "年成本变化 万元": dcost / 1e4, "减碳 t": tons})

    c0, c1, c2, c3 = (float(t.at[i, "碳排放 t"]) for i in range(4))
    x = [float(v) for v in t["单位能耗碳排放"]]
    cost = [float(v) for v in t["年成本变化 元"]]
    capex = [float(v) for v in t["投资 元"]]
    cut = lambda a, b: max(a - b, 1e-9)

    d1, d2, d3 = cut(c0, c1), cut(c1, c2), cut(c2, c3)
    if capex[1] > 1:
        add("减碳", "节能与回用措施", _decide(cost[1], d1, cp),
            f"减碳 {d1:,.0f} 吨，{_signed(cost[1])}，{_per(cost[1], d1)}", "路线图第 2 步（成本最优方案）",
            _sure("elec", "pv", "bess", case=case), "到“实时测算”页拖电价、投资额，看结论是否稳", capex[1], cost[1], d1)
    else:
        add("减碳", "节能与回用措施", "暂不做", "当前价格下新增设备收不回投资", "路线图第 2 步投资为 0",
            _sure("elec", "pv", "bess", case=case), "到“实时测算”页试电价上涨、设备降价")

    prem = case.info("green_premium_per_MWh", 0.0)
    add("减碳", "剩余外购电换绿电", _decide(cost[2], d2, cp),
        f"减碳 {d2:,.0f} 吨，{_signed(cost[2])}，{_per(cost[2], d2)}（绿电溢价按 {prem:g} 元/MWh）",
        "路线图第 3 步", ("中", "绿电溢价是估计值"), "询价后到“绿电怎么配”页比较直供、交易、绿证", 0.0, cost[2], d2)

    lab = {"heat": "用热电气化", "district": "供暖电气化", "fleet": "车辆电动化"}[rm["last"]]
    if d3 > 1:
        hi = f"；设备按高价算{_signed(rm['cost_high'])}" if rm.get("cost_high") is not None else ""
        add("减碳", lab, _decide(cost[3], d3, cp) if cost[3] <= 0 else "先试点",
            f"减碳 {d3:,.0f} 吨，{_signed(cost[3])}{hi}", "路线图第 4 步（按参数估算）",
            ("低", "成本区间很宽，没有实测"), "取报价和实际用热曲线后再定规模", capex[3], cost[3], d3)

    if x[3] <= target + 1e-6:
        add("达标", "核心指标", "能达到", f"走完上面各步，单位能耗碳排放 {x[0]:.2f} → {x[3]:.2f}，目标 ≤ {target:g}",
            "路线图单位能耗碳排放", ("中", "还有未核算排放源，实际可能偏高"), "补齐未核算项后再确认")
    else:
        add("达标", "核心指标", "达不到", f"走完各步仍是 {x[3]:.2f}，目标 ≤ {target:g}，差 {x[3] - target:.2f}",
            "路线图单位能耗碳排放", ("中", ""), "到“绿电怎么配”“余电怎么用”页看还能多配多少")

    w0, w1 = float(base["water"]), float(plan["water"])
    price = case.info("price_tap_water_per_m3", 0.0)
    led = plan["ledger"]
    wcap = plan["capex_by_tech"].get("再生水厂与管网", 0.0) + plan["capex_by_tech"].get("梯级利用管线", 0.0)
    sw = ("中", f"水价是{LAB[grade(case, 'water')]}")
    if w0 - w1 > 1 and wcap > 1:
        m3 = w0 - w1
        add("节水", "再生水回用与梯级利用", "做",
            f"年少用新鲜水 {m3 / 1e4:,.1f} 万 m³（{m3 / w0:.0%}），投资 {_wan(wcap)} 万元，折每节 1 m³ 投 {wcap / m3:,.0f} 元（水价 {price:g} 元/m³）",
            "投资方案的水设施投资", sw, "核实水价和污水处理费", wcap)
    else:
        add("节水", "再生水回用与梯级利用", "暂不做", f"水价 {price:g} 元/m³ 下省的水费收不回投资；水价（含污水费）更高时可能反过来",
            "投资方案：水设施投资为 0", sw, "到“风险与敏感性”页把水价上调试试")

    pend = rm["plan"]["pending"]
    if pend:
        add("数据", "补齐未核算排放源", "先补数据", f"还有 {len(pend)} 个排放源没数据（{'、'.join(pend[:3])}{'等' if len(pend) > 3 else ''}），实际排放通常更高",
            "零碳园区核算表", ("高", ""), "到“零碳园区核算”页补数据")

    try:
        st_ = drill.site_totals(case, base).sort_values("碳排放 t", ascending=False)
        names = dict(zip(case.sites["site_id"].astype(str), case.sites["name_zh"].astype(str)))
        tot, top = st_["碳排放 t"].sum(), st_.head(3)
        if tot > 0 and len(st_) > 3:
            add("减碳", "先落地的单位", "先做这几个",
                "、".join(f"{names.get(s, s)}（{v / tot:.0%}）" for s, v in zip(top["site"], top["碳排放 t"])),
                "楼栋下钻的碳排放排名", ("高", ""), "到“楼栋下钻”页看每栋月度变化")
    except Exception:
        pass
    return out
