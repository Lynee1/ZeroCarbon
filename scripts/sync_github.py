"""把工作目录同步到可上传 GitHub 的副本（../park-wec-opt-github）。

- 排除：虚拟环境、运行输出、私有数据（data/private）、参考资料原文（data/sources/files）、缓存、Office 临时文件
- 删除副本中源目录已不存在的文件；被排除的目录（.git、.venv、outputs、data/private 等）一律不动
- 副本首次同步时执行 git init；不会自动 commit / push
用法：python scripts/sync_github.py
"""
from __future__ import annotations

import fnmatch
import shutil
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
DST = SRC.parent / "park-wec-opt-github"
EXCLUDE_DIRS = {".venv", "__pycache__", ".pytest_cache", "outputs", ".git", ".ipynb_checkpoints", ".streamlit_cache"}
EXCLUDE_PATHS = {"data/private", "data/sources/files", "data/results", "data/runs", "data/readings"}      # 原文有版权，只同步登记表
EXCLUDE_FILES = ["*.pyc", "~$*", "*.tmp", ".DS_Store", "secrets.toml", "start.bat"]
KEEP_RESULTS = "*.pre.pkl.gz"      # data/results 里只带预处理结果（示范案例的默认结果，含成本分摊）；“上次求解”的结果是本机使用记录，不同步


def wanted(rel: Path) -> bool:
    parts = rel.parts
    if any(p in EXCLUDE_DIRS for p in parts):
        return False
    if rel.as_posix().startswith("data/results"):
        return fnmatch.fnmatch(rel.name, KEEP_RESULTS)
    if any(rel.as_posix().startswith(x) for x in EXCLUDE_PATHS):
        return False
    return not any(fnmatch.fnmatch(rel.name, pat) for pat in EXCLUDE_FILES)


def main() -> None:
    DST.mkdir(exist_ok=True)
    src_files = {p.relative_to(SRC) for p in SRC.rglob("*") if p.is_file() and wanted(p.relative_to(SRC))}
    copied = 0
    for rel in sorted(src_files):
        s, d = SRC / rel, DST / rel
        if not d.exists() or s.stat().st_mtime > d.stat().st_mtime or s.stat().st_size != d.stat().st_size:
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, d)
            copied += 1
    removed = 0
    for p in list(DST.rglob("*")):
        rel = p.relative_to(DST)
        if not p.is_file() or not wanted(rel):      # 被排除的目录（.venv、outputs、data/private 等）属于使用者，不能动
            continue
        if rel not in src_files:
            p.unlink()
            removed += 1
    for p in sorted(DST.rglob("*"), reverse=True):   # 清掉空目录
        if p.is_dir() and wanted(p.relative_to(DST)) and not any(p.iterdir()):
            p.rmdir()
    if not (DST / ".git").exists():
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=DST, check=False)
    print(f"同步到 {DST}：复制/更新 {copied} 个文件，删除 {removed} 个文件，共 {len(src_files)} 个文件")


if __name__ == "__main__":
    sys.exit(main())
