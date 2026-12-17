"""财务测算：税、补贴、贷款之后，投资方实际能拿到多少。

两种投资方：
  owner  企业（园区）自己投：节约全部归自己，按自身所得税率纳税
  emc    节能服务公司投（合同能源管理）：合同期内按比例分享节约，期满资产无偿移交企业

口径（与优化模型的区别在这里统一处理）：
  - 优化模型用含税能源价；一般纳税人能抵扣进项税，所以真实节约按不含税价计算
  - 设备造价按不含税处理；投资时另付进项税，之后从销项税里抵回，只影响现金流时间
  - 价格不随时间上涨；节约额按固定比例逐年衰减
金额单位：元。年份 0 为投资年，收益从第 1 年开始。
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import pandas as pd

# 技术卡片 id -> (界面名称, 投资的增值税科目)；名称与 model.py 的 capex_items 一致
TECH_INFO = {
    "pv": ("屋顶光伏", "equipment"), "bess": ("储能", "equipment"), "hp": ("余热热泵", "equipment"),
    "cascade": ("梯级利用管线", "construction"), "reuse": ("再生水厂与管网", "equipment"),
    "anaerobic": ("厌氧预处理", "equipment"), "biogas_boiler": ("沼气锅炉", "equipment"),
    "steam_net": ("蒸汽管网", "construction"),
}
LOSS_CARRY_YEARS = 5
CREDIT_CARRY_YEARS = 5


def crf(rate: float, years: float) -> float:
    """资本回收系数：把一次性投资折成等额年金。"""
    if rate == 0:
        return 1.0 / years
    f = (1 + rate) ** years
    return rate * f / (f - 1)


def npv(rate: float, flows: list[float]) -> float:
    """flows[0] 发生在第 0 年。"""
    return sum(c / (1 + rate) ** t for t, c in enumerate(flows))


def irr(flows: list[float]) -> float | None:
    """内部收益率（二分法）。现金流没有先负后正，或收益率不在 −90%～1000% 时返回 None。"""
    if not (min(flows) < 0 < max(flows)):
        return None
    lo, hi = -0.9, 10.0
    f_lo, f_hi = npv(lo, flows), npv(hi, flows)
    if f_lo * f_hi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        f = npv(mid, flows)
        if f * f_lo > 0:
            lo, f_lo = mid, f
        else:
            hi = mid
    return (lo + hi) / 2


def payback(flows: list[float], rate: float = 0.0) -> float:
    """回收期（年，年内线性插值）；rate>0 为动态回收期。累计值最后一次由负转正的时点，收不回为 inf。"""
    total, at = 0.0, float("inf")
    for t, c in enumerate(flows):
        d = c / (1 + rate) ** t
        if total < 0 <= total + d:
            at = t - 1 + (-total / d)
        total += d
        if total < 0:
            at = float("inf")
    return at


# (字段, info 表 key, 参考库 id, 后备值, 参考库值 -> 模型值的系数, 单位, 名称)
FIELDS = [
    ("cit_rate", "fin_cit_rate", "cit_rate", 0.25, 0.01, "-", "企业所得税税率"),
    ("dep_years", "fin_dep_years", "tax_depreciation_years", 10, 1, "年", "税法折旧年限"),
    ("vat_elec", "fin_vat_elec", "vat_electricity", 0.13, 0.01, "-", "电价中的增值税率"),
    ("vat_gas", "fin_vat_gas", "vat_natural_gas", 0.09, 0.01, "-", "气价中的增值税率"),
    ("vat_water", "fin_vat_water", "vat_water", 0.09, 0.01, "-", "水价中的增值税率"),
    ("vat_sewage", "fin_vat_sewage", "vat_sewage_service", 0.06, 0.01, "-", "污水污泥服务增值税率"),
    ("vat_equipment", "fin_vat_equipment", "vat_equipment", 0.13, 0.01, "-", "设备增值税率"),
    ("vat_construction", "fin_vat_construction", "vat_construction", 0.09, 0.01, "-", "管网工程增值税率"),
    ("vat_emc", "fin_vat_emc", "vat_emc_rate", 0.06, 0.01, "-", "合同能源管理服务增值税率"),
    ("surcharge", "fin_vat_surcharge", "vat_surcharge", 0.12, 0.01, "-", "附加税费占增值税比例"),
    ("loan_rate", "fin_loan_rate", "loan_rate_default", 0.035, 0.01, "-", "贷款年利率"),
    ("debt_ratio", "fin_debt_ratio", "loan_debt_ratio", 0.7, 1, "-", "贷款占投资比例"),
    ("loan_years", "fin_loan_years", "loan_years", 8, 1, "年", "贷款期限（等额本金）"),
    ("degradation", "fin_saving_degradation", "saving_degradation", 0.005, 0.01, "1/年", "年节约额衰减率"),
    ("equity_hurdle", "fin_equity_hurdle", "equity_hurdle", 0.08, 0.01, "-", "资本金要求收益率"),
    ("years", "fin_years", "finance_years", 20, 1, "年", "自投测算期"),
    ("emc_years", "fin_emc_years", "emc_contract_years", 8, 1, "年", "合同能源管理期限"),
]


@dataclass
class FinanceInputs:
    mode: str = "owner"                 # owner | emc
    cit_rate: float = 0.25
    dep_years: float = 10
    vat_elec: float = 0.13
    vat_gas: float = 0.09
    vat_water: float = 0.09
    vat_sewage: float = 0.06
    vat_equipment: float = 0.13
    vat_construction: float = 0.09
    vat_emc: float = 0.06
    surcharge: float = 0.12
    loan_rate: float = 0.035
    debt_ratio: float = 0.7
    loan_years: float = 8
    degradation: float = 0.005
    equity_hurdle: float = 0.08
    years: float = 20
    emc_years: float = 8
    emc_share: float = 0.8
    discount_rate: float = 0.06
    # 政策开关，默认都不计入：要么有争议，要么要申报，要么即将到期
    one_off_deduction: bool = False     # 单价≤500 万元设备一次性扣除
    pv_holiday: bool = False            # 备案制光伏也享受三免三减半
    emc_holiday: bool = True            # 节能服务公司对目录内项目享受三免三减半
    grant_rate: float = 0.0             # 投资补助占投资比例
    interest_subsidy: float = 0.0       # 贴息（小数，0.015 = 1.5 个百分点），最多 2 年
    credit_base: float = 0.0            # 可抵免所得税的专用设备投资额（元），按 10% 抵免
    holiday_techs: tuple[str, ...] = field(default=("hp", "anaerobic", "reuse"))   # 2021 年版目录内的项目

    @classmethod
    def from_case(cls, case, **kw) -> "FinanceInputs":
        vals = {f: case.info(key, default) for f, key, _, default, *_ in FIELDS}
        vals.update(emc_share=case.info("emc_share", 0.8), discount_rate=case.info("discount_rate", 0.06))
        return cls(**{**vals, **kw})


def annual_savings(base: dict, plan: dict, inp: FinanceInputs) -> dict:
    """首年节约，按科目拆开（元/年）。om 为新增运维（正数表示多花的钱）。"""
    rates = {"电费": inp.vat_elec, "燃气费": inp.vat_gas, "水费": inp.vat_water, "污水厂运行": inp.vat_sewage}
    gross = {k: base["costs"][k] - plan["costs"][k] for k in rates}
    net = {k: v / (1 + rates[k]) for k, v in gross.items()}
    om = lambda r: r["cash_cost"] - sum(r["costs"][k] for k in rates)
    return {"gross": gross, "net": net, "om": om(plan) - om(base),
            "gross_total": sum(gross.values()), "net_total": sum(net.values())}


def _holiday_factor(t: int) -> float:
    """三免三减半：第 t 年免掉的税占比。"""
    return 1.0 if t <= 3 else 0.5 if t <= 6 else 0.0


def evaluate(case, base: dict, plan: dict, inp: FinanceInputs) -> dict:
    """base / plan 为 model.run 的结果。返回指标和逐年现金流表。"""
    capex = {k: plan["capex_by_tech"][n] - base["capex_by_tech"][n] for k, (n, _) in TECH_INFO.items()}
    total = sum(capex.values())
    if total <= 1:
        raise ValueError("这个方案没有新增投资，不需要财务测算")
    emc = inp.mode == "emc"
    N = int(round(inp.emc_years if emc else inp.years))
    sav = annual_savings(base, plan, inp)
    vat_in = sum(v * (inp.vat_equipment if TECH_INFO[k][1] == "equipment" else inp.vat_construction) for k, v in capex.items())
    grant = inp.grant_rate * total
    loan = inp.debt_ratio * (total - grant)
    n_loan = int(round(min(inp.loan_years, N)))        # 贷款不超过测算期

    # 测算期内寿命到期的设备更换（按原价，资本金支付）；剩余年限太短时也更换，偏保守
    repl = {t: 0.0 for t in range(1, N + 1)}
    for k, v in capex.items():
        life = int(round(case.tech(k, "life_yr")))
        for t in range(life, N, life):
            repl[t] += v

    # 折旧：补助形成的投资不得折旧（按不征税收入处理）。合同期短于折旧年限时，在合同期内提完
    dep = {t: 0.0 for t in range(1, N + 1)}

    def depreciate(amount: float, start: int):
        n = 1 if inp.one_off_deduction else int(round(min(inp.dep_years, N - start + 1) if emc else inp.dep_years))
        for t in range(start, min(start + n, N + 1)):
            dep[t] += amount / n
    depreciate(total - grant, 1)
    for t, v in repl.items():
        if v:
            depreciate(v, t + 1)

    # 三免三减半只给节能服务公司（自用节能不产生单独的项目所得），按目录内投资占比分摊所得
    share_h = 0.0
    if emc and inp.emc_holiday:
        techs = set(inp.holiday_techs) | ({"pv"} if inp.pv_holiday else set())
        if plan["water"] >= base["water"] or sum(plan["ledger"]["再生水 万m3"]) < 15:
            techs.discard("reuse")                      # 目录要求再生水量不低于 15 万 m3/年
        share_h = sum(capex[k] for k in techs) / total

    def taxes(profit: dict[int, float]) -> dict[int, float]:
        """所得税。自投企业假设有其他利润，亏损当年即可抵税；服务公司亏损向后结转 5 年。"""
        out, losses, credits = {}, [], [[0, 0.10 * inp.credit_base]]
        for t in range(1, N + 1):
            p = profit[t]
            if emc:
                losses = [[y, a] for y, a in losses if t - y <= LOSS_CARRY_YEARS and a > 0]
                if p < 0:
                    losses.append([t, -p])
                    p = 0.0
                for item in losses:
                    if p <= 0:
                        break
                    use = min(p, item[1])
                    p, item[1] = p - use, item[1] - use
            tax = p * inp.cit_rate * (1 - share_h * _holiday_factor(t))
            for item in credits:
                if t - item[0] <= CREDIT_CARRY_YEARS + 1 and tax > 0:
                    use = min(tax, item[1])
                    tax, item[1] = tax - use, item[1] - use
            out[t] = tax
        return out

    rows, vat_pool, balance = [], vat_in, loan
    revenue, opex, surch, vat_back, interest, principal = {}, {}, {}, {}, {}, {}
    for t in range(1, N + 1):
        k = (1 - inp.degradation) ** (t - 1)
        opex[t] = sav["om"]
        if emc:
            revenue[t] = inp.emc_share * sav["net_total"] * k
            out_vat = inp.vat_emc * revenue[t]
            vat_back[t] = min(vat_pool, out_vat)         # 收到的销项税不用上缴的部分
            surch[t] = inp.surcharge * (out_vat - vat_back[t])
        else:
            revenue[t] = sav["net_total"] * k
            lost_input = (sav["gross_total"] - sav["net_total"]) * k      # 少买能源，可抵扣的进项税也少了
            vat_back[t] = vat_pool                       # 生产企业销项税大，第一年即可抵完
            surch[t] = inp.surcharge * (lost_input - vat_back[t])
        vat_pool -= vat_back[t]
        eff = max(0.0, inp.loan_rate - (inp.interest_subsidy if t <= 2 else 0.0))
        interest[t] = balance * eff
        principal[t] = loan / n_loan if t <= n_loan else 0.0
        balance -= principal[t]

    ebit = {t: revenue[t] - opex[t] - surch[t] - dep[t] for t in range(1, N + 1)}
    tax_p = taxes(ebit)
    tax_e = taxes({t: ebit[t] - interest[t] for t in ebit})
    pre, post, equity = [-(total - grant) - vat_in], [-(total - grant) - vat_in], [-(total - grant - loan) - vat_in]
    for t in range(1, N + 1):
        op = revenue[t] - opex[t] - surch[t] + vat_back[t] - repl[t]
        pre.append(op)
        post.append(op - tax_p[t])
        equity.append(op - tax_e[t] - interest[t] - principal[t])
        rows.append({"年": t, "节约收入": revenue[t], "运维": -opex[t], "附加税费": -surch[t], "进项税抵回": vat_back[t],
                     "设备更换": -repl[t], "所得税": -tax_e[t], "利息": -interest[t], "还本": -principal[t],
                     "资本金净现金流": equity[t]})
    zero = {c: 0.0 for c in rows[0]}
    rows.insert(0, {**zero, "年": 0, "投资": -total, "投资进项税": -vat_in, "补助": grant, "贷款": loan, "资本金净现金流": equity[0]})
    flow = pd.DataFrame(rows).fillna(0.0)
    flow = flow[["年", "投资", "投资进项税", "补助", "贷款"] + [c for c in rows[1] if c not in ("年", "资本金净现金流")] + ["资本金净现金流"]]
    flow["累计"] = flow["资本金净现金流"].cumsum()
    debt_years = [t for t in range(1, N + 1) if principal[t] > 0]
    dscr = min(((post[t] + repl[t] + tax_p[t] - tax_e[t]) / (principal[t] + interest[t]) for t in debt_years), default=None)
    return {
        "mode": inp.mode, "years": N, "capex": total, "vat_in": vat_in, "grant": grant, "loan": loan, "equity": -equity[0],
        "saving_gross": sav["gross_total"], "saving_net": sav["net_total"], "om": sav["om"], "holiday_share": share_h,
        "irr_pre": irr(pre), "irr_post": irr(post), "irr_equity": irr(equity),
        "npv_post": npv(inp.discount_rate, post), "npv_equity": npv(inp.equity_hurdle, equity),
        "payback_post": payback(post), "payback_dynamic": payback(post, inp.discount_rate), "dscr_min": dscr,
        "client_saving": (1 - inp.emc_share) * sav["net_total"] if emc else sav["net_total"] - sav["om"],
        "flow": flow, "flows": {"税前": pre, "税后": post, "资本金": equity},
    }


def policy_effects(case, base: dict, plan: dict, inp: FinanceInputs) -> pd.DataFrame:
    """逐项打开或关闭政策，看税后收益率变化多少。"""
    ref = evaluate(case, base, plan, inp)
    tests = {
        "投资补助 20%（节能降碳中央预算内投资）": dict(grant_rate=0.20),
        "投资补助 15%（设备更新国债）": dict(grant_rate=0.15),
        "贷款贴息 1.5 个百分点，2 年": dict(interest_subsidy=0.015),
        "设备一次性税前扣除": dict(one_off_deduction=True),
        "高新技术企业税率 15%": dict(cit_rate=0.15),
    }
    if inp.mode == "emc":
        tests["光伏也享受三免三减半"] = dict(pv_holiday=True)
        tests["取消全部三免三减半"] = dict(emc_holiday=False)
    rows = []
    for name, kw in tests.items():
        r = evaluate(case, base, plan, replace(inp, **kw))
        diff = lambda k: None if r[k] is None or ref[k] is None else (r[k] - ref[k]) * 100
        rows.append({"政策": name, "税后收益率变化 百分点": diff("irr_post"), "资本金收益率变化 百分点": diff("irr_equity"),
                     "税后净现值变化 万元": (r["npv_post"] - ref["npv_post"]) / 1e4})
    return pd.DataFrame(rows)


def emc_breakeven(case, base: dict, plan: dict, inp: FinanceInputs, years: list[int]) -> pd.DataFrame:
    """不同合同年限下，服务方至少要分多少，资本金收益率才能达到要求。"""
    rows = []
    for y in years:
        f = lambda s: evaluate(case, base, plan, replace(inp, mode="emc", emc_years=y, emc_share=s))["npv_equity"]
        if f(1.0) < 0:
            rows.append({"合同年限": y, "服务方最低分成 %": None})
            continue
        lo, hi = 0.0, 1.0
        for _ in range(30):
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if f(mid) >= 0 else (mid, hi)
        rows.append({"合同年限": y, "服务方最低分成 %": hi * 100})
    return pd.DataFrame(rows)
