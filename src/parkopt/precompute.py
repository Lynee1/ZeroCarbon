"""重计算任务：界面和预处理脚本共用同一份，默认参数也只在这里定义一次。

界面点“开始计算”时算的，和预处理脚本事先算好的，是同一个函数、同一组默认参数；
所以页面一打开，默认结果就已经在磁盘库里，不用现场求解。
"""
from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path

from . import store
from .allocation import allocate
from .case import Case
from .model import SCENARIOS, run
from .pareto import pareto
from .power import cert_price, flex_compare, green_mix, optimize_bill
from .sensitivity import tornado
from .surplus import compare
from .zerocarbon import params as zc_params

S3 = list(SCENARIOS)[-1]


def full_options(cp):
    return replace(SCENARIOS[S3], carbon_price=cp)


# ---- 各任务的计算函数（界面和预处理共用） ----
def scenarios(case, cp, progress=None) -> dict:
    return {n: run(case, opt=replace(o, carbon_price=cp)) for n, o in SCENARIOS.items()}


def alloc(case, cp, progress=None, names=None):
    names = names or {}
    cb = None if progress is None else (lambda f, S: progress(f, "正在计算：" + "、".join(names.get(s, s) for s in S)))
    return allocate(case, full_options(cp), progress=cb)


def tor(case, cp, pct=0.3, progress=None):
    cb = None if progress is None else (lambda f, t: progress(f, f"正在计算：{t}"))
    return {**tornado(case, full_options(cp), pct, progress=cb), "pct": pct}


def pareto_task(case, cp, n=6, metric="emissions"):
    return pareto(case, n, base=full_options(cp), metric=metric)


def bill(case, cp, shift=0.1, now="demand", progress=None):
    return optimize_bill(case, shift, now, full_options(cp), progress)


def green(case, cp, direct, extra, certs, trade, cert, progress=None):
    return green_mix(case, direct=direct, pv_extra=extra, certs=certs, trade=trade, cert=cert, base=full_options(cp), progress=progress)


def surplus(case, cp, scales, price, progress=None):
    return compare(case, list(scales), price, full_options(cp), progress)


def flex(case, cp, ev_flex, buffer_h, progress=None):
    return flex_compare(case, ev_flex, buffer_h, full_options(cp), progress)


# ---- 默认参数（页面控件的初始值取自这里） ----
def has_flex(case) -> bool:
    return "flex" in case.sites and case.sites["flex"].astype(str).isin(["ev", "cold"]).any()


def defaults(case) -> dict:
    p = zc_params()
    return {
        "alloc": (), "tornado": (),
        "pareto": ("emissions", 6),
        "bill": (0.1, "demand"),
        "green": (0.5, 0.5, True, float(case.info("green_premium_per_MWh", p["green_power_premium_jiangsu"])), float(cert_price())),
        "surplus": ((1.0, 1.5, 2.0, 3.0), round(case.info("price_pv_market", case.info("price_pv_export")), 3)),
        "flex": (0.6, 2.0),
    }


def jobs(case, cp) -> dict:
    """任务名 -> (默认参数, 无参数调用函数)。企业超过 8 家不算成本分摊；没有充电站冷库不算 flex。"""
    d = defaults(case)
    j = {
        "scenarios": ((), lambda: scenarios(case, cp)),
        "tornado": (d["tornado"], lambda: tor(case, cp)),
        "pareto": (d["pareto"], lambda: pareto_task(case, cp, d["pareto"][1], d["pareto"][0])),
        "bill": (d["bill"], lambda: bill(case, cp, *d["bill"])),
        "green": (d["green"], lambda: green(case, cp, *d["green"])),
        "surplus": (d["surplus"], lambda: surplus(case, cp, *d["surplus"])),
    }
    if len(case.enterprises) <= 8:
        j["alloc"] = (d["alloc"], lambda: alloc(case, cp))
    if has_flex(case):
        j["flex"] = (d["flex"], lambda: flex(case, cp, *d["flex"]))
    return j


def precompute(path, cp=None, only=None, force=False, log=print) -> dict:
    """给一个案例文件算好全部默认结果，存进磁盘库。已有且版本对得上的跳过（force 则重算）。"""
    path = Path(path)
    case, digest = Case.from_excel(path), store.file_digest(path)
    done = {}
    for name, (params, fn) in jobs(case, cp).items():
        if only and name not in only:
            continue
        if not force and (hit := store.load(digest, cp, name)) and hit[3] == "pre":
            log(f"  {name}: 已有，跳过"); continue
        t = time.time()
        value = fn()
        store.save(digest, cp, name, params, value, "pre", time.time() - t)
        done[name] = round(time.time() - t, 1)
        log(f"  {name}: {done[name]} 秒")
    return done
