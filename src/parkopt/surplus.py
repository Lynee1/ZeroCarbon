"""余电分析：园区光伏用不完的电，存起来、卖给电网、还是分给园区里其他用户。

做法：把光伏装机固定在屋顶上限的若干倍（大于 1 表示车棚、空地或直连电站），
在每种处理方式下重新优化储能容量和逐时运行，比较年成本、电的去向和是否满足政策比例。

政策依据（都在 data/reference/zero_carbon.csv，类别 surplus_power）：
  - 单个企业自发自用、余电上网：国能发新能规〔2025〕7 号；江苏对一般工商业自用比例暂不作要求（苏发改规发〔2025〕2 号）
  - 园区内多厂共享：多用户绿电直连，发改能源〔2026〕688 号。自用占发电 ≥60%、占用电 ≥30%、上网 ≤20%，
    上网电量按市场价结算，不享受机制电价
没有计入：专线和配电设施投资；绿电直连按容量缴纳的输配电费（发改价格〔2025〕1192 号）。
所以“园区共享”的收益是上限，应理解为“专线和增加的电费最多能花多少钱”。
"""
from __future__ import annotations

from dataclasses import replace

import pandas as pd

from .model import Options, run
from .zerocarbon import params

CURTAIL, EXPORT, STORE, BOTH, SHARE = "多余的弃掉", "卖给电网", "存进储能", "先存再卖", "园区共享，再存再卖"
WAYS = [CURTAIL, EXPORT, STORE, BOTH, SHARE]


def options(way: str, scale: float, price: float, cap_export: float, base: Options | None = None) -> Options:
    b = replace(base or Options(), pv_fixed=scale, export_price=price)
    return {CURTAIL: replace(b, bess=False, export_cap=0.0), EXPORT: replace(b, bess=False), STORE: replace(b, export_cap=0.0),
            BOTH: b, SHARE: replace(b, share_pv=True, export_cap=cap_export)}[way]


def point(case, r: dict, way: str, scale: float, ref_cost: float) -> dict:
    p, f = params(), r["pv_flow"]
    gen, used = f["发电"], f["当时自用"] + f["存入储能"] + f["园区共享"]
    cap = r["capacities"]
    total = lambda t: cap.loc[cap["技术"] == t, "容量"].sum()
    self_pct, load_pct, exp_pct = (100 * used / gen, 100 * used / r["use_MWh"], 100 * f["上网"] / gen) if gen else (0, 0, 0)
    ok = self_pct >= p["direct_min_self_use"] - 1e-6 and load_pct >= p["direct_min_load_share"] - 1e-6 and exp_pct <= p["direct_max_export"] + 1e-6
    return {"光伏倍数": scale, "处理方式": way, "光伏 MWp": total("屋顶光伏") / 1000, "储能 MWh": total("储能") / 1000,
            "年成本 万元": r["cost"] / 1e4, "比不投资每年节省 万元": (ref_cost - r["cost"]) / 1e4, "总投资 万元": r["capex"] / 1e4,
            **{f"{k} MWh": v for k, v in f.items()}, "自用占发电 %": self_pct, "光伏占用电 %": load_pct, "上网占发电 %": exp_pct,
            "符合绿电直连比例": "符合" if ok else "不符合"}


def compare(case, scales=(1.0, 1.5, 2.0, 3.0), price: float | None = None, base: Options | None = None, progress=None) -> pd.DataFrame:
    """每个装机倍数 × 每种处理方式优化一次。price：余电上网电价，默认取市场价。"""
    price = case.info("price_pv_market", case.info("price_pv_export")) if price is None else price
    cap = params()["direct_max_export"] / 100
    off = replace(base or Options(), pv=False, bess=False, hp=False, cascade=False, reuse=False, anaerobic=False)
    r0 = run(case, opt=off)
    if not r0["ok"]:
        raise RuntimeError("现状没有可行解，请检查案例数据")
    rows, n = [], len(scales) * len(WAYS)
    for x in scales:
        for w in WAYS:
            if progress:
                progress(len(rows) / n, f"光伏 {x:g} 倍，{w}")
            r = run(case, opt=options(w, x, price, cap, base))
            if not r["ok"]:
                raise RuntimeError(f"光伏 {x:g} 倍、{w} 没有求出结果：{r['status']}")
            rows.append(point(case, r, w, x, r0["cost"]))
    return pd.DataFrame(rows)
