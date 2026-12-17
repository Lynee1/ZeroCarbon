"""跑通整条链路：现状核算 → 四个情景 → Pareto → 成本分摊 → M&V，结果写到 outputs/。
用法：python scripts/run_demo.py [案例.xlsx] [--quick]（--quick 跳过 Pareto 和分摊）
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from parkopt import Case, SCENARIOS, run, status_quo  # noqa: E402
from parkopt.allocation import allocate  # noqa: E402
from parkopt.mv import settle, synthetic_monthly  # noqa: E402
from parkopt.pareto import pareto  # noqa: E402

pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 20)


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    quick = "--quick" in sys.argv
    path = Path(args[0]) if args else ROOT / "data" / "cases" / "demo_food_park_jiangsu.xlsx"
    case = Case.from_excel(path)
    out_dir = ROOT / "outputs" / case.name
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"案例：{path.name}")
    for m in case.validate():
        print("  检查：", m)

    sq = status_quo(case)
    print("\n== 现状核算 ==\n", sq.round(1).to_string(index=False))

    results = {}
    for name, o in SCENARIOS.items():
        t0 = time.time()
        r = run(case, opt=o)
        results[name] = r
        print(f"\n== {name}：{r['status']}（{time.time() - t0:.1f}s）")
        if r["ok"]:
            print({k: round(v, 1) for k, v in r["totals"].items()})
            if len(r["capacities"]):
                print(r["capacities"].round(1).to_string(index=False))
    kpi = pd.DataFrame({n: r["totals"] for n, r in results.items() if r["ok"]}).T

    with pd.ExcelWriter(out_dir / "results.xlsx") as w:
        sq.to_excel(w, sheet_name="现状核算", index=False)
        kpi.to_excel(w, sheet_name="情景对比")
        for i, (n, r) in enumerate(results.items()):
            if r["ok"]:
                r["capacities"].to_excel(w, sheet_name=f"S{i}_投资", index=False)
                r["ledger"].to_excel(w, sheet_name=f"S{i}_台账", index=False)
        if not quick:
            t0 = time.time()
            pf = pareto(case, 6)
            print("\n== Pareto（成本—碳排放）==\n", pf.round(1).to_string(index=False), f"\n（{time.time() - t0:.0f}s）")
            pf.to_excel(w, sheet_name="Pareto", index=False)
            t0 = time.time()
            al = allocate(case)
            print("\n== 成本分摊（Shapley）==\n", al["table"].round(1).to_string(index=False))
            print(f"全园区联合节约 {al['grand_saving']:.1f} 万元/年；在核心内：{al['in_core']}（{time.time() - t0:.0f}s）")
            al["table"].to_excel(w, sheet_name="成本分摊", index=False)
            al["coalitions"].to_excel(w, sheet_name="联盟成本", index=False)
        s = case.enterprises[0]
        b = results["S0 现状（不投资）"]["ledger"].set_index("企业").loc[s, "购电 MWh"]
        p = results["S3 全部（+厌氧沼气与蒸汽管网）"]["ledger"].set_index("企业").loc[s, "购电 MWh"]
        base_df, post_df = synthetic_monthly(b, p, case.site_attr(s, "annual_output"))
        mv = settle(base_df, post_df, "用电 MWh", ["产量", "制冷度日"], case.info("settle_price_elec_per_MWh"),
                    case.info("emc_share"), case.info("ef_grid_tCO2_per_MWh"))
        print(f"\n== M&V（{s}，合成数据）==  CV(RMSE)={mv['model']['cvrmse']:.1%} NMBE={mv['model']['nmbe']:.1%}")
        print({k: round(v, 2) for k, v in mv["summary"].items()})
        mv["monthly"].to_excel(w, sheet_name="MV结算_示例", index=False)
    print(f"\n结果已写入 {out_dir / 'results.xlsx'}")


if __name__ == "__main__":
    main()
