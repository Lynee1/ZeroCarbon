"""园区多企业 水—能—碳 联合优化模型（超结构 MILP，Pyomo + HiGHS）。

决策：建不建、建多大（0/1 + 容量），以及典型日逐时运行。
  企业内：屋顶光伏、储能、余热热泵
  企业间：清净排水梯级利用管线（i -> j，含厂内回用 i -> i）
  园区级：污水厂厌氧预处理 + 沼气锅炉 + 蒸汽管网（-> 各企业）、再生水厂（UF+RO）+ 再生水管网（-> 各企业）
目标：年化总成本最小（投资年金 + 运维 + 电、气、水、污泥 + 可选碳价）；
      可加碳排放上限、新鲜水上限，用于画 Pareto 前沿。
时间：典型日 × 24 h，每个典型日按其一年天数加权。

单位约定：功率/热流 kW，水 m3/h，COD kg/h，年度成本 元，排放 tCO2e，水量 m3。
"""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass, replace

import pandas as pd
import pyomo.environ as pyo

from .case import Case, GJ_TO_KWH
from .finance import crf

CH4_LHV_KWH_PER_NM3 = 9.97
CH4_KG_PER_NM3 = 0.716

TECHS = ["pv", "bess", "hp", "cascade", "reuse", "anaerobic", "steam_net"]


@dataclass
class Options:
    pv: bool = True
    bess: bool = True
    hp: bool = True
    cascade: bool = True
    reuse: bool = True
    anaerobic: bool = True      # 厌氧预处理 + 沼气锅炉 + 蒸汽管网 一起开关
    carbon_price: float | None = None   # 元/tCO2e；None 时取案例 info.carbon_price_shadow
    emis_cap: float | None = None       # tCO2e/年
    water_cap: float | None = None      # m3/年 新鲜水
    pv_fixed: float | None = None       # 光伏装机固定为屋顶上限的几倍（可大于 1，表示车棚、空地或直连电站）；None 时由模型在屋顶范围内选
    share_pv: bool = False              # 园区内多厂共享光伏（多用户绿电直连）
    export_cap: float | None = None     # 上网电量占可用发电量的上限；0 表示不允许上网
    export_price: float | None = None   # 上网电价 元/kWh；None 时取案例 info.price_pv_export
    shift: float = 0.0                  # 每小时最多有多大比例的用电可以挪到同一天的其他时段
    basic: str | None = None            # 基本电费：None=按需量且不看变压器（旧口径）；demand / capacity / best 需要变压器容量
    pv_extra: float = 0.0               # 屋顶以外（车棚、空地）最多还能装几倍屋顶容量，单价按 pv_extra_premium 上浮
    pv_extra_premium: float = 0.3
    green_share: float | None = None    # 绿电（光伏自用+绿电交易+绿证）占总用电的下限
    direct_share: float | None = None   # 直供绿电（光伏自用）占总用电的下限
    trade_price: float = 0.0            # 绿电交易环境溢价 元/MWh
    cert_price: float | None = None     # 绿证 元/MWh；None 表示不允许单独买绿证
    ev: bool = False                    # 充电站按到离场时间优化充电（sites 表 flex 列写 ev 的站点）
    ev_flex: float = 0.6                # 每小时最多有多大比例的充电可以延后或提前
    ev_exempt: bool = False             # 集中式充换电设施免收基本电费（2030 年前，两部制用户）
    cold: bool = False                  # 冷库在允许的温度范围内蓄冷（flex 列写 cold 的站点）
    cold_buffer_h: float = 2.0          # 冷库可以提前或推后制冷的小时数（按平均负荷折算）
    objective: str = "cost"             # cost | emissions | water
    time_limit: float = 120.0
    mip_gap: float = 1e-3


SCENARIOS = {
    "S0 现状（不投资）": Options(pv=False, bess=False, hp=False, cascade=False, reuse=False, anaerobic=False),
    "S1 厂内节能（光伏/储能/热泵）": Options(cascade=False, reuse=False, anaerobic=False),
    "S2 +水梯级利用与再生水": Options(anaerobic=False),
    "S3 全部（+厌氧沼气与蒸汽管网）": Options(),
}


def _cop(case: Case, s: str) -> float:
    """热泵 COP：卡诺效率法，冷凝温度=供热温度+5K，蒸发温度=余热温度-5K。"""
    t_sup = case.annual_val(s, "lt_supply_T_C") or 70.0
    t_src = case.annual_val(s, "waste_heat_T_C") or 30.0
    eff = case.tech("hp", "carnot_eff", 0.5)
    cop_max = case.tech("hp", "cop_max", 8.0)
    t_c, t_e = t_sup + 5.0, t_src - 5.0
    if t_c <= t_e:
        return cop_max
    return max(1.5, min(cop_max, eff * (t_c + 273.15) / (t_c - t_e)))


def transformer_kva(case: Case, s: str) -> tuple[float, bool]:
    """变压器容量 kVA 和是否为假设值。没填时按现状最高负荷、负载率 70%、功率因数 0.9 反推。"""
    row = case.sites.loc[case.sites["site_id"].astype(str) == s]
    v = pd.to_numeric(row["transformer_kVA"], errors="coerce").iloc[0] if "transformer_kVA" in row else float("nan")
    if v == v and v > 0:
        return float(v), False
    return math.ceil(max(case.hourly(s, "elec_MWh").values()) / 0.63 / 100) * 100.0, True


