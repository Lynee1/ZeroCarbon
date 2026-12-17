"""原文存档：把参考库里每个网址的原文下载到 data/sources/files/，登记到 data/sources/register.csv。

登记内容：来源编号、网址、文件名、SHA-256 校验码、大小、类型、下载日期、状态。
原文只存本地，不同步到 GitHub 副本；登记表会同步。
用法：python scripts/archive_sources.py            下载还没有存档的网址
      python scripts/archive_sources.py --check    用校验码检查存档文件是否被改过或丢失
"""
from __future__ import annotations

import hashlib
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
REF, OUT = ROOT / "data" / "reference", ROOT / "data" / "sources"
FILES, REG = OUT / "files", OUT / "register.csv"
COLS = ["source_id", "url", "file", "sha256", "bytes", "type", "downloaded", "status"]
UA = "Mozilla/5.0 (compatible; reference-archiver)"
EXTRA = OUT / "extra_urls.txt"          # 参考库之外也要存档的原文，每行一个网址


def urls() -> list[str]:
    out = []
    for f in sorted(REF.glob("*.csv")):
        d = pd.read_csv(f, encoding="utf-8-sig", dtype=str)
        if "url" in d:
            out += [u.strip() for u in d["url"].dropna() if u.startswith("http")]
    if EXTRA.exists():
        out += [x.strip() for x in EXTRA.read_text(encoding="utf-8").splitlines() if x.startswith("http")]
    return list(dict.fromkeys(out))


def kind(data: bytes, ctype: str) -> str:
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:2] == b"PK":
        return "xlsx" if b"xl/" in data[:4000] or "sheet" in ctype else "zip"
    if data[:4] == b"\xd0\xcf\x11\xe0":
        return "doc" if "WordDocument".encode("utf-16-le") in data else "xls"
    return "json" if "json" in ctype else "html"


def fetch(sid: str, url: str) -> dict:
    row = {"source_id": sid, "url": url, "file": "", "sha256": "", "bytes": 0, "type": "", "downloaded": date.today().isoformat()}
    try:
        req = urllib.request.Request(urllib.parse.quote(url, safe="%/:=&?~#+!$,;'@()*[]"), headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            data, ctype = r.read(80_000_000), r.headers.get("Content-Type", "")
    except Exception as e:
        return {**row, "status": f"下载失败：{type(e).__name__} {e}"[:150]}
    if b"There was a problem providing the content" in data or (len(data) < 5000 and b"Redirecting" in data):      # 出版商的拦截页，不是原文
        return {**row, "status": "下载失败：网站返回拦截页"}
    ext = kind(data, ctype)
    name = f"{sid}.{ext}"
    (FILES / name).write_bytes(data)
    return {**row, "file": name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "type": ext, "status": "已存档"}


def load() -> pd.DataFrame:
    return pd.read_csv(REG, encoding="utf-8-sig", dtype=str, keep_default_na=False) if REG.exists() else pd.DataFrame(columns=COLS)


def check() -> int:
    bad = 0
    for r in load().itertuples():
        if r.file:
            p = FILES / r.file
            state = "丢失" if not p.exists() else "" if hashlib.sha256(p.read_bytes()).hexdigest() == r.sha256 else "内容已改变"
            if state:
                bad += 1
                print(r.source_id, r.file, state)
    print("全部一致" if not bad else f"{bad} 个文件有问题")
    return bad


def main() -> int:
    if "--check" in sys.argv:
        return check()
    FILES.mkdir(parents=True, exist_ok=True)
    reg = load()
    ids = dict(zip(reg["url"], reg["source_id"]))
    done = set(reg.loc[reg["file"] != "", "url"])
    n = max([int(x[1:]) for x in ids.values()], default=0)
    todo = []
    for u in urls():
        if u not in ids:
            n += 1
            ids[u] = f"S{n:03d}"
        if u not in done:
            todo.append((ids[u], u))
    with ThreadPoolExecutor(6) as ex:
        new = pd.DataFrame(list(ex.map(lambda a: fetch(*a), todo)), columns=COLS)
    reg = pd.concat([reg[~reg["url"].isin(new["url"])], new]).sort_values("source_id")
    reg.to_csv(REG, index=False, encoding="utf-8-sig")
    miss = reg[reg["file"] == ""]
    miss[["source_id", "url", "downloaded", "status"]].to_csv(OUT / "未能存档.csv", index=False, encoding="utf-8-sig")
    print(f"新下载 {(new['file'] != '').sum()} 个，失败 {(new['file'] == '').sum()} 个")
    print(new.loc[new["file"] == "", ["source_id", "url", "status"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
