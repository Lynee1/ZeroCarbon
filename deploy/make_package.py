"""在本机运行，生成要上传到服务器的 parkopt_package.zip（不含真实企业数据、受版权保护原文、.venv）。"""
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from parkopt import store  # noqa: E402
INCLUDE = ["app", "src", "config", "scripts", ".streamlit", "deploy", "requirements.txt",
           "data/cases", "data/reference", "data/templates", "data/techcards", "data/sources"]
# 预处理结果只带示范案例的（目录名 = 案例内容哈希）；data/private 案例的结果不带
DEMO_RESULTS = {store.file_digest(p)[:16] for p in (ROOT / "data" / "cases").glob("*.xlsx")}
SKIP_PARTS = {"__pycache__", ".venv", "private", "files", ".pytest_cache"}
OUT = ROOT / "outputs" / "parkopt_package.zip"
OUT.parent.mkdir(exist_ok=True)
n = 0
with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    for item in INCLUDE:
        p = ROOT / item
        files = [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file()]
        for f in files:
            rel = f.relative_to(ROOT)
            if SKIP_PARTS & set(rel.parts) or f.suffix in {".pyc", ".tmp"}:
                continue
            if rel.parts[:2] == ("data", "results"):
                continue                                        # 另外按白名单加
            z.write(f, rel.as_posix()); n += 1
    res = ROOT / "data" / "results"
    for d in (res.iterdir() if res.exists() else []):
        if d.name in DEMO_RESULTS:
            for f in d.glob("*.pkl.gz"):
                z.write(f, f.relative_to(ROOT).as_posix()); n += 1
print(f"{n} 个文件 -> {OUT}  ({OUT.stat().st_size/1e6:.1f} MB)")