def build_model(case: Case, members: list[str] | None = None, opt: Options | None = None) -> pyo.ConcreteModel:
    opt = opt or Options()
    E = list(members) if members is not None else case.enterprises
    T = case.T
    wt = {t: case.days(t[0]) for t in T}           # 每个典型日小时代表的一年小时数
    r = case.info("discount_rate")
    cp = opt.carbon_price if opt.carbon_price is not None else case.info("carbon_price_shadow", 0.0)

    def ann(tech: str) -> float:
        """年化系数 = 资本回收系数 + 年运维比例。"""
        return crf(r, case.tech(tech, "life_yr")) + case.tech(tech, "om_frac", 0.0)

    # ---------- 数据 ----------
    De = {s: case.hourly(s, "elec_MWh") for s in E}
    Dst = {s: case.hourly(s, "steam_GJ") for s in E}
    Dlt = {s: case.hourly(s, "lt_heat_GJ") for s in E}
    DP = {s: case.hourly(s, "water_P_m3") for s in E}
    DU = {s: case.hourly(s, "water_U_m3") for s in E}
    DL = {s: case.hourly(s, "water_L_m3") for s in E}
    WW = {s: case.hourly(s, "ww_m3") for s in E}
    CE = {s: case.hourly(s, "clean_effluent_m3") for s in E}
    WH = {s: case.hourly(s, "waste_heat_GJ") for s in E}
    cod = {s: case.annual_val(s, "ww_cod_mgL") for s in E}           # mg/L = g/m3
    eta_b = {s: case.site_attr(s, "boiler_eff") for s in E}
    cop = {s: _cop(case, s) for s in E}
    pv_prof = case.park_series("pv")
    price = case.park_series("price_elec")

    cod_thr = case.tech("anaerobic", "min_cod_mgL", 2000.0)
    # COD 负荷（kg/h）：清净排水按 COD≈0 处理，所以总负荷不受梯级利用影响
    L = {t: sum(WW[s][t] * cod[s] / 1000.0 for s in E) for t in T}
    Lhigh = {t: sum(WW[s][t] * cod[s] / 1000.0 for s in E if cod[s] >= cod_thr) for t in T}

    pairs = [(i, j) for i in E for j in E]
    plen = {(i, j): (case.tech("cascade", "internal_len_m", 200.0) if i == j else case.dist(i, j)) for i, j in pairs}
    W = case.wwtp
    dW = {s: case.dist(W, s) for s in E}

    m = pyo.ConcreteModel(name=f"park_{'_'.join(E)}")
    m.E = pyo.Set(initialize=E, ordered=True)
    m.T = pyo.Set(initialize=T, dimen=2, ordered=True)
    m.P = pyo.Set(initialize=pairs, dimen=2)
    m._meta = dict(E=E, T=T, wt=wt, cop=cop, L=L, Lhigh=Lhigh, cp=cp, opt=opt, plen=plen, dW=dW)
    NN = pyo.NonNegativeReals

    # ---------- 投资变量 ----------
    kwp_per_m2 = case.tech("pv", "kWp_per_m2", 0.15)
    pv_old = {s: case.pv_existing(s) for s in E}          # 已有光伏，占用一部分屋顶
    pv_max = {s: max(0.0, case.site_attr(s, "roof_area_m2") * kwp_per_m2 - pv_old[s]) * (opt.pv_fixed or 1.0) for s in E}
    bess_max = {s: 4.0 * max(De[s].values()) for s in E}
    hp_max = {s: max(Dlt[s].values()) for s in E}
    m.Kpv = pyo.Var(m.E, within=NN, bounds=lambda m, s: (0, pv_max[s] if opt.pv else 0))
    m.Kb = pyo.Var(m.E, within=NN, bounds=lambda m, s: (0, bess_max[s] if opt.bess else 0))
    m.Khp = pyo.Var(m.E, within=NN, bounds=lambda m, s: (0, hp_max[s] if opt.hp else 0))
    m.ypv = pyo.Var(m.E, within=pyo.Binary)
    m.yb = pyo.Var(m.E, within=pyo.Binary)
    m.yhp = pyo.Var(m.E, within=pyo.Binary)
    m.c_pv = pyo.Constraint(m.E, rule=lambda m, s: m.Kpv[s] <= pv_max[s] * m.ypv[s])
    if opt.pv and opt.pv_fixed is not None:
        for s in E:
            m.Kpv[s].fix(pv_max[s])
    m.Kx = pyo.Var(m.E, within=NN, bounds=lambda m, s: (0, pv_max[s] * opt.pv_extra if opt.pv else 0))   # 车棚、空地光伏
    Kall = lambda s: m.Kpv[s] + m.Kx[s] + pv_old[s]
    m.c_b = pyo.Constraint(m.E, rule=lambda m, s: m.Kb[s] <= bess_max[s] * m.yb[s])
    m.c_hp = pyo.Constraint(m.E, rule=lambda m, s: m.Khp[s] <= hp_max[s] * m.yhp[s])

    m.x = pyo.Var(m.P, within=pyo.Binary)            # 梯级利用管线
    F0 = {t: sum(WW[s][t] for s in E) for t in T}
    ru_max = max(F0.values()) if opt.reuse else 0.0
    m.Kru = pyo.Var(within=NN, bounds=(0, ru_max))   # 再生水厂处理能力 m3/h
    m.yru = pyo.Var(within=pyo.Binary)
    m.zrw = pyo.Var(m.E, within=pyo.Binary)           # 再生水管网 -> s
    an_max = max(Lhigh.values()) if opt.anaerobic else 0.0
    m.Kan = pyo.Var(within=NN, bounds=(0, an_max))    # 厌氧处理能力 kg COD/h
    m.yan = pyo.Var(within=pyo.Binary)
    ych4 = case.tech("anaerobic", "ch4_Nm3_per_kgCOD")
    eta_an = case.tech("anaerobic", "cod_removal")
    leak = case.tech("anaerobic", "ch4_leak_frac", 0.0)
    eta_bb = case.tech("biogas_boiler", "eff")
    bb_max = an_max * ych4 * CH4_LHV_KWH_PER_NM3 * eta_bb
    m.Kbb = pyo.Var(within=NN, bounds=(0, bb_max))   # 沼气锅炉 kW
    m.zst = pyo.Var(m.E, within=pyo.Binary)          # 蒸汽管网 -> s
    m.c_ru = pyo.Constraint(expr=m.Kru <= max(ru_max, 1e-6) * m.yru)
    m.c_an = pyo.Constraint(expr=m.Kan <= max(an_max, 1e-6) * m.yan)
    m.c_bb = pyo.Constraint(expr=m.Kbb <= max(bb_max, 1e-6) * m.yan)
    if not opt.cascade:
        for p in pairs:
            m.x[p].fix(0)
    if not opt.reuse:
        m.yru.fix(0)
        for s in E:
            m.zrw[s].fix(0)
    if not opt.anaerobic:
        m.yan.fix(0)
        for s in E:
            m.zst[s].fix(0)
    for flag, y in [(opt.pv, m.ypv), (opt.bess, m.yb), (opt.hp, m.yhp)]:
        if not flag:
            for s in E:
                y[s].fix(0)

    # ---------- 运行变量 ----------
    m.Pg = pyo.Var(m.E, m.T, within=NN)       # 购电
    m.Pexp = pyo.Var(m.E, m.T, within=NN)     # 光伏上网
    m.Ppv = pyo.Var(m.E, m.T, within=NN)      # 光伏自用
    m.give = pyo.Var(m.E, m.T, within=NN)     # 光伏送给园区内其他用户
    m.take = pyo.Var(m.E, m.T, within=NN)     # 从园区内其他用户收到的光伏
    m.takeW = pyo.Var(m.T, within=NN)         # 污水厂收到的光伏
    if not opt.share_pv:
        for v in (m.give, m.take, m.takeW):
            v.fix(0)
    # 上网电价高于购电价的时段，同一块电表不能一边卖一边买
    sell = opt.export_price if opt.export_price is not None else case.info("price_pv_export")
    pv0, buy = case.park_series("pv"), case.park_series("price_elec")
    both = [t for t in T if pv0.get(t, 0) > 0 and sell > buy[t]]
    if both:
        m.yexp = pyo.Var(m.E, range(len(both)), within=pyo.Binary)
        m.c_both = pyo.ConstraintList()
        for s in E:
            big_buy = 20 * max(1.0, max(case.hourly(s, "elec_MWh").values()))
            big_sell = pv_max[s] * (1 + opt.pv_extra) + pv_old[s]
            for i, t in enumerate(both):
                m.c_both.add(m.Pexp[(s, *t)] <= big_sell * pv0[t] * m.yexp[s, i])
                m.c_both.add(m.Pg[(s, *t)] <= big_buy * (1 - m.yexp[s, i]))
    m.c_share = pyo.Constraint(m.T, rule=lambda m, d, h: pyo.Constraint.Skip if not opt.share_pv else
        sum(m.give[s, d, h] - m.take[s, d, h] for s in E) == m.takeW[d, h])
    m.ch = pyo.Var(m.E, m.T, within=NN)
    m.dis = pyo.Var(m.E, m.T, within=NN)
    m.soc = pyo.Var(m.E, m.T, within=NN)
    m.Pmax = pyo.Var(m.E, within=NN)
    m.Qgs = pyo.Var(m.E, m.T, within=NN)      # 燃气锅炉供蒸汽
    m.Qgl = pyo.Var(m.E, m.T, within=NN)      # 燃气锅炉供低温热
    m.Qhp = pyo.Var(m.E, m.T, within=NN)      # 热泵供低温热
    m.Qnet = pyo.Var(m.E, m.T, within=NN)     # 管网蒸汽
    m.tapU = pyo.Var(m.E, m.T, within=NN)
    m.tapL = pyo.Var(m.E, m.T, within=NN)
    m.RWU = pyo.Var(m.E, m.T, within=NN)
    m.RWL = pyo.Var(m.E, m.T, within=NN)
    m.C = pyo.Var(m.P, m.T, within=NN)       # 梯级利用水量 i -> j
    m.Fru = pyo.Var(m.T, within=NN)
    m.Ran = pyo.Var(m.T, within=NN)           # 厌氧去除 COD kg/h
    m.Qbb = pyo.Var(m.T, within=NN)
    m.PWmax = pyo.Var(within=NN)

    rt = case.tech("bess", "rt_eff")
    eta_c = eta_d = math.sqrt(rt)
    c_rate = case.tech("bess", "c_rate", 0.5)
    e_casc = case.tech("cascade", "pump_kWh_per_m3", 0.05)
    e_rw = case.tech("reuse", "pipe_pump_kWh_per_m3", 0.15)

    # 错峰：同一天内挪动，总用电量不变。充电站和冷库有各自的规则（sites 表 flex 列）
    kind = {s: str(case.sites.loc[case.sites["site_id"].astype(str) == s, "flex"].iloc[0]) if "flex" in case.sites else "" for s in E}
    use_ev, use_cold = ({s: flag and kind[s] == k for s in E} for flag, k in ((opt.ev, "ev"), (opt.cold, "cold")))
    days = sorted({d for d, _ in T})
    dmax = {(s, d): max(De[s][(d, k)] for k in range(24)) for s in E for d in days}
    ev_kw = {s: case.tech("ev", "charger_kW", 3 * max(De[s].values())) for s in E}
    ev_av = {s: case._shape(s, "ev_avail") for s in E}
    up_f, dn_f, loss = case.tech("cold", "up_frac", 0.4), case.tech("cold", "dn_frac", 0.6), case.tech("cold", "loss_per_h", 0.03)
    cap_cold = {s: opt.cold_buffer_h * sum(wt[t] * De[s][t] for t in T) / sum(wt.values()) for s in E}

    def up_ub(m, s, d, h):
        if use_ev[s]:
            return max(0.0, ev_kw[s] - De[s][(d, h)]) * ev_av[s].get((d, h), 1.0)
        return up_f * dmax[s, d] if use_cold[s] else opt.shift * dmax[s, d]

    def dn_ub(m, s, d, h):
        return (opt.ev_flex if use_ev[s] else dn_f if use_cold[s] else opt.shift) * De[s][(d, h)]
    m.up = pyo.Var(m.E, m.T, within=NN, bounds=lambda m, s, d, h: (0, up_ub(m, s, d, h)))
    m.dn = pyo.Var(m.E, m.T, within=NN, bounds=lambda m, s, d, h: (0, dn_ub(m, s, d, h)))
    m.c_shift = pyo.Constraint(m.E, days, rule=lambda m, s, d: pyo.Constraint.Skip if use_cold[s] else
        sum(m.up[s, d, h] - m.dn[s, d, h] for h in range(24)) == 0)
    m.cs = pyo.Var(m.E, m.T, within=NN, bounds=lambda m, s, d, h: (0, cap_cold[s] if use_cold[s] else 0))   # 冷库多制的冷量，折算成电量
    m.c_cs = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h: pyo.Constraint.Skip if not use_cold[s] else
        m.cs[s, d, h] == (1 - loss) * m.cs[s, d, 23 if h == 0 else h - 1] + m.up[s, d, h] - m.dn[s, d, h])
    m.c_evcap = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h: pyo.Constraint.Skip if not use_ev[s] else
        De[s][(d, h)] + m.up[s, d, h] - m.dn[s, d, h] <= ev_kw[s])

    hp_el = lambda m, s, t: m.Qhp[s, t] / cop[s]
    m.c_elec = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h:
        De[s][(d, h)] + m.up[s, d, h] - m.dn[s, d, h] + hp_el(m, s, (d, h)) + m.ch[s, d, h]
        + e_casc * sum(m.C[s, j, d, h] for j in E)
        == m.Pg[s, d, h] + m.Ppv[s, d, h] + m.take[s, d, h] + m.dis[s, d, h])
    m.c_pvgen = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h:
        m.Ppv[s, d, h] + m.Pexp[s, d, h] + m.give[s, d, h] <= Kall(s) * pv_prof[(d, h)])
    if opt.export_cap is not None:
        m.c_export = pyo.Constraint(expr=sum(wt[t] * m.Pexp[s, t] for s in E for t in T)
                                    <= opt.export_cap * sum(wt[t] * pv_prof[t] * Kall(s) for s in E for t in T))
    m.c_pmax = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h: m.Pmax[s] >= m.Pg[s, d, h])

    def soc_rule(m, s, d, h):
        prev = m.soc[s, d, 23 if h == 0 else h - 1]   # 典型日内循环
        return m.soc[s, d, h] == prev + eta_c * m.ch[s, d, h] - m.dis[s, d, h] / eta_d
    m.c_soc = pyo.Constraint(m.E, m.T, rule=soc_rule)
    m.c_socmax = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h: m.soc[s, d, h] <= m.Kb[s])
    m.c_chmax = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h: m.ch[s, d, h] <= c_rate * m.Kb[s])
    m.c_dismax = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h: m.dis[s, d, h] <= c_rate * m.Kb[s])

    m.c_steam = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h:
        Dst[s][(d, h)] == m.Qgs[s, d, h] + m.Qnet[s, d, h])
    m.c_lt = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h:
        Dlt[s][(d, h)] == m.Qhp[s, d, h] + m.Qgl[s, d, h])
    m.c_hpcap = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h: m.Qhp[s, d, h] <= m.Khp[s])
    m.c_hpsrc = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h:
        m.Qhp[s, d, h] * (1 - 1 / cop[s]) <= WH[s][(d, h)])

    # 水
    m.c_wU = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h:
        DU[s][(d, h)] == m.tapU[s, d, h] + m.RWU[s, d, h])
    m.c_wL = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h:
        DL[s][(d, h)] == m.tapL[s, d, h] + m.RWL[s, d, h] + sum(m.C[i, s, d, h] for i in E))
    m.c_ce = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h:
        sum(m.C[s, j, d, h] for j in E) <= CE[s][(d, h)])
    dlmax = {s: max(DL[s].values()) for s in E}
    m.c_xcap = pyo.Constraint(m.P, m.T, rule=lambda m, i, j, d, h: m.C[i, j, d, h] <= dlmax[j] * m.x[i, j])
    dulmax = {s: max(DU[s][t] + DL[s][t] for t in T) for s in E}
    m.c_rwnet = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h:
        m.RWU[s, d, h] + m.RWL[s, d, h] <= dulmax[s] * m.zrw[s])

    # 污水厂
    m.F = pyo.Expression(m.T, rule=lambda m, d, h:
        sum(WW[s][(d, h)] for s in E) - sum(m.C[i, j, d, h] for i, j in pairs))
    rec = case.tech("reuse", "recovery")
    m.c_ru1 = pyo.Constraint(m.T, rule=lambda m, d, h: m.Fru[d, h] <= m.F[d, h])
    m.c_ru2 = pyo.Constraint(m.T, rule=lambda m, d, h: m.Fru[d, h] <= m.Kru)
    m.c_ru3 = pyo.Constraint(m.T, rule=lambda m, d, h:
        sum(m.RWU[s, d, h] + m.RWL[s, d, h] for s in E) <= rec * m.Fru[d, h])
    m.c_an1 = pyo.Constraint(m.T, rule=lambda m, d, h: m.Ran[d, h] <= m.Kan)
    m.c_an2 = pyo.Constraint(m.T, rule=lambda m, d, h: m.Ran[d, h] <= eta_an * Lhigh[(d, h)])
    m.c_bb1 = pyo.Constraint(m.T, rule=lambda m, d, h: m.Qbb[d, h] <= m.Kbb)
    m.c_bb2 = pyo.Constraint(m.T, rule=lambda m, d, h:
        m.Qbb[d, h] <= eta_bb * (1 - leak) * ych4 * CH4_LHV_KWH_PER_NM3 * m.Ran[d, h])
    st_loss = case.tech("steam_net", "loss_frac", 0.08)
    m.c_net = pyo.Constraint(m.T, rule=lambda m, d, h:
        sum(m.Qnet[s, d, h] for s in E) <= (1 - st_loss) * m.Qbb[d, h])
    dstmax = {s: max(Dst[s].values()) for s in E}
    m.c_zst = pyo.Constraint(m.E, m.T, rule=lambda m, s, d, h: m.Qnet[s, d, h] <= dstmax[s] * m.zst[s])

    a_m3 = case.tech("wwtp", "kWh_per_m3")
    b_cod = case.tech("wwtp", "kWh_per_kgCOD")
    e_ru = case.tech("reuse", "kWh_per_m3")
    m.PW = pyo.Expression(m.T, rule=lambda m, d, h:
        a_m3 * m.F[d, h] + b_cod * (L[(d, h)] - m.Ran[d, h]) + e_ru * m.Fru[d, h]
        + e_rw * sum(m.RWU[s, d, h] + m.RWL[s, d, h] for s in E))
    m.PgW = pyo.Expression(m.T, rule=lambda m, d, h: m.PW[d, h] - m.takeW[d, h])      # 污水厂购电
    m.c_pgw = pyo.Constraint(m.T, rule=lambda m, d, h: m.PgW[d, h] >= 0)
    m.c_pw = pyo.Constraint(m.T, rule=lambda m, d, h: m.PWmax >= m.PgW[d, h])

    # ---------- 年度量 ----------
    S = lambda expr_fn: sum(wt[t] * expr_fn(t) for t in T)
    m.fuel_kwh = pyo.Expression(m.E, rule=lambda m, s:
        S(lambda t: (m.Qgs[s, t] + m.Qgl[s, t]) / eta_b[s]))
    m.grid_kwh = pyo.Expression(expr=S(lambda t: sum(m.Pg[s, t] for s in E) + m.PgW[t]))
    m.tap_m3 = pyo.Expression(expr=S(lambda t: sum(DP[s][t] + m.tapU[s, t] + m.tapL[s, t] for s in E)))
    m.ch4_nm3 = pyo.Expression(expr=S(lambda t: m.Ran[t] * ych4))

    ef_grid = case.info("ef_grid_tCO2_per_MWh")
    ef_ng = case.info("ef_ng_tCO2_per_GJ")
    gwp = case.info("gwp_ch4", 27.9)
    mcf_aer = case.info("mcf_aerobic", 0.0)
    bo = case.info("bo_kgCH4_per_kgCOD", 0.25)
    m.emis_s2 = pyo.Expression(expr=m.grid_kwh / 1000.0 * ef_grid)
    m.emis_s1_fuel = pyo.Expression(expr=sum(m.fuel_kwh[s] for s in E) / GJ_TO_KWH * ef_ng)
    m.emis_s1_ch4 = pyo.Expression(expr=(leak * m.ch4_nm3 * CH4_KG_PER_NM3
                                         + mcf_aer * bo * S(lambda t: L[t] - m.Ran[t])) / 1000.0 * gwp)
    m.emis = pyo.Expression(expr=m.emis_s2 + m.emis_s1_fuel + m.emis_s1_ch4)

    # ---------- 成本 ----------
    pv_cost = lambda s: case.tech("pv", "capex_fixed", 0.0) * m.ypv[s] + case.tech("pv", "capex_per_kWp") * m.Kpv[s]
    b_cost = lambda s: case.tech("bess", "capex_fixed", 0.0) * m.yb[s] + case.tech("bess", "capex_per_kWh") * m.Kb[s]
    hp_cost = lambda s: case.tech("hp", "capex_fixed", 0.0) * m.yhp[s] + case.tech("hp", "capex_per_kW") * m.Khp[s]
    x_cost = lambda i, j: (case.tech("cascade", "capex_fixed", 0.0)
                           + case.tech("cascade", "capex_per_m") * plen[(i, j)]) * m.x[i, j]
    ru_cost = case.tech("reuse", "capex_fixed", 0.0) * m.yru + case.tech("reuse", "capex_per_m3d") * 24 * m.Kru
    rwp_cost = lambda s: case.tech("reuse", "pipe_capex_per_m") * dW[s] * m.zrw[s]
    an_cost = case.tech("anaerobic", "capex_fixed", 0.0) * m.yan + case.tech("anaerobic", "capex_per_kgCODd") * 24 * m.Kan
    bb_cost = case.tech("biogas_boiler", "capex_per_kW") * m.Kbb
    st_cost = lambda s: case.tech("steam_net", "capex_per_m") * dW[s] * m.zst[s]

    # 分技术投资额：(界面名称, 技术卡片 id, 投资表达式)
    items = [
        ("屋顶光伏", "pv", sum(pv_cost(s) for s in E)),
        ("储能", "bess", sum(b_cost(s) for s in E)),
        ("余热热泵", "hp", sum(hp_cost(s) for s in E)),
        ("梯级利用管线", "cascade", sum(x_cost(i, j) for i, j in pairs)),
        ("再生水厂与管网", "reuse", ru_cost + sum(rwp_cost(s) for s in E)),
        ("厌氧预处理", "anaerobic", an_cost),
        ("沼气锅炉", "biogas_boiler", bb_cost),
        ("蒸汽管网", "steam_net", sum(st_cost(s) for s in E)),
    ]
    if opt.pv_extra:
        items.insert(1, ("车棚空地光伏", "pv", sum(case.tech("pv", "capex_per_kWp") * (1 + opt.pv_extra_premium) * m.Kx[s] for s in E)))
    m._meta["capex_items"] = items
    m._meta["annuity"] = sum(crf(r, case.tech(k, "life_yr")) * e for _, k, e in items)
    m.capex = pyo.Expression(expr=sum(e for _, _, e in items))
    m.cost_capex_ann = pyo.Expression(expr=sum(ann(k) * e for _, k, e in items))

    feed_in = opt.export_price if opt.export_price is not None else case.info("price_pv_export")
    dc = case.info("demand_charge_per_kW_month", 0.0)
    cc = case.info("capacity_charge_per_kVA_month", 0.0)
    # 基本电费：按最大需量（合同需量不低于变压器容量的 40%）或按变压器容量，二选一
    m.Bas = pyo.Var(m.E, within=NN)
    m.zcap = pyo.Var(m.E, within=pyo.Binary)           # 1=按容量
    m.c_bas = pyo.ConstraintList()
    for s in E:
        if opt.ev_exempt and kind[s] == "ev":
            m.zcap[s].fix(0)
            m.Bas[s].fix(0)
            if opt.basic is not None:
                m.c_bas.add(m.Pmax[s] <= 0.95 * transformer_kva(case, s)[0])
            continue
        if opt.basic is None:
            m.zcap[s].fix(0)
            m.c_bas.add(m.Bas[s] >= 12 * dc * m.Pmax[s])
            continue
        kva = transformer_kva(case, s)[0]
        if opt.basic != "best":
            m.zcap[s].fix(int(opt.basic == "capacity"))
        big = 12 * dc * kva
        m.c_bas.add(m.Pmax[s] <= 0.95 * kva)
        m.c_bas.add(m.Bas[s] >= 12 * dc * m.Pmax[s] - big * m.zcap[s])
        m.c_bas.add(m.Bas[s] >= 0.4 * big * (1 - m.zcap[s]))
        m.c_bas.add(m.Bas[s] >= 12 * cc * kva * m.zcap[s])
    m.cost_elec = pyo.Expression(expr=
        S(lambda t: price[t] * (sum(m.Pg[s, t] for s in E) + m.PgW[t]) - feed_in * sum(m.Pexp[s, t] for s in E))
        + sum(m.Bas[s] for s in E) + 12 * dc * m.PWmax)
    # 绿电：直供（光伏自用）、绿电交易、绿证，单位 MWh/年
    m.Gt = pyo.Var(within=NN)
    m.Gc = pyo.Var(within=NN)
    if opt.green_share is None or opt.cert_price is None:
        m.Gc.fix(0)
    if opt.green_share is None:
        m.Gt.fix(0)
    m.use_MWh = pyo.Expression(expr=S(lambda t: sum(m.Pg[s, t] + m.Ppv[s, t] + m.take[s, t] for s in E) + m.PW[t]) / 1000)
    m.direct_MWh = pyo.Expression(expr=S(lambda t: sum(m.Ppv[s, t] + m.give[s, t] for s in E)) / 1000)
    m.c_gmax = pyo.Constraint(expr=m.Gt + m.Gc <= m.grid_kwh / 1000)
    if opt.green_share is not None:
        m.c_green = pyo.Constraint(expr=m.direct_MWh + m.Gt + m.Gc >= opt.green_share * m.use_MWh)
    if opt.direct_share is not None:
        m.c_direct = pyo.Constraint(expr=m.direct_MWh >= opt.direct_share * m.use_MWh)
    m.cost_green = pyo.Expression(expr=opt.trade_price * m.Gt + (opt.cert_price or 0.0) * m.Gc)
    ng_price = case.info("price_ng_per_Nm3")
    ng_ncv = case.info("ng_ncv_GJ_per_Nm3")
    m.cost_gas = pyo.Expression(expr=sum(m.fuel_kwh[s] for s in E) / GJ_TO_KWH / ng_ncv * ng_price)
    m.cost_water = pyo.Expression(expr=m.tap_m3 * case.info("price_tap_water_per_m3"))
    sludge = case.tech("wwtp", "sludge_t_per_kgCOD") * case.info("price_sludge_per_t")
    m.cost_wwtp = pyo.Expression(expr=S(lambda t:
        sludge * (L[t] - m.Ran[t])
        + case.info("discharge_fee_per_m3", 0.0) * (m.F[t] - sum(m.RWU[s, t] + m.RWL[s, t] for s in E))
        + case.tech("reuse", "chem_per_m3", 0.0) * m.Fru[t]
        + case.tech("anaerobic", "opex_per_kgCOD", 0.0) * m.Ran[t]))
    m.cost_carbon = pyo.Expression(expr=cp * m.emis)
    m.cost = pyo.Expression(expr=m.cost_capex_ann + m.cost_elec + m.cost_gas + m.cost_water + m.cost_wwtp + m.cost_carbon + m.cost_green)

    if opt.emis_cap is not None:
        m.c_emis = pyo.Constraint(expr=m.emis <= opt.emis_cap)
    if opt.water_cap is not None:
        m.c_water = pyo.Constraint(expr=m.tap_m3 <= opt.water_cap)
    obj = {"cost": m.cost, "emissions": m.emis + 1e-6 * m.cost, "water": m.tap_m3 + 1e-6 * m.cost}[opt.objective]
    if opt.share_pv:      # 极小的惩罚，避免各厂之间无意义地来回倒电；不计入成本
        obj = obj + 0.002 * S(lambda t: sum(m.give[s, t] for s in E))
    m.obj = pyo.Objective(expr=obj, sense=pyo.minimize)
    return m


