"""生成资料总表 data/sources/资料总表.xlsx：每份资料的名称、网址、DOI、本地文件和用途。

用法：python scripts/build_source_index.py     （先运行 archive_sources.py 和 trace_sources.py）
"""
from __future__ import annotations

import html
import re
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
REF, SRC = ROOT / "data" / "reference", ROOT / "data" / "sources"
OUT = SRC / "资料总表.xlsx"
DOI = re.compile(r"10\.\d{4,9}/[^\s\"'<>;,，；）)]+")
read = lambda p: pd.read_csv(p, encoding="utf-8-sig", dtype=str, keep_default_na=False)


def page_meta(name: str) -> tuple[str, str]:
    """网页存档的标题和文献 DOI（只认 citation_doi 标签，避免抓到参考文献的 DOI）。"""
    if not name.endswith(".html"):
        return "", ""
    raw = (SRC / "files" / name).read_bytes()
    s = raw.decode("gb18030" if re.search(rb"charset=[\"']?gb", raw[:4000], re.I) else "utf-8", "ignore")
    t = re.search(r"<title[^>]*>(.*?)</title>", s, re.S | re.I)
    d = re.search(r"citation_doi[\"'][^>]*content=[\"'](?:doi:|https?://doi\.org/)?(10\.[^\"']+)", s, re.I)
    return (" ".join(html.unescape(t[1]).split())[:150] if t else ""), (d[1].strip() if d else "")


def main() -> Path:
    reg, trace = read(SRC / "register.csv"), read(SRC / "trace.csv")
    extra = read(SRC / "titles.csv").set_index("source_id")
    ref = pd.concat([read(f) for f in sorted(REF.glob("*.csv")) if "url" in read(f)])
    ref["url"] = ref["url"].str.strip()
    by_url = {u: g for u, g in ref.groupby("url") if u}
    rows = []
    for x in reg.to_dict("records"):
        g, (title, doi) = by_url.get(x["url"]), page_meta(x["file"])
        doi = extra["doi"].get(x["source_id"], "") or doi
        name = extra["title"].get(x["source_id"], "") or (title if doi else "") or (g["source"].iloc[0] if g is not None else "") or title
        hit = DOI.search(x["url"]) or (DOI.search(" ".join(g["source"])) if g is not None else None)
        doi = doi or (hit[0].rstrip(".") if hit else "")
        use = "、".join(g["name_zh"].head(4)) + (f" 等 {len(g)} 项" if len(g) > 4 else "") if g is not None else extra["used_for"].get(x["source_id"], "") or "政策依据或背景资料"
        host = x["url"].split("/")[2]
        kind = ("政府和官方机构" if re.search(r"gov\.cn|gov$|ipcc|epa\.gov|95598|sgcc", host) else "国际标准组织" if re.search(r"ghgprotocol|iso\.org", host)
                else "学术文献" if doi or re.search(r"doi|doaj|eep1987", host) else "媒体、企业或其他网站")
        rows.append({"编号": x["source_id"], "资料名称": name, "来源类型": kind, "用在哪里": use, "参数条数": len(g) if g is not None else 0, "网址": x["url"], "DOI": f"https://doi.org/{doi}" if doi else "",
                     "本地文件": f"files/{x['file']}" if x["file"] else "", "存档状态": "已下载" if x["file"] else x["status"], "下载日期": x["downloaded"], "SHA-256": x["sha256"]})
    idx = pd.DataFrame(rows)
    url_of = reg.set_index("source_id")["url"]
    par = trace.assign(网址=trace["source_id"].map(url_of).fillna("")).rename(columns={
        "param_id": "参数编号", "name_zh": "参数", "value": "数值", "unit": "单位", "quality": "可信度", "source_id": "资料编号", "locator": "页码或位置", "status": "核对结果", "note": "说明"})
    par = par[["参数编号", "参数", "数值", "单位", "可信度", "核对结果", "资料编号", "页码或位置", "网址", "说明"]]
    miss = idx[idx["本地文件"] == ""][["编号", "资料名称", "网址", "DOI", "存档状态"]]
    given = read(SRC / "reference_files.csv")
    info = pd.DataFrame([
        ("资料总数", str(len(idx))), ("已下载到本地", str((idx["本地文件"] != "").sum())), ("下载不了，只有网址", str(len(miss))), ("有 DOI 的文献", str((idx["DOI"] != "").sum())),
        ("参数总数", str(len(par))), ("其中没有原文的估算值", str(par["核对结果"].str.contains("估算").sum())),
        ("本地文件在哪里", "与本表同目录的 files 文件夹，点“本地文件”列可直接打开。移动本表时要连同 files 一起移动。"),
        ("可信度", "A 官方或实测；B 可靠的二手资料；C 估算或假设"),
        ("DOI 为什么少", "大多数资料是政府文件、标准和价格公告，本来就没有 DOI。"),
        ("版权", "原文只存在本机，不会同步到 GitHub 副本。收费标准只留官方链接。")], columns=["项目", "内容"])
    with pd.ExcelWriter(OUT, engine="openpyxl") as w:
        for n, d in [("说明", info), ("资料总表", idx), ("参数出处", par), ("下载不了的", miss), ("您提供的文件", given)]:
            d.to_excel(w, sheet_name=n, index=False)
    wb = load_workbook(OUT)
    widths = {"资料名称": 60, "用在哪里": 45, "网址": 55, "DOI": 34, "本地文件": 18, "来源类型": 20, "SHA-256": 20, "存档状态": 24, "参数": 38, "参数编号": 30, "说明": 40, "内容": 90, "项目": 26, "提取到的内容": 90, "文件": 44, "对我们的用处": 50, "核对结果": 14, "页码或位置": 20}
    for ws in wb:
        ws.freeze_panes, ws.auto_filter.ref = "A2", ws.dimensions
        for c in ws[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="12324A")
            ws.column_dimensions[get_column_letter(c.column)].width = widths.get(c.value, 13)
            link = c.value in ("网址", "DOI", "本地文件")
            for cell in next(ws.iter_cols(min_col=c.column, max_col=c.column, min_row=2)):
                cell.alignment = Alignment(wrap_text=not link and c.value != "SHA-256", vertical="top")
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    cell.data_type = "s"
                if link and cell.value:
                    cell.hyperlink, cell.font = cell.value, Font(color="1F78D8", underline="single")
    wb.save(OUT)
    print(f"已生成 {OUT}：资料 {len(idx)} 份，已下载 {(idx['本地文件'] != '').sum()} 份，DOI {(idx['DOI'] != '').sum()} 个，参数 {len(par)} 条")
    print(idx[idx["资料名称"] == ""][["编号", "网址"]].to_string())
    return OUT


if __name__ == "__main__":
    main()
