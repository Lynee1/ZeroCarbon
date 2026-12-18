"""证据链：把“结果里的一个数”追到“它依赖的参数”，再追到“参数的原始出处”。

只做展示和核对，不参与求解，所以不进 code_version（见 store.DISPLAY_ONLY）。
链条：结果 → 运行记录（案例文件哈希、代码版本、碳价、求解时间）→ 参数（值、可信度、出处）→ 参考库（原文链接、查阅日期）。
可信度分三档，直接对应 A/B/C：已核实（A，官方文件或实测）、可信二手（B）、假设（C，模型或经验取值）。
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pandas as pd

from .case import Case
from .params import ParamStore

ROOT = Path(__file__).resolve().parents[2]
GRADE = {"A": "已核实", "B": "可信二手", "C": "假设"}
URL = re.compile(r"https?://[^\s|,;，；）)]+")
REFID = re.compile(r"\[([A-Za-z0-9_]+)\]")

# 结果指标 → 它依赖的参数（案例 info 表的 key 前缀/全名，tech 表的 参数名片段）
DRIVERS = {
    "投资额": dict(info=[], tech=["capex"]),
    "年节约（电、气、水费）": dict(info=["price_", "demand_charge", "capacity_charge", "settle_price"], tech=["cop", "rt_eff", "yield", "eff"]),
    "减碳量": dict(info=["ef_", "ng_ncv", "gwp", "mcf", "bo_"], tech=[]),
    "回收期和收益": dict(info=["discount_rate", "fin_", "emc_", "carbon_price"], tech=["life", "om_"]),
}

_store: dict = {}


def reference() -> ParamStore:
    if "ref" not in _store:
        _store["ref"] = ParamStore(ROOT / "data" / "reference")
    return _store["ref"]


def _clean(x) -> str:
    return "" if x is None or (isinstance(x, float) and pd.isna(x)) else str(x)


def ledger(case: Case) -> pd.DataFrame:
    """案例里每一个参数一行：值、单位、可信度、出处、原文链接、参考库里的查阅日期。"""
    ref = reference().table
    rows = []

    def add(sheet, key, name, val, unit, q, src, note):
        q = _clean(q).upper() or "C"
        ids = REFID.findall(_clean(src))
        link = (URL.findall(_clean(src)) or [""])[0]
        accessed = ""
        for i in ids:                                   # 出处写了 [参考库编号]：到参考库里找原文链接和查阅日期
            if i in ref.index:
                link = link or _clean(ref.at[i, "url"])
                accessed = _clean(ref.at[i, "accessed"])
                break
        rows.append({"表": sheet, "编号": key, "名称": _clean(name), "数值": val, "单位": _clean(unit), "可信度": q, "分级": GRADE.get(q, "假设"),
                     "出处": _clean(src), "原文链接": link, "查阅日期": accessed, "参考库编号": ",".join(ids), "备注": _clean(note)})

    for _, r in case.info_df.iterrows():
        add("价格与因子", r["key"], r.get("name_zh"), r["value"], r.get("unit"), r.get("quality"), r.get("source"), r.get("note"))
    for _, r in case.tech_df.iterrows():
        add("设备参数", f"{r['tech_id']}.{r['param']}", r.get("name_zh"), r["value"], r.get("unit"), r.get("quality"), r.get("source"), r.get("note"))
    for _, r in case.sites.iterrows():
        add("站点", r["site_id"], r.get("name_zh"), "", "", r.get("quality"), r.get("source"), r.get("note"))
    for _, r in case.annual.iterrows():
        add("年度用能用水", r["site_id"], r["site_id"], "", "", r.get("quality"), r.get("source"), r.get("note"))
    return pd.DataFrame(rows)


def grade_counts(df: pd.DataFrame) -> dict:
    n = max(len(df), 1)
    return {g: (int((df["分级"] == g).sum()), (df["分级"] == g).sum() / n) for g in GRADE.values()}


def dependencies(df: pd.DataFrame) -> pd.DataFrame:
    """每个核心结果依赖多少参数、其中多少是假设。"""
    out = []
    for res, d in DRIVERS.items():
        m = pd.Series(False, index=df.index)
        for k in d["info"]:
            m |= (df["表"] == "价格与因子") & df["编号"].str.startswith(k)
        for k in d["tech"]:
            m |= (df["表"] == "设备参数") & df["编号"].str.contains(k)
        s = df[m]
        weak = s[s["分级"] == "假设"]
        out.append({"结果": res, "依赖参数": len(s), "已核实": int((s["分级"] == "已核实").sum()), "可信二手": int((s["分级"] == "可信二手").sum()),
                    "假设": len(weak), "主要假设": "、".join(weak["名称"].astype(str).head(4))})
    return pd.DataFrame(out)


def pack(case_name: str, digest: str, cp, code: str, records: list[dict], df: pd.DataFrame, headline: dict | None) -> bytes:
    """证据包：一份 JSON，带案例哈希、代码版本、结果摘要、全部参数及出处，并对整份内容再算一个哈希，便于留档核对。"""
    body = {"case": case_name, "case_sha256": digest, "carbon_price": cp, "code_version": code, "runs": records,
            "headline": headline, "parameters": df.drop(columns=["分级"]).fillna("").to_dict("records")}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, default=str).encode()
    body["pack_sha256"] = hashlib.sha256(raw).hexdigest()
    return json.dumps(body, ensure_ascii=False, indent=1, default=str).encode()