_SOLVING = threading.Lock()      # 求解器不支持多线程同时求解，会互相卡死；多人同时使用时排队


def solve(m: pyo.ConcreteModel, opt: Options | None = None) -> str:
    opt = opt or m._meta["opt"]
    solver = pyo.SolverFactory("appsi_highs")
    solver.options["mip_rel_gap"] = opt.mip_gap
    try:
        with _SOLVING:
            res = solver.solve(m, load_solutions=True, timelimit=opt.time_limit)
    except RuntimeError as e:   # 无可行解时 appsi 会在加载解时报错
        return f"failed: {e}"[:200]
    return str(res.solver.termination_condition)


def run(case: Case, members: list[str] | None = None, opt: Options | None = None) -> dict:
    opt = opt or Options()
    m = build_model(case, members, opt)
    status = solve(m, opt)
    if "optimal" not in status.lower() and "maxtimelimit" not in status.lower():
        return {"status": status, "ok": False}
    return {"status": status, "ok": True, **extract(case, m)}


def _v(x) -> float:
    v = pyo.value(x, exception=False)
    return 0.0 if v is None else float(v)


def extract(case: Case, m: pyo.ConcreteModel) -> dict:
    meta = m._meta
    E, T, wt, plen, dW = meta["E"], meta["T"], meta["wt"], meta["plen"], meta["dW"]
    S = lambda fn: sum(wt[t] * fn(t) for t in T)
    cap = []
    for s in E:
        for name, var, unit in [("屋顶光伏", m.Kpv, "kWp"), ("车棚空地光伏", m.Kx, "kWp"), ("储能", m.Kb, "kWh"), ("余热热泵", m.Khp, "kW")]:
            if _v(var[s]) > 1e-3:
                cap.append({"技术": name, "位置": s, "容量": _v(var[s]), "单位": unit})
        if _v(m.zrw[s]) > 0.5:
            cap.append({"技术": "再生水管网", "位置": f"污水厂→{s}", "容量": dW[s], "单位": "m"})
        if _v(m.zst[s]) > 0.5:
            cap.append({"技术": "沼气蒸汽管网", "位置": f"污水厂→{s}", "容量": dW[s], "单位": "m"})
    for i, j in plen:
        if _v(m.x[i, j]) > 0.5:
            cap.append({"技术": "清净排水梯级利用管线", "位置": f"{i}→{j}" if i != j else f"{i} 厂内回用",
                        "容量": plen[(i, j)], "单位": "m"})
    for name, var, unit, mult in [("再生水厂（UF+RO）", m.Kru, "m3/d", 24), ("厌氧预处理", m.Kan, "kg COD/d", 24),
                                  ("沼气锅炉", m.Kbb, "kW", 1)]:
        if _v(var) > 1e-3:
            cap.append({"技术": name, "位置": "污水厂", "容量": _v(var) * mult, "单位": unit})

    ledger = []
    for s in E:
        ledger.append({
            "企业": s,
            "购电 MWh": S(lambda t: _v(m.Pg[s, t])) / 1000,
            "光伏自用 MWh": S(lambda t: _v(m.Ppv[s, t])) / 1000,
            "光伏上网 MWh": S(lambda t: _v(m.Pexp[s, t])) / 1000,
            "天然气 万Nm3": _v(m.fuel_kwh[s]) / GJ_TO_KWH / case.info("ng_ncv_GJ_per_Nm3") / 1e4,
            "热泵供热 GJ": S(lambda t: _v(m.Qhp[s, t])) / GJ_TO_KWH,
            "管网蒸汽 GJ": S(lambda t: _v(m.Qnet[s, t])) / GJ_TO_KWH,
            "自来水 万m3": (S(lambda t: _v(m.tapU[s, t]) + _v(m.tapL[s, t])) + case.annual_val(s, "water_P_m3")) / 1e4,
            "再生水 万m3": S(lambda t: _v(m.RWU[s, t]) + _v(m.RWL[s, t])) / 1e4,
            "梯级来水 万m3": S(lambda t: sum(_v(m.C[i, s, t]) for i in E)) / 1e4,
        })
    ledger = pd.DataFrame(ledger)
    ef_grid = case.info("ef_grid_tCO2_per_MWh")
    ledger["范围2 tCO2"] = ledger["购电 MWh"] * ef_grid
    ledger["范围1燃气 tCO2"] = ledger["天然气 万Nm3"] * 1e4 * case.info("ng_ncv_GJ_per_Nm3") * case.info("ef_ng_tCO2_per_GJ")

    park = {
        "污水厂进水 万m3": S(lambda t: _v(m.F[t])) / 1e4,
        "污水厂用电 MWh": S(lambda t: _v(m.PW[t])) / 1000,
        "厌氧去除COD t": S(lambda t: _v(m.Ran[t])) / 1000,
        "甲烷产量 万Nm3": _v(m.ch4_nm3) / 1e4,
        "沼气锅炉供热 GJ": S(lambda t: _v(m.Qbb[t])) / GJ_TO_KWH,
        "再生水厂处理量 万m3": S(lambda t: _v(m.Fru[t])) / 1e4,
    }
    # 光伏去向：先供本厂当时的负荷，再算充进储能的部分，其余是共享、上网、弃电
    pv_prof, flow = case.park_series("pv"), {k: 0.0 for k in ("发电", "当时自用", "存入储能", "园区共享", "上网", "弃电")}
    for s in E:
        for t in T:
            gen, use = (_v(m.Kpv[s]) + _v(m.Kx[s]) + case.pv_existing(s)) * pv_prof[t], _v(m.Ppv[s, t])
            stored = max(0.0, min(_v(m.ch[s, t]), _v(m.ch[s, t]) - _v(m.Pg[s, t]) - _v(m.take[s, t]) - _v(m.dis[s, t])))
            stored = min(stored, use)
            give, exp = _v(m.give[s, t]), _v(m.Pexp[s, t])
            for k, v in zip(flow, (gen, use - stored, stored, give, exp, max(0.0, gen - use - give - exp))):
                flow[k] += wt[t] * v / 1000
    total_use = S(lambda t: sum(_v(m.Pg[s, t]) + _v(m.Ppv[s, t]) + _v(m.take[s, t]) for s in E) + _v(m.PW[t])) / 1000
    costs = {
        "投资年金+运维": _v(m.cost_capex_ann), "电费": _v(m.cost_elec), "燃气费": _v(m.cost_gas),
        "水费": _v(m.cost_water), "污水厂运行": _v(m.cost_wwtp), "碳成本": _v(m.cost_carbon),
    }
    if _v(m.cost_green):
        costs["绿电溢价和绿证"] = _v(m.cost_green)
    totals = {
        "年化总成本 万元": _v(m.cost) / 1e4,
        "总投资 万元": _v(m.capex) / 1e4,
        "碳排放 tCO2e": _v(m.emis),
        "  其中范围2": _v(m.emis_s2),
        "  其中燃气": _v(m.emis_s1_fuel),
        "  其中甲烷": _v(m.emis_s1_ch4),
        "新鲜水 万m3": _v(m.tap_m3) / 1e4,
    }
    disp = []
    for s in E:
        for (d, h) in T:
            disp.append({"site": s, "day_type": d, "hour": h, "购电": _v(m.Pg[s, d, h]), "光伏自用": _v(m.Ppv[s, d, h]),
                         "储能放电": _v(m.dis[s, d, h]), "储能充电": _v(m.ch[s, d, h]),
                         "移入": _v(m.up[s, d, h]), "移出": _v(m.dn[s, d, h]),
                         "锅炉蒸汽": _v(m.Qgs[s, d, h]), "管网蒸汽": _v(m.Qnet[s, d, h]),
                         "锅炉低温热": _v(m.Qgl[s, d, h]), "热泵": _v(m.Qhp[s, d, h])})
    return {"capacities": pd.DataFrame(cap), "ledger": ledger, "park": park,
            "capex_by_tech": {n: _v(e) for n, _, e in meta["capex_items"]},
            # 年现金支出 = 总成本 − 投资年金 − 碳成本（影子碳价不是现金），用于算静态回收期
            "cash_cost": _v(m.cost) - _v(meta["annuity"]) - _v(m.cost_carbon),
            "costs": costs, "totals": totals, "dispatch": pd.DataFrame(disp),
            "basic": {s: {"费用": _v(m.Bas[s]), "按容量": _v(m.zcap[s]) > 0.5, "最高购电 kW": _v(m.Pmax[s])} for s in E},
            "green": {"直供": _v(m.direct_MWh), "绿电交易": _v(m.Gt), "绿证": _v(m.Gc)},
            "shifted_MWh": S(lambda t: sum(_v(m.dn[s, t]) for s in E)) / 1000,
            "pv_flow": flow, "use_MWh": total_use,
            "cop": [meta["cop"][s] for s in E], "emis_ch4": _v(m.emis_s1_ch4),
            "cost": _v(m.cost), "emis": _v(m.emis), "water": _v(m.tap_m3), "capex": _v(m.capex)}


def run_scenarios(case: Case, scenarios: dict | None = None, carbon_price: float | None = None) -> dict:
    out = {}
    for name, o in (scenarios or SCENARIOS).items():
        o = replace(o, carbon_price=carbon_price) if carbon_price is not None else o
        out[name] = run(case, opt=o)
    return out
