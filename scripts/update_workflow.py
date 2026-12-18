"""每次更新平台后运行：检查数据和机理 → 存档这次用到的全部数据和参考文件 → 对比上一次存档。

用法：python scripts/update_workflow.py "这次改了什么" [--precompute] [--test] [--sync] [--force]
  --precompute  检查通过后，重新预算全部案例的默认结果（模型或参考数据变了，旧结果会自动作废）
  --test   再跑一遍完整测试（约 10–25 分钟）
  --sync   存档成功后同步 GitHub 副本
  --force  检查有“不通过”项时仍然存档（存档里会标明）

存档在 data/snapshots/<时间>_<说明>/ ：
  manifest.json   时间、软件版本、代码和数据文件的校验码
  code.zip        当时的代码（src、app、scripts、tests、config）
  cases/          用到的案例文件原样复制
  reference/      参考库全部表格
  sources/        资料登记、逐条核对、溯源、修改记录
  used_params.csv 案例里引用的每个参数：数值、单位、可信度、出处、原文编号
  sources_used.csv 这些参数依赖的原文：编号、网址、校验码、本机文件是否还在、校验码是否一致
  audit.md        检查报告
  results.json    各案例的关键结果
  CHANGES.md      和上一次存档相比，哪些代码、数据、结果变了
原文（data/sources/files）有版权，不复制进存档，只记录校验码；它们本身只增不改。
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from importlib import metadata
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src")]
from parkopt.audit import FAIL, WARN, audit_case, render  # noqa: E402

SNAP = ROOT / "data" / "snapshots"
CODE_DIRS = ["src", "app", "scripts", "tests", "config"]


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def code_files() -> list[Path]:
    out = []
    for d in CODE_DIRS:
        out += [p for p in (ROOT / d).rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix in {".py", ".html", ".toml", ".md", ".css"}]
    return sorted(out)


def run(cmd: list[str]) -> None:
    r = subprocess.run([sys.executable, *cmd], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise SystemExit(f"{' '.join(cmd)} 失败：\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")


def used_params(cases: list[Path]) -> tuple[pd.DataFrame, pd.DataFrame]:
    ref = pd.concat([pd.read_csv(p, dtype=str, encoding="utf-8-sig", keep_default_na=False) for p in sorted((ROOT / "data" / "reference").glob("*.csv"))
                     if "param_id" in pd.read_csv(p, nrows=0, encoding="utf-8-sig").columns]).drop_duplicates("param_id", keep="last").set_index("param_id")
    trace = pd.read_csv(ROOT / "data" / "sources" / "trace.csv", dtype=str, encoding="utf-8-sig", keep_default_na=False).set_index("param_id")
    reg = pd.read_csv(ROOT / "data" / "sources" / "register.csv", dtype=str, encoding="utf-8-sig", keep_default_na=False).set_index("source_id")
    rows, srcs = [], {}
    for p in cases:
        xl = pd.read_excel(p, sheet_name=None)
        ids = {}
        for name, df in xl.items():
            for col in ("source", "note"):
                if col in df:
                    for t in df[col].map(lambda v: "" if v != v else str(v)):
                        for i in re.findall(r"\[([A-Za-z0-9_]+)\]", t):
                            ids.setdefault(i, name)
        for i, sheet in sorted(ids.items()):
            if i in ref.index:
                r = ref.loc[i]
                t = trace.loc[i] if i in trace.index else None
                rows.append({"案例": p.stem, "表": sheet, "param_id": i, "名称": r["name_zh"], "数值": r["value"], "单位": r["unit"], "可信度": r["quality"], "出处": r["source"], "网址": r["url"],
                             "核对状态": "" if t is None else t["status"], "原文编号": "" if t is None else t["source_id"]})
                if t is not None and t["source_id"]:
                    srcs[t["source_id"]] = reg.loc[t["source_id"]] if t["source_id"] in reg.index else None
    zc = pd.read_csv(ROOT / "data" / "reference" / "zero_carbon.csv", dtype=str, encoding="utf-8-sig", keep_default_na=False)
    for _, r in zc.iterrows():           # 核算代码直接读取的参数，每个案例都会用到
        t = trace.loc[r["param_id"]] if r["param_id"] in trace.index else None
        rows.append({"案例": "（代码直接读取）", "表": "zero_carbon.csv", "param_id": r["param_id"], "名称": r["name_zh"], "数值": r["value"], "单位": r["unit"], "可信度": r["quality"], "出处": r["source"],
                     "网址": r["url"], "核对状态": "" if t is None else t["status"], "原文编号": "" if t is None else t["source_id"]})
        if t is not None and t["source_id"]:
            srcs[t["source_id"]] = reg.loc[t["source_id"]] if t["source_id"] in reg.index else None
    s = []
    for sid, r in sorted(srcs.items()):
        if r is None:
            s.append({"原文编号": sid, "网址": "", "校验码": "", "本机文件在": "否", "校验码一致": ""})
            continue
        if not r["file"]:
            s.append({"原文编号": sid, "网址": r["url"], "校验码": "", "本机文件在": "无（只登记了网址）", "校验码一致": ""})
            continue
        f = ROOT / "data" / "sources" / "files" / r["file"]
        s.append({"原文编号": sid, "网址": r["url"], "校验码": r["sha256"], "本机文件在": "是" if f.exists() else "否", "校验码一致": "" if not f.exists() else ("是" if sha(f) == r["sha256"] else "否")})
    return pd.DataFrame(rows).drop_duplicates(["案例", "param_id"]), pd.DataFrame(s)


def compare(prev: Path | None, man: dict, results: dict) -> str:
    if prev is None:
        return "# 与上次存档的差别\n\n这是第一次存档。\n"
    pm = json.loads((prev / "manifest.json").read_text(encoding="utf-8"))
    out = [f"# 与上次存档（{prev.name}）的差别", ""]
    for key, title in (("code", "代码"), ("cases", "案例"), ("reference", "参考库"), ("sources", "资料登记")):
        a, b = pm["files"].get(key, {}), man["files"][key]
        new, gone, chg = sorted(set(b) - set(a)), sorted(set(a) - set(b)), sorted(k for k in set(a) & set(b) if a[k] != b[k])
        out += [f"## {title}", f"新增 {len(new)}，删除 {len(gone)}，修改 {len(chg)}", ""]
        out += [f"- 新增：{k}" for k in new[:40]] + [f"- 删除：{k}" for k in gone[:40]] + [f"- 修改：{k}" for k in chg[:40]]
        out.append("")
    pr = json.loads((prev / "results.json").read_text(encoding="utf-8"))
    out += ["## 结果变化", "", "| 案例 | 指标 | 上次 | 这次 | 变化 |", "|---|---|---|---|---|"]
    for c, r in results.items():
        for k, v in r.items():
            o = pr.get(c, {}).get(k)
            if o is None or abs(v - o) > 1e-9 * max(1.0, abs(o)):
                out.append(f"| {c} | {k} | {'—' if o is None else f'{o:,.1f}'} | {v:,.1f} | {'' if o is None else f'{(v - o) / o:+.2%}' if o else ''} |")
    return "\n".join(out) + "\n"


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    label = args[0] if args else "更新"
    print("1/5 刷新溯源登记和资料总表…")
    run(["scripts/trace_sources.py"])
    run(["scripts/build_source_index.py"])
    print("2/5 检查数据和机理（每个案例求解两次，约 1 分钟）…")
    cases = sorted((ROOT / "data" / "cases").glob("*.xlsx"))
    reports = [audit_case(p) for p in cases]
    text = render(reports)
    (ROOT / "outputs" / "audit").mkdir(parents=True, exist_ok=True)
    (ROOT / "outputs" / "audit" / "audit.md").write_text(text, encoding="utf-8")
    fails = sum(r["结果"] == FAIL for rp in reports for r in rp["rows"])
    warns = sum(r["结果"] == WARN for rp in reports for r in rp["rows"])
    print(f"   不通过 {fails} 项，提醒 {warns} 项，报告：outputs/audit/audit.md")
    if fails and "--force" not in flags:
        print("有不通过的项，先修；确实要存档请加 --force。")
        return 1
    if "--precompute" in flags:
        print("   预处理：重算各案例默认结果（已有且版本一致的会跳过）…")
        if subprocess.run([sys.executable, "scripts/precompute.py"], cwd=ROOT).returncode:
            return 1
    print("3/5 存档…")
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", label)[:30]
    dst = SNAP / f"{ts}_{slug}"
    for d in ("cases", "reference", "sources"):
        (dst / d).mkdir(parents=True)
    ref_files = sorted((ROOT / "data" / "reference").glob("*"))
    src_files = [ROOT / "data" / "sources" / n for n in ("register.csv", "review.csv", "trace.csv", "changelog.csv", "titles.csv", "reference_files.csv", "extra_urls.txt", "资料总表.xlsx")]
    for p in cases:
        shutil.copy2(p, dst / "cases" / p.name)
    for p in ref_files:
        shutil.copy2(p, dst / "reference" / p.name)
    for p in src_files:
        if p.exists():
            shutil.copy2(p, dst / "sources" / p.name)
    with zipfile.ZipFile(dst / "code.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for p in code_files():
            z.write(p, p.relative_to(ROOT))
    up, su = used_params(cases)
    up.to_csv(dst / "used_params.csv", index=False, encoding="utf-8-sig")
    su.to_csv(dst / "sources_used.csv", index=False, encoding="utf-8-sig")
    bad = su[(su["本机文件在"] == "否") | (su["校验码一致"] == "否")] if len(su) else su
    results = {rp["案例"]: rp["结果"] for rp in reports}
    (dst / "audit.md").write_text(text, encoding="utf-8")
    (dst / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    vers = {}
    for k in ("pandas", "numpy", "pyomo", "highspy", "streamlit", "plotly", "openpyxl"):
        try:
            vers[k] = metadata.version(k)
        except metadata.PackageNotFoundError:
            pass
    from parkopt import store as _st                                   # 记下这次存档对应的结果库版本
    man = {"results_code_version": _st.code_version(), "label": label, "time": datetime.now().isoformat(timespec="seconds"), "python": sys.version.split()[0], "packages": vers,
           "audit": {"不通过": int(fails), "提醒": int(warns)}, "strict": not fails,
           "sources_missing_or_changed": bad["原文编号"].tolist() if len(bad) else [],
           "files": {"code": {str(p.relative_to(ROOT)): sha(p) for p in code_files()}, "cases": {p.name: sha(p) for p in cases},
                     "reference": {p.name: sha(p) for p in ref_files}, "sources": {p.name: sha(p) for p in src_files if p.exists()}}}
    prev = sorted(p for p in SNAP.iterdir() if p.is_dir() and p != dst and (p / "manifest.json").exists())
    (dst / "CHANGES.md").write_text(compare(prev[-1] if prev else None, man, results), encoding="utf-8")
    (dst / "manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"   存档：{dst.relative_to(ROOT)}；用到参数 {len(up)} 个，原文 {len(su)} 份" + (f"，其中 {len(bad)} 份本机缺失或校验码变了" if len(bad) else ""))
    if "--test" in flags:
        print("4/5 完整测试…")
        r = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ROOT)
        if r.returncode:
            print("测试未通过，不同步。")
            return 1
    if "--sync" in flags:
        print("5/5 同步 GitHub 副本…")
        run(["scripts/sync_github.py"])
    print("完成。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
