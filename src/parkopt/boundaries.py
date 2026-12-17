"""三套核算边界：同一份用能数据，分别回答“园区一共排多少、运营方该披露多少、每家企业分多少”。

  园区边界    围墙内全部排放，不管谁控制
  运营方边界  运营方直接控制的算范围 1、2；租给别人用的算范围 3 第 13 类（下游租赁资产）
  企业边界    每家自己的排放，再按污水量分摊公共污水厂

依据：GHG Protocol 企业标准、范围 3 标准第 13 类、ISO 14064-1。按污水量分摊是本平台的约定，不是标准条文。
sites 表的 control 列写谁控制用能：运营方 / 租户 / 独立企业 / 未确认；没有这一列时，企业按“未确认”处理，污水厂按“运营方”。
“独立企业”自有厂房、自己用能，不是运营方的租赁资产，不能算进运营方的范围 3 第 13 类。
只含模型里的排放源（燃气、外购电、污水厂甲烷），电力用省级平均因子，合计与其他页面的碳排放相同。
"""
from __future__ import annotations

import pandas as pd

OPERATOR, TENANT, OWNER, UNKNOWN = "运营方", "租户", "独立企业", "未确认"
CONTROLS = [OPERATOR, TENANT, OWNER, UNKNOWN]


def control_map(case) -> dict[str, str]:
    out = {}
    for x in case.sites.to_dict("records"):
        c = str(x.get("control", "")).strip()
        out[str(x["site_id"])] = c if c in CONTROLS else (OPERATOR if x["type"] == "wwtp" else UNKNOWN)
    return out


def boundaries(case, r: dict) -> dict:
    ctl, ef = control_map(case), case.info("ef_grid_tCO2_per_MWh")
    names = dict(zip(case.sites["site_id"].astype(str), case.sites["name_zh"]))
    rows = [{"site_id": x["企业"], "企业": names[x["企业"]], "控制方": ctl[x["企业"]], "燃气": x["范围1燃气 tCO2"], "外购电": x["范围2 tCO2"], "甲烷": 0.0}
            for x in r["ledger"].to_dict("records")]
    w = case.wwtp
    rows.append({"site_id": w, "企业": names[w], "控制方": ctl[w], "燃气": 0.0, "外购电": r["park"]["污水厂用电 MWh"] * ef, "甲烷": r["emis_ch4"]})
    t = pd.DataFrame(rows)
    t["合计"] = t[["燃气", "外购电", "甲烷"]].sum(axis=1)
    of = lambda c, cols=("合计",): float(t.loc[t["控制方"] == c, list(cols)].sum().sum())
    op = {"范围 1（燃料和甲烷）": of(OPERATOR, ("燃气", "甲烷")), "范围 2（外购电）": of(OPERATOR, ("外购电",)), "范围 3 第 13 类（租户）": of(TENANT),
          "独立企业，不归运营方": of(OWNER), "控制权未确认": of(UNKNOWN)}
    ent = t[t["site_id"] != w].copy()
    ww = pd.Series({s: case.annual_val(s, "ww_m3") for s in ent["site_id"]})
    share = ww / ww.sum() if ww.sum() else ww * 0 + 1 / len(ww)
    ent["分摊污水厂"] = ent["site_id"].map(share) * float(t.loc[t["site_id"] == w, "合计"].iloc[0])
    ent["自己的排放"] = ent["合计"]
    ent["分摊后"] = ent["自己的排放"] + ent["分摊污水厂"]
    total = float(t["合计"].sum())
    return {"table": t, "total": total, "operator": op, "enterprise": ent[["企业", "控制方", "自己的排放", "分摊污水厂", "分摊后"]].reset_index(drop=True),
            "gap_operator": sum(op.values()) - total, "gap_enterprise": float(ent["分摊后"].sum()) - total, "gap_model": total - r["emis"]}
