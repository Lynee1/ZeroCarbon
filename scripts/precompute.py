"""预处理：把每个案例的默认结果事先算好，存到 data/results/。页面打开时直接读，不再现场求解。

用法：
  python scripts/precompute.py                    # 全部案例，已有的跳过
  python scripts/precompute.py --case campus      # 文件名含 campus 的案例
  python scripts/precompute.py --only scenarios bill
  python scripts/precompute.py --force            # 全部重算
一次只算一个任务，内存占用小；成本分摊要解 2^n-1 次，是最耗时的。
模型代码或参考数据改了以后，旧结果自动作废，需要重新运行本脚本（update_workflow.py --precompute 会做）。
"""
import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from parkopt import precompute, store  # noqa: E402


def main(argv=None) -> dict:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="", help="只算文件名含这段文字的案例")
    ap.add_argument("--only", nargs="*", help="只算这些任务")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    files = sorted((ROOT / "data" / "cases").glob("*.xlsx")) + sorted(
        p for p in (ROOT / "data" / "private").glob("*.xlsx") if not p.name.startswith("~$"))
    files = [p for p in files if a.case in p.name]
    out, t0 = {}, time.time()
    print(f"代码版本 {store.code_version()}，{len(files)} 个案例")
    for p in files:
        print(p.name)
        out[p.name] = precompute.precompute(p, only=a.only, force=a.force)
    print(f"完成，用时 {time.time() - t0:.0f} 秒")
    return out


if __name__ == "__main__":
    main()
