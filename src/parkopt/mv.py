"""测量与验证（M&V）及收益结算。

方法：IPMVP 选项 C（整厂计量）/ 选项 B（分项计量）思路，对标 GB/T 28750《节能量测量和验证技术通则》。
  1. 基期：用月度数据回归 能耗 = a + b·产量 + c·制冷度日 + d·供暖度日
  2. 报告期：把报告期的产量、度日代入基期模型 -> 调整后基线
  3. 节约量 = 调整后基线 − 报告期实测
  4. 结算 = 节约量 × 单价 × 分成比例（合同能源管理）；同时折算减排量
  5. 模型质量：CV(RMSE) 与 NMBE，参照 ASHRAE Guideline 14 月度阈值（15% / ±5%）
"""
from __future__ import annotations

import numpy as np
import pandas as pd

CVRMSE_MAX = 0.15
NMBE_MAX = 0.05


def fit_baseline(df: pd.DataFrame, y: str, xs: list[str]) -> dict:
    X = np.column_stack([np.ones(len(df))] + [df[x].to_numpy(float) for x in xs])
    Y = df[y].to_numpy(float)
    coef, *_ = np.linalg.lstsq(X, Y, rcond=None)
    pred = X @ coef
    n, p = len(Y), X.shape[1]
    resid = Y - pred
    cvrmse = np.sqrt((resid ** 2).sum() / max(n - p, 1)) / Y.mean()
    nmbe = resid.sum() / max(n - p, 1) / Y.mean()
    r2 = 1 - (resid ** 2).sum() / ((Y - Y.mean()) ** 2).sum()
    return {"coef": dict(zip(["截距"] + xs, coef)), "xs": xs, "y": y, "cvrmse": float(cvrmse),
            "nmbe": float(nmbe), "r2": float(r2), "ok": bool(cvrmse <= CVRMSE_MAX and abs(nmbe) <= NMBE_MAX)}


def predict(model: dict, df: pd.DataFrame) -> np.ndarray:
    c = model["coef"]
    return c["截距"] + sum(c[x] * df[x].to_numpy(float) for x in model["xs"])


def settle(base_df: pd.DataFrame, report_df: pd.DataFrame, y: str, xs: list[str], unit_price: float,
           share: float, ef: float) -> dict:
    """y 的单位与 unit_price、ef 对应（如 MWh、元/MWh、tCO2/MWh）。share = 节能服务方分成比例。"""
    model = fit_baseline(base_df, y, xs)
    out = report_df.copy()
    out["调整后基线"] = predict(model, report_df)
    out["节约量"] = out["调整后基线"] - out[y]
    out["节约金额 元"] = out["节约量"] * unit_price
    out["服务方分成 元"] = out["节约金额 元"] * share
    out["企业留存 元"] = out["节约金额 元"] - out["服务方分成 元"]
    out["减排量 tCO2"] = out["节约量"] * ef
    summary = {"节约量合计": out["节约量"].sum(), "节约率": out["节约量"].sum() / out["调整后基线"].sum(),
               "节约金额 万元": out["节约金额 元"].sum() / 1e4, "服务方分成 万元": out["服务方分成 元"].sum() / 1e4,
               "减排量 tCO2": out["减排量 tCO2"].sum()}
    return {"model": model, "monthly": out, "summary": summary}


def synthetic_monthly(annual_base: float, annual_post: float, output_annual: float, seed: int = 0,
                      noise: float = 0.03) -> tuple[pd.DataFrame, pd.DataFrame]:
    """演示用的**合成**月度数据（基期 12 个月 + 报告期 12 个月），真实项目用计量数据替换。

    能耗 = 固定部分 + 与产量成正比部分 + 与制冷度日相关部分 + 噪声。
    """
    rng = np.random.default_rng(seed)
    months = np.arange(1, 13)
    season = 1 + 0.15 * np.sin((months - 4) / 12 * 2 * np.pi)           # 夏季产量高
    cdd = np.clip(25 * np.sin((months - 4) / 12 * 2 * np.pi), 0, None) * 10   # 粗略制冷度日
    hdd = np.clip(-25 * np.sin((months - 4) / 12 * 2 * np.pi), 0, None) * 10

    def make(total, year, prod_growth):
        prod = output_annual / 12 * season * prod_growth * rng.normal(1, 0.02, 12)
        w = 0.25 * total / 12 + 0.65 * total * prod / prod.sum() + 0.10 * total * (cdd + 1) / (cdd + 1).sum()
        return pd.DataFrame({"年": year, "月": months, "产量": prod, "制冷度日": cdd, "供暖度日": hdd,
                             "用电 MWh": w * rng.normal(1, noise, 12)})
    base = make(annual_base, "基期", 1.0)
    post = make(annual_post * 1.05, "报告期", 1.05)   # 报告期产量增长 5%
    return base, post
