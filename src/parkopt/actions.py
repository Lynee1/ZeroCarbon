"""行动清单：把优化结果翻成可以派工、审批、验收的一条条指令。

三类：设备投资（装什么、装多少、花多少）、运行调度（储能什么时候充放）、采购（绿电、绿证）。
“分摊年回报”和“分摊减碳”是把方案总数按投资额占比摊到各条设备上，不是单项测算；
单项到底贡献多少，要等投运以后用 M&V 实测（见“收益结算”页）。
"""
from __future__ import annotations

import pandas as pd

STATUS = ["待审批", "已批准", "实施中", "已投运", "已验证"]
# 容量表里的技术名 -> 投资表（capex_by_tech）里的名字
CAPEX_KEY = {"再生水管网": "再生水厂与管网", "再生水厂（UF+RO）": "再生水厂与管网", "沼气蒸汽管网": "蒸汽管网",
             "清净排水梯级利用管线": "梯级利用管线"}
COLS = ["编号", "类别", "对象", "指令", "投资 万元", "分摊年回报 万元", "设施全生命周期总价 万元", "分摊减碳 t/年", "依据", "状态", "审批人", "日期", "备注"]


def _ranges(hours: list[int]) -> str:
    if not hours:
        return ""
    out, s, p = [], hours[0], hours[0]
    for h in hours[1:] + [None]:
        if h is not None and h == p + 1:
            p = h
            continue
        out.append(f"{s:02d}–{p + 1:02d} 时")
        s = p = h if h is not None else 0
    return "、".join(out)


def build(case, base: dict, plan: dict, names: dict) -> pd.DataFrame:
    saving = (base["cash_cost"] - plan["cash_cost"]) / 1e4
    cut = base["emis"] - plan["emis"]
    caps = plan["capacities"]
    capex = plan["capex_by_tech"]
    tot_cap = sum(v for v in capex.values() if v > 1) or 1.0
    rows = []
    techs_of = {}
    for t in caps["技术"].unique():
        techs_of.setdefault(CAPEX_KEY.get(t, t), []).append(t)
    for tech, g in caps.groupby("技术"):
        s = g["容量"].sum()
        k = CAPEX_KEY.get(tech, tech)
        pool = capex.get(k, 0.0) / len(techs_of[k])        # 同一笔投资对应几种容量（如再生水厂和管网）时，平均分给各种
        for r in g.itertuples():
            inv = pool * (r.容量 / s) if s else 0.0
            loc = str(r.位置)
            who = " → ".join(names.get(x.strip(), x.strip()) for x in loc.replace("→", "→").split("→")) if "→" in loc else names.get(loc.split()[0], loc)
            rows.append({"类别": "设备投资", "对象": who, "指令": f"建设{tech} {r.容量:,.0f} {r.单位}", "投资 万元": inv / 1e4,
                         "分摊年回报 万元": saving * inv / tot_cap, "分摊减碳 t/年": cut * inv / tot_cap,
                         "依据": f"优化方案容量；单价取自案例“{tech}”参数（见证据链页）"})
    d = plan["dispatch"]
    if len(d) and (d["储能放电"] > 1).any():
        day = d.groupby("day_type")["储能放电"].sum().idxmax()
        dn = dict(zip(case.daytypes["day_type"], case.daytypes["name_zh"]))
        for s, g in d[d["day_type"] == day].groupby("site"):
            if g["储能放电"].max() < 1:
                continue
            hi = g["储能放电"].max()
            dis = sorted(int(h) for h in g.loc[g["储能放电"] > 0.2 * hi, "hour"])
            chg = sorted(int(h) for h in g.loc[g["储能充电"] > 0.2 * max(g["储能充电"].max(), 1e-9), "hour"])
            rows.append({"类别": "运行调度", "对象": names.get(str(s), str(s)),
                         "指令": f"储能：{_ranges(chg) or '—'}充电，{_ranges(dis)}放电（{dn.get(day, day)}的运行计划）",
                         "投资 万元": 0.0, "分摊年回报 万元": 0.0, "分摊减碳 t/年": 0.0,
                         "依据": "优化方案的逐时调度；其他典型日的时段不同，见“减碳方案”页"})
    g = plan.get("green", {})
    if g.get("绿电交易", 0) > 1:
        rows.append({"类别": "采购", "对象": "园区", "指令": f"采购绿电交易 {g['绿电交易']:,.0f} MWh/年", "投资 万元": 0.0,
                     "分摊年回报 万元": 0.0, "分摊减碳 t/年": 0.0, "依据": "优化方案；价格见“绿电怎么配”页"})
    if g.get("绿证", 0) > 1:
        rows.append({"类别": "采购", "对象": "园区", "指令": f"购买绿证 {g['绿证']:,.0f} MWh/年", "投资 万元": 0.0,
                     "分摊年回报 万元": 0.0, "分摊减碳 t/年": 0.0, "依据": "优化方案；绿证需核对生产期，见“绿电怎么配”页"})
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=COLS)
    df.insert(0, "编号", [f"A{i + 1:03d}" for i in range(len(df))])
    years, rate = 20.0, float(case.info("discount_rate", 0.08))                      # 与“减碳方案测算”的默认寿命一致
    pvf = years if rate <= 0 else (1 - (1 + rate) ** -years) / rate
    df["设施全生命周期总价 万元"] = df["分摊年回报 万元"] * pvf       # 年回报按折现率折成现值的合计
    for c, v in [("状态", STATUS[0]), ("审批人", ""), ("日期", ""), ("备注", "")]:
        df[c] = v
    return df[COLS]


def board(df: pd.DataFrame) -> dict:
    """看板汇总：每个状态的条数，已批准及以后的投资占比。"""
    inv = df["投资 万元"].sum()
    done = df[df["状态"] != STATUS[0]]["投资 万元"].sum()
    live = df[df["状态"].isin(STATUS[3:])]
    return {"counts": {s: int((df["状态"] == s).sum()) for s in STATUS}, "invest": inv, "released": done,
            "live_saving": live["分摊年回报 万元"].sum(), "live_cut": live["分摊减碳 t/年"].sum()}


def closure(expected: float, measured: float, share: float) -> dict:
    """闭环：实测年节约对预计。达成率 ≥90% 通过，80–90% 关注，低于 80% 查原因。服务方分成按实测算。"""
    rate = measured / expected if expected > 1e-9 else None
    verdict = "—" if rate is None else "通过" if rate >= 0.9 else "关注" if rate >= 0.8 else "偏差较大，需查原因"
    return {"rate": rate, "verdict": verdict, "provider": measured * share, "owner": measured * (1 - share)}
