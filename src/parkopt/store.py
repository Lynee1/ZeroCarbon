"""求解结果的磁盘库：预处理算好的结果、用户最近一次求解的结果，都存在这里。

目录：data/results/<案例内容哈希前 16 位>/<任务名>.<pre|last>.pkl.gz
  pre  = 预处理脚本算的默认结果（scripts/precompute.py）
  last = 页面上最近一次点“开始计算”的结果，覆盖上一次，直到下一次求解
结果带着“代码和参考数据版本”：模型或参数一变，旧结果自动作废，不会显示算错的旧数。
上传的数据不在这里存（见 docs/08 第 8 节）。
"""
from __future__ import annotations

import gzip
import hashlib
import os
import pickle
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "data" / "results"
_VER: dict = {}
DISPLAY_ONLY = {"audit.py", "portfolio.py", "store.py", "evidence.py", "drill.py", "response.py", "instant.py", "actions.py", "ghg.py", "advice.py", "__init__.py"}      # 只做检查和展示、不影响求解结果的模块，改了不让预算结果作废


def code_version() -> str:
    """模型代码 + 运行时真正读到的参考数据的内容哈希（按修改时间缓存，改了才重算）。

    只算运行时读的：zero_carbon.csv、accounting_items.csv、prices_costs.csv 里的绿证价格那一行。
    其他参考表（各省电价、分时段、技术参数）只在“生成案例文件”时用，案例文件本身已经带着数值，
    所以新增省份、新增案例不会让别的案例的预算结果作废。
    """
    ref = ROOT / "data" / "reference"
    files = sorted(f for f in (ROOT / "src" / "parkopt").glob("*.py") if f.name not in DISPLAY_ONLY) + [ref / "zero_carbon.csv", ref / "accounting_items.csv", ref / "prices_costs.csv"]
    sig = tuple((str(p), p.stat().st_mtime_ns) for p in files)
    if _VER.get("sig") != sig:
        h = hashlib.sha256()
        for p in files:
            h.update(p.name.encode())
            if p.name == "prices_costs.csv":
                import pandas as pd
                d = pd.read_csv(p, encoding="utf-8-sig").set_index("param_id")
                h.update(str(d.at["gec_price_2026", "value"]).encode())
            else:
                h.update(p.read_bytes().replace(b"\r\n", b"\n"))      # 换行符不算改动：Windows 和 Linux 上哈希必须一致
        _VER.update(sig=sig, ver=h.hexdigest()[:16])
    return _VER["ver"]


def file_digest(path) -> str:
    """和界面里 load_case 用的哈希一致（整个 xlsx 文件的 sha256）。"""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _path(digest: str, name: str, kind: str) -> Path:
    return DIR / digest[:16] / f"{name}.{kind}.pkl.gz"


def save(digest: str, cp, name: str, params, value, kind: str = "last", secs: float = 0.0) -> None:
    p = _path(digest, name, kind)
    p.parent.mkdir(parents=True, exist_ok=True)
    rec = dict(code=code_version(), cp=cp, params=params, value=value, at=time.strftime("%Y-%m-%d %H:%M:%S"), secs=round(secs, 1))
    tmp = p.with_suffix(".tmp")
    with gzip.open(tmp, "wb") as f:
        pickle.dump(rec, f, protocol=4)
    os.replace(tmp, p)


def load(digest: str, cp, name: str, params=None):
    """取这个案例这个任务的结果。优先“最近一次求解”，其次预处理结果。
    返回 (value, params, at, kind)；代码版本或碳价对不上就当没有。"""
    ver = code_version()
    for kind in ("last", "pre"):
        p = _path(digest, name, kind)
        if not p.exists():
            continue
        try:
            with gzip.open(p, "rb") as f:
                rec = pickle.load(f)
        except Exception:
            continue                                        # 文件损坏或被截断：当没有，下次求解会覆盖
        if rec.get("code") == ver and rec.get("cp") == cp:
            return rec["value"], rec["params"], rec["at"], kind
    return None


def records(digest: str, cp) -> list[dict]:
    """这个案例已存的全部结果的记录（任务、种类、求解时间、用时、是否仍有效），供证据链页展示。不读结果本身以外的内容。"""
    ver, out, d = code_version(), [], DIR / digest[:16]
    for p in sorted(d.glob("*.pkl.gz")) if d.exists() else []:
        name, kind = p.name[:-len(".pkl.gz")].rsplit(".", 1)
        try:
            with gzip.open(p, "rb") as f:
                rec = pickle.load(f)
        except Exception:
            out.append(dict(task=name, kind=kind, at="", secs=0, valid=False, why="文件损坏"))
            continue
        ok = rec.get("code") == ver and rec.get("cp") == cp
        out.append(dict(task=name, kind=kind, at=rec.get("at", ""), secs=rec.get("secs", 0), valid=ok,
                        why="" if ok else ("代码或参考数据已更新" if rec.get("code") != ver else "碳价不同")))
    return out


def clear(digest: str, name: str | None = None, kind: str | None = None) -> int:
    d, n = DIR / digest[:16], 0
    for p in (d.glob(f"{name or '*'}.{kind or '*'}.pkl.gz") if d.exists() else []):
        p.unlink(); n += 1
    return n
