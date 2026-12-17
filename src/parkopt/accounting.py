"""现状核算：不做优化，直接由案例数据算每家企业的能源账、水账、碳账（范围1/2）。

与模型 S0 情景（不投资）的结果应基本一致，可作交叉校验。
"""
from __future__ import annotations

import pandas as pd

from .case import Case, GJ_TO_KWH


def status_quo(case: Case) -> pd.DataFrame:
    ef_grid = case.info("ef_grid_tCO2_per_MWh")
    ef_ng = case.info("ef_ng_tCO2_per_GJ")
    ncv = case.info("ng_ncv_GJ_per_Nm3")
    rows = []
    for s in case.enterprises:
        a = lambda c: case.annual_val(s, c)
        heat_gj = a("steam_GJ") + a("lt_heat_GJ")
        fuel_gj = heat_gj / case.site_attr(s, "boiler_eff")
        intake = a("water_P_m3") + a("water_U_m3") + a("water_L_m3")
        out = case.site_attr(s, "annual_output")
        rows.append({
            "企业": s,
            "名称": case.sites.loc[case.sites["site_id"] == s, "name_zh"].iloc[0],
            "产量": out,
            "单位": case.sites.loc[case.sites["site_id"] == s, "output_unit"].iloc[0],
            "用电 MWh": a("elec_MWh"),
            "用热 GJ": heat_gj,
            "天然气 万Nm3": fuel_gj / ncv / 1e4,
            "取水 万m3": intake / 1e4,
            "排水 万m3": a("ww_m3") / 1e4,
            "COD t": a("ww_m3") * a("ww_cod_mgL") / 1e6,
            "可回收余热 GJ": a("waste_heat_GJ"),
            "范围1 tCO2": fuel_gj * ef_ng,
            "范围2 tCO2": (a("elec_MWh") - case.pv_existing_used(s)) * ef_grid,
        })
    df = pd.DataFrame(rows)
    df["合计 tCO2"] = df["范围1 tCO2"] + df["范围2 tCO2"]
    df["单位产品取水 m3"] = df["取水 万m3"] * 1e4 / df["产量"]
    df["单位产品碳排 kgCO2"] = df["合计 tCO2"] * 1000 / df["产量"]
    # 园区污水厂
    W = case.wwtp
    ww = df["排水 万m3"].sum() * 1e4
    cod_kg = df["COD t"].sum() * 1000
    wwtp_kwh = ww * case.tech("wwtp", "kWh_per_m3") + cod_kg * case.tech("wwtp", "kWh_per_kgCOD")
    row = {"企业": W, "名称": case.sites.loc[case.sites["site_id"] == W, "name_zh"].iloc[0], "用电 MWh": wwtp_kwh / 1000, "排水 万m3": ww / 1e4, "COD t": cod_kg / 1000,
           "范围1 tCO2": 0.0, "范围2 tCO2": wwtp_kwh / 1000 * ef_grid}
    row["合计 tCO2"] = row["范围2 tCO2"]
    return pd.concat([df, pd.DataFrame([row])], ignore_index=True)
