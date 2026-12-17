"""参考参数库：读取 data/reference/*.csv（带来源与可信度），供生成案例文件使用。

模型本身不直接读这里；模型只读案例 Excel（见 case.py）。这样真实数据来了，
只需改案例 Excel，不需要动参考库。
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

REF_COLUMNS = [
    "param_id", "category", "name_zh", "value", "unit", "region", "year",
    "low", "high", "source", "url", "accessed", "quality", "note",
]


class ParamStore:
    """按 param_id 取参考值。后加载的文件（如 overrides.csv）覆盖先加载的。"""

    def __init__(self, ref_dir: str | Path):
        self.ref_dir = Path(ref_dir)
        frames = []
        files = sorted(p for p in self.ref_dir.glob("*.csv") if p.name != "overrides.csv")
        override = self.ref_dir / "overrides.csv"
        if override.exists():
            files.append(override)
        for p in files:
            df = pd.read_csv(p, dtype=str, encoding="utf-8-sig")
            if "param_id" not in df.columns or "value" not in df.columns:
                continue  # 不是参数表（如 tou_periods.csv）
            df["file"] = p.name
            frames.append(df)
        if frames:
            all_df = pd.concat(frames, ignore_index=True)
            all_df["value_num"] = pd.to_numeric(all_df["value"], errors="coerce")
            self.table = all_df.drop_duplicates("param_id", keep="last").set_index("param_id")
        else:
            self.table = pd.DataFrame(columns=REF_COLUMNS + ["file", "value_num"]).set_index("param_id")
        self.used: dict[str, str] = {}

    def has(self, pid: str) -> bool:
        return pid in self.table.index and pd.notna(self.table.loc[pid, "value_num"])

    def get(self, pid: str, default: float | None = None) -> float:
        if self.has(pid):
            self.used[pid] = "ref"
            return float(self.table.loc[pid, "value_num"])
        if default is None:
            raise KeyError(f"参考库缺少参数 {pid}")
        self.used[pid] = "default"
        return float(default)

    def first(self, pids: list[str], default: float | None = None) -> tuple[float, str]:
        """按顺序取第一个存在的参数，返回 (值, 实际使用的 param_id)。"""
        for pid in pids:
            if self.has(pid):
                self.used[pid] = "ref"
                return float(self.table.loc[pid, "value_num"]), pid
        if default is None:
            raise KeyError(f"参考库缺少参数 {pids}")
        return float(default), "default"

    def source(self, pid: str) -> tuple[str, str]:
        """返回 (来源说明, 可信度 A/B/C)。"""
        if pid in self.table.index:
            r = self.table.loc[pid]
            src = str(r.get("source", "") or "")
            url = str(r.get("url", "") or "")
            if url and url != "nan":
                src = f"{src} | {url}"
            return src, str(r.get("quality", "") or "")
        return "模型假设（无参考来源）", "C"

    def search(self, text: str) -> pd.DataFrame:
        t = self.table
        mask = t.index.str.contains(text, case=False) | t["name_zh"].fillna("").str.contains(text)
        return t[mask]
