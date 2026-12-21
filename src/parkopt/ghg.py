"""温室气体盘查：范围 1、2 补实，范围 3 只核算和披露。

和优化模型的关系：这里只读优化结果，不影响求解；范围 3、其他温室气体都不进优化，也不计入国家核心指标。

范围 2 两种结果（GHG Protocol 范围 2 指南要求同时披露）：
  基于地点：外购电量 × 当地电网平均因子。案例里的 ef_grid_tCO2_per_MWh 就是这个（省级或区域平均），不看绿电凭证。
  基于市场：（外购电量 − 有凭证的绿电量）× 剩余电量因子。凭证包括绿电直供、绿电交易、绿证。
  国家零碳园区口径：（外购电量 − 有凭证的绿电量）× 0.8325，是发改环资〔2025〕910 号规定的核算值，只用于零碳园区指标。
中国目前没有官方发布的剩余电量因子（residual mix），默认用“全国平均因子（不含市场化交易的非化石电量）”代理，页面上写明。
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

REF = Path(__file__).resolve().parents[2] / "data" / "reference"
BASES = ["AR4", "AR5", "AR6"]

# 气体：键 -> (中文名, 化学式, 参考库里 GWP 编号的前缀)；参考库编号 = gwp_<前缀>_<版本小写>
GASES = {
    "ch4": ("甲烷（非化石来源，如污水、沼气）", "CH4", "ch4"), "ch4_fossil": ("甲烷（化石来源）", "CH4", "ch4_fossil"),
    "n2o": ("氧化亚氮", "N2O", "n2o"), "sf6": ("六氟化硫", "SF6", "sf6"), "nf3": ("三氟化氮", "NF3", "nf3"),
    "hfc23": ("HFC-23", "CHF3", "hfc23"), "hfc32": ("HFC-32（R-32）", "CH2F2", "hfc32"), "hfc125": ("HFC-125", "CHF2CF3", "hfc125"),
    "hfc134a": ("HFC-134a（R-134a）", "CH2FCF3", "hfc134a"), "hfc143a": ("HFC-143a", "CH3CF3", "hfc143a"),
    "hfc152a": ("HFC-152a", "CH3CHF2", "hfc152a"), "hcfc22": ("HCFC-22（R-22）", "CHClF2", "hcfc22"), "hfo1234yf": ("HFO-1234yf（R-1234yf）", "CF3CF=CH2", "hfo1234yf"),
}
# 常用混合制冷剂：组分质量比取自参考库（blend_<混合物>_<气体>），GWP 按组分加权计算
BLEND_NAMES = {"r410a": "R-410A", "r407c": "R-407C", "r404a": "R-404A"}


def _ref() -> pd.DataFrame:
    frames = []
    for f in sorted(REF.glob("*.csv")):
        d = pd.read_csv(f, encoding="utf-8-sig", dtype=str, keep_default_na=False)
        if "param_id" in d and "value" in d:
            frames.append(d)
    return pd.concat(frames).drop_duplicates("param_id", keep="last").set_index("param_id")


def gwp(gas: str, basis: str = "AR6") -> float | None:
    """100 年 GWP。混合制冷剂按组分质量加权。"""
    if gas in BLEND_NAMES:
        parts = [(gwp(g, basis), w) for g, w in blend_parts(gas).items()]
        return None if any(v is None for v, _ in parts) else sum(v * w for v, w in parts)
    pid = f"gwp_{GASES[gas][2]}_{basis.lower()}"
    t = _ref()
    if pid not in t.index:
        return None
    v = pd.to_numeric(t.at[pid, "value"], errors="coerce")
    return None if pd.isna(v) else float(v)


def blend_parts(blend: str) -> dict[str, float]:
    t = _ref()
    pre = f"blend_{blend}_"
    return {i[len(pre):]: float(t.at[i, "value"]) for i in t.index if i.startswith(pre)}


def gwp_table() -> pd.DataFrame:
    rows = []
    for k, (name, formula, _) in GASES.items():
        rows.append({"气体": name, "化学式": formula, **{b: gwp(k, b) for b in BASES}, "类型": "单一气体"})
    for k, name in BLEND_NAMES.items():
        comp = blend_parts(k)
        rows.append({"气体": name, "化学式": "混合物", **{b: gwp(k, b) for b in BASES},
                     "类型": "混合物，按组分质量比加权（" + "、".join(f"{GASES[g][0].split('（')[0]} {w:.0%}" for g, w in comp.items()) + "）"})
    return pd.DataFrame(rows)


def refrigerant_choices() -> dict[str, str]:
    """可选的气体（制冷剂、SF6、N2O 等）：键 -> 显示名。"""
    out = {k: v[0] for k, v in GASES.items() if k not in ("ch4_fossil",)}
    out.update(BLEND_NAMES)
    return out


# ---------------- 范围 2 ----------------
def residual_options(case) -> dict[str, tuple[float, str]]:
    """剩余电量因子的可选值：名称 -> (数值, 说明)。"""
    t = _ref()
    num = lambda pid: float(t.at[pid, "value"]) if pid in t.index else None
    out = {}
    v = num("ef_grid_cn_national_excl_green_2023")
    if v is not None:
        out["全国平均（不含市场化交易的非化石电量），2023"] = (v, "生态环境部公告 2025 年第 47 号；最接近“剩余电量”的公开数值，是代理值")
    out["与基于地点相同（本地电网平均）"] = (float(case.info("ef_grid_tCO2_per_MWh")), "不扣除任何已被他人购买的绿电，偏保守的另一端")
    v = num("zc_ef_grid")
    if v is not None:
        out["零碳园区口径 0.8325"] = (v, "发改环资〔2025〕910 号附件 4 的规定值")
    return out


def scope2(case, res: dict, green_mwh: float, ef_residual: float) -> dict:
    """res 为 model.run 的结果。绿电凭证电量按各企业购电量比例分配（污水厂用电算一行）。"""
    led, park = res["ledger"], res["park"]
    rows = [{"单位": str(r["企业"]), "购电 MWh": float(r["购电 MWh"])} for _, r in led.iterrows()]
    rows.append({"单位": "园区污水厂", "购电 MWh": float(park.get("污水厂用电 MWh", 0.0))})
    df = pd.DataFrame(rows)
    tot = df["购电 MWh"].sum()
    green = min(max(green_mwh, 0.0), tot)
    ef_loc, ef_zc = float(case.info("ef_grid_tCO2_per_MWh")), 0.8325
    try:
        ef_zc = float(_ref().at["zc_ef_grid", "value"])
    except KeyError:
        pass
    df["绿电凭证 MWh"] = df["购电 MWh"] * (green / tot if tot else 0.0)
    net = df["购电 MWh"] - df["绿电凭证 MWh"]
    df["基于地点 tCO2"] = df["购电 MWh"] * ef_loc
    df["基于市场 tCO2"] = net * ef_residual
    df["零碳园区口径 tCO2"] = net * ef_zc
    return {"table": df, "ef_loc": ef_loc, "ef_res": ef_residual, "ef_zc": ef_zc, "green": green,
            "loc": float(df["基于地点 tCO2"].sum()), "mkt": float(df["基于市场 tCO2"].sum()), "zc": float(df["零碳园区口径 tCO2"].sum())}


# ---------------- 其他温室气体（范围 1 中的非 CO2 部分） ----------------
def ch4_from_model(case, res: dict, basis: str) -> dict:
    """优化模型里污水和沼气的甲烷：模型用案例里的 GWP，这里按所选版本重算。"""
    gm = float(case.info("gwp_ch4", 27.0))
    t_ch4 = res["emis_ch4"] / gm if gm else 0.0
    return {"tCH4": t_ch4, "model_gwp": gm, "co2e": t_ch4 * (gwp("ch4", basis) or gm)}


N2O_FACTOR = 0.016 * 44 / 28            # 污水处理：总氮 × 0.016 × 44/28 = N2O，与核算项目表里的公式一致


def other_ghg(rows: list[dict], basis: str) -> pd.DataFrame:
    """rows：来源、气体键、数量（千克；污水 N2O 为总氮吨）。返回带 GWP 和 tCO2e 的表。"""
    out = []
    for r in rows:
        g, q = r.get("气体"), float(r.get("数量") or 0.0)
        if not g or q <= 0:
            continue
        w = gwp(g, basis)
        if r.get("来源") == "污水处理 N2O（数量填进水总氮，吨）":
            t_gas = q * N2O_FACTOR
        else:
            t_gas = q / 1000.0
        out.append({**r, "排放量 t": t_gas, "GWP": w, "tCO2e": None if w is None else t_gas * w})
    return pd.DataFrame(out, columns=["来源", "气体", "数量", "备注", "排放量 t", "GWP", "tCO2e"])


# ---------------- 范围 3 ----------------
CATEGORIES = [
    "第 1 类 采购的商品和服务", "第 2 类 资本货物", "第 3 类 燃料和能源相关活动（不含范围 1、2）", "第 4 类 上游运输和配送",
    "第 5 类 运营中产生的废弃物", "第 6 类 商务差旅", "第 7 类 员工通勤", "第 8 类 上游租赁资产",
    "第 9 类 下游运输和配送", "第 10 类 售出产品的加工", "第 11 类 售出产品的使用", "第 12 类 售出产品的废弃处理",
    "第 13 类 下游租赁资产", "第 14 类 特许经营", "第 15 类 投资"]
COLS3 = ["类别", "活动项", "活动量", "单位", "因子 kgCO2e/单位", "因子出处", "可信度"]


def factors3() -> pd.DataFrame:
    """范围 3 默认因子表（参考库 category=scope3）。"""
    t = _ref().reset_index()
    t = t[t["category"] == "scope3"].copy()
    t["value"] = pd.to_numeric(t["value"], errors="coerce")
    return t


def scope3(entries: list[dict]) -> pd.DataFrame:
    """每行：活动量 × 因子（kgCO2e/单位）→ tCO2e。缺因子或缺活动量的行标为未算。"""
    out = []
    for r in entries:
        try:
            a, f = float(r.get("活动量")), float(r.get("因子 kgCO2e/单位"))
        except (TypeError, ValueError):
            a, f = None, None
        ok = a is not None and f is not None and a == a and f == f and a >= 0 and f >= 0
        out.append({**r, "排放量 tCO2e": a * f / 1000.0 if ok else None, "状态": "已算" if ok else "缺活动量或因子"})
    return pd.DataFrame(out)


# ---------------- 全局 GWP 版本：让核算、路线图、建议都跟着切换 ----------------
def native_gwp(case) -> float:
    """优化模型求解时用的甲烷 GWP（案例里写的值）。"""
    return float(case.info("gwp_ch4", 27.0))


def apply_basis(case, basis: str):
    """返回一份把甲烷 GWP 换成所选版本的案例副本（不改原案例）。"""
    import copy
    g = gwp("ch4", basis)
    if g is None:
        return case
    c2 = copy.copy(case)
    df = case.info_df.copy()
    m = df["key"] == "gwp_ch4"
    if m.any():
        df.loc[m, "value"] = g
    else:
        df = pd.concat([df, pd.DataFrame([{"key": "gwp_ch4", "value": g}])], ignore_index=True)
    c2.info_df = df
    return c2


def rebase(res: dict, case, basis: str) -> dict:
    """把各情景结果里的甲烷碳排放按所选 GWP 重算：同样的 tCH4，只换 GWP，总排放同步调整。"""
    g0, g1 = native_gwp(case), gwp("ch4", basis)
    if not g1 or abs(g1 - g0) < 1e-9 or not g0:
        return res
    out = {}
    for k, r in res.items():
        r = dict(r)
        if r.get("ok", True) and "emis_ch4" in r:
            new = r["emis_ch4"] * g1 / g0
            r["emis"] = r["emis"] + new - r["emis_ch4"]
            r["emis_ch4"] = new
        out[k] = r
    return out
