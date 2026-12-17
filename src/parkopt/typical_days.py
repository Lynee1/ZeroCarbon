"""典型日提取：真实数据到位后，用 8760 h 的逐时数据聚类出典型日，写回案例的 daytypes / profiles。

输入：DataFrame，index 为逐时时间戳（一年），列为 "site_id|carrier"（如 "brewery|elec"），
      以及 "_park|pv"、"_park|price_elec"。
方法：每天拼成一条向量（各列先按最大值归一化），k-means 聚类，取离中心最近的真实日为典型日，
      权重 = 该簇天数。
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans


def cluster_days(hourly: pd.DataFrame, k: int = 6, seed: int = 0) -> tuple[pd.DataFrame, pd.DataFrame]:
    df = hourly.copy()
    df["date"] = df.index.date
    df["hour"] = df.index.hour
    cols = [c for c in hourly.columns]
    norm = hourly[cols] / hourly[cols].abs().max().replace(0, 1)
    norm["date"], norm["hour"] = df["date"], df["hour"]
    mat = norm.pivot_table(index="date", columns="hour", values=cols)
    mat = mat.dropna()
    km = KMeans(n_clusters=k, n_init=10, random_state=seed).fit(mat.to_numpy())
    daytypes, profiles = [], []
    for c in range(k):
        idx = np.where(km.labels_ == c)[0]
        dist = ((mat.to_numpy()[idx] - km.cluster_centers_[c]) ** 2).sum(axis=1)
        rep = mat.index[idx[dist.argmin()]]
        dt = f"D{c + 1}"
        daytypes.append({"day_type": dt, "name_zh": f"典型日{c + 1}（代表 {rep}）", "days": len(idx) * 365 / len(mat)})
        day = df[df["date"] == rep]
        for col in cols:
            site, carrier = col.split("|")
            for h, v in zip(day["hour"], day[col]):
                profiles.append({"day_type": dt, "hour": int(h), "site_id": site, "carrier": carrier, "value": float(v)})
    return pd.DataFrame(daytypes), pd.DataFrame(profiles)
