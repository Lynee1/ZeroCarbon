"""生成数字大屏：outputs/<案例>/数字大屏.html。单个文件，断网也能用，双击打开后按 F 全屏。

用法：python scripts/build_screen.py [案例.xlsx]
"""
from __future__ import annotations

import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "app")]
from parkopt import SCENARIOS, Case, run  # noqa: E402
from screen import build  # noqa: E402


def main() -> Path:
    demo = ROOT / "data" / "cases" / "demo_food_park_jiangsu.xlsx"
    path = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else demo
    case = Case.from_excel(path)
    names = list(SCENARIOS)
    base, plan = run(case, opt=SCENARIOS[names[0]]), run(case, opt=SCENARIOS[names[-1]])
    if not (base["ok"] and plan["ok"]):
        raise SystemExit("没有求出可行方案，请先检查案例数据")
    brand = tomllib.loads((ROOT / "config" / "brand.toml").read_text(encoding="utf-8"))
    title = brand.get("project_names", {}).get(path.stem, path.stem)
    out = ROOT / "outputs" / path.stem / "数字大屏.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build(case, base, plan, title, path.parent == demo.parent, brand["name"]), encoding="utf-8")
    print(f"已生成 {out}（{out.stat().st_size / 1024:.0f} KB）")
    return out


if __name__ == "__main__":
    main()
