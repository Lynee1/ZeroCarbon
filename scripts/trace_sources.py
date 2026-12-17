"""逐条定位：在存档原文里找每条参数的数值，生成 data/sources/trace.csv。

status：
  原文已核对    人工看过上下文，数值与含义一致（记录在 review.csv，优先级最高）
  自动命中      程序在原文找到同样的数字，但还没有人工看过
  未找到数字    原文已存档，但没找到该数字（换算值、图片、网页动态内容等）
  原文未存档    网址下载不了
  由原文换算 / 取值有出入 / 原文无此数    人工核对后的其他结论，说明见 note
  计算得出 / 估算，无原文
用法：python scripts/trace_sources.py
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
REF, SRC = ROOT / "data" / "reference", ROOT / "data" / "sources"


def pages(path: Path) -> list[tuple[str, str]]:
    """[(位置, 文本)]，连续空白合成一个空格。"""
    sq = lambda t: re.sub(r"\s+", " ", html.unescape(t)).replace("％", "%")
    if path.suffix == ".pdf":
        import pymupdf
        with pymupdf.open(path) as d:
            return [(f"第{i}页", sq(p.get_text())) for i, p in enumerate(d, 1)]
    if path.suffix in (".xls", ".xlsx"):
        try:
            return [(f"工作表 {k}", sq(" ".join(df.astype(str).values.ravel())))
                    for k, df in pd.read_excel(path, sheet_name=None, header=None).items()]
        except Exception:
            return []
    raw = path.read_bytes()
    if path.suffix == ".doc":                        # 旧版 Word：正文是 UTF-16 文本，取出连续的可读片段
        t = " ".join(re.findall(r"[\u4e00-\u9fffA-Za-z0-9，。、（）：；%./\-\s]{4,}", raw.decode("utf-16-le", "ignore")))
        return [("Word 正文", sq(t))]
    enc = "gb18030" if re.search(rb"charset=[\"']?gb", raw[:3000], re.I) else "utf-8"
    t = re.sub(r"<(script|style)\b.*?</\1>|<[^>]+>", " ", raw.decode(enc, "replace"), flags=re.S | re.I)
    return [("网页正文", sq(t))]


def variants(v: float) -> list[str]:
    out = []
    for k in (1, 100, 1000, 10000, 0.1, 0.001, 0.0001, 10):
        x = v * k
        if abs(x) < 1e-4:
            continue
        s = f"{x:.6f}".rstrip("0").rstrip(".")
        forms = [s, f"{x:,.6f}".rstrip("0").rstrip(".")] + [f"{x:.{d}f}" for d in range(1, 5) if abs(round(x, d) - x) < 1e-9]
        out += [f for f in dict.fromkeys(forms) if len(f.replace(".", "").replace(",", "").strip("0")) >= 1]
    return list(dict.fromkeys(out))


def locate(pgs, v: float, name: str):
    grams = {name[i:i + 2] for i in range(len(name) - 1)}
    best = None
    for rank, s in enumerate(variants(v)):
        pat = re.compile(r"(?<![\d.,])" + re.escape(s) + r"(?![\d]|\.\d)")
        for loc, t in pgs:
            for m in pat.finditer(t):
                w = t[max(0, m.start() - 160):m.end() + 40].replace(" ", "")
                score = sum(g in w for g in grams) / max(1, len(grams)) - 0.03 * rank + 0.02 * len(s)
                if best is None or score > best[0]:
                    best = (score, loc, t[max(0, m.start() - 60):m.end() + 20].strip())
    return best


def main() -> None:
    reg = pd.read_csv(SRC / "register.csv", encoding="utf-8-sig", dtype=str, keep_default_na=False).set_index("url")
    rv = SRC / "review.csv"
    review = pd.read_csv(rv, encoding="utf-8-sig", dtype=str, keep_default_na=False).set_index("param_id") if rv.exists() else None
    cache, rows = {}, []
    for f in sorted(REF.glob("*.csv")):
        d = pd.read_csv(f, encoding="utf-8-sig", keep_default_na=False)
        if "param_id" not in d:
            continue
        for r in d.itertuples():
            row = dict(param_id=r.param_id, name_zh=r.name_zh, value=r.value, unit=r.unit, quality=r.quality, table=f.name,
                       source_id="", file="", locator="", excerpt="", status="", note="")
            url = str(r.url).strip()
            if not url.startswith("http"):
                row["status"] = "估算，无原文" if r.quality == "C" else "计算得出"
            else:
                s = reg.loc[url] if url in reg.index else None
                row["source_id"] = "" if s is None else s["source_id"]
                if s is None or not s["file"]:
                    row["status"] = "原文未存档"
                else:
                    row["file"] = s["file"]
                    if s["file"] not in cache:
                        cache[s["file"]] = pages(SRC / "files" / s["file"])
                    hit = locate(cache[s["file"]], float(r.value), str(r.name_zh))
                    if hit:
                        row.update(locator=hit[1], excerpt=hit[2], status="自动命中")
                    else:
                        row["status"] = "未找到数字"
            if review is not None and r.param_id in review.index:
                x = review.loc[r.param_id]
                # 人工改过位置、或确认原文没有这个数时，程序摘录的片段就不适用了
                if x["locator"] or x["status"] == "原文无此数":
                    row["excerpt"], row["locator"] = "", ""
                row.update({k: x[k] for k in ("status", "locator", "note") if k in x and x[k]})
            rows.append(row)
    out = pd.DataFrame(rows)
    out.to_csv(SRC / "trace.csv", index=False, encoding="utf-8-sig")
    print(out["status"].value_counts().to_string())


if __name__ == "__main__":
    sys.exit(main())
