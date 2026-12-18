"""案例数据：读写标准化案例 Excel，并把年度量按典型日曲线拆成逐时量。

案例 Excel 的工作表（每张表都有 source / quality 列，记录数据来源和可信度 A/B/C）：
  info      全局参数：电价以外的价格、排放因子、折现率、碳价等（key, value, unit）
  sites     站点：企业和园区污水厂；坐标用于算管线长度
  annual    每家企业的年度用能、用水、排水、余热
  daytypes  典型日及其每年天数
  profiles  逐时曲线：企业的形状系数；_park 的光伏出力（kW/kWp）和分时电价（元/kWh）
  tech      技术卡片参数
真实数据来了：复制示范案例 Excel，把数字换掉、把 quality 改成 A 即可。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

GJ_TO_KWH = 1e6 / 3600.0

SHEETS = {
    "info": ["key", "value", "unit", "name_zh", "source", "quality", "note"],
    "sites": ["site_id", "name_zh", "type", "industry", "product", "annual_output", "output_unit",
              "x_m", "y_m", "roof_area_m2", "boiler_eff", "source", "quality", "note"],
    "annual": ["site_id", "elec_MWh", "steam_GJ", "lt_heat_GJ", "lt_supply_T_C",
               "water_P_m3", "water_U_m3", "water_L_m3", "ww_m3", "ww_cod_mgL",
               "clean_effluent_m3", "waste_heat_GJ", "waste_heat_T_C", "source", "quality", "note"],
    "daytypes": ["day_type", "name_zh", "days"],
    "profiles": ["day_type", "hour", "site_id", "carrier", "value"],
    "tech": ["tech_id", "param", "value", "unit", "name_zh", "source", "quality", "note"],
}

# 年度列 -> (逐时曲线 carrier, 换算到每小时单位的系数)
ANNUAL_TO_HOURLY = {
    "elec_MWh": ("elec", 1000.0),          # -> kW
    "steam_GJ": ("steam", GJ_TO_KWH),       # -> kW（热）
    "lt_heat_GJ": ("lt_heat", GJ_TO_KWH),   # -> kW（热）
    "water_P_m3": ("water", 1.0),           # -> m3/h
    "water_U_m3": ("water", 1.0),
    "water_L_m3": ("water", 1.0),
    "ww_m3": ("water", 1.0),
    "clean_effluent_m3": ("water", 1.0),
    "waste_heat_GJ": ("waste_heat", GJ_TO_KWH),
}


@dataclass
class Case:
    info_df: pd.DataFrame
    sites: pd.DataFrame
    annual: pd.DataFrame
    daytypes: pd.DataFrame
    profiles: pd.DataFrame
    tech_df: pd.DataFrame
    name: str = "case"
    accounting: pd.DataFrame | None = None      # 可选：模型之外的排放源和指标，见 zerocarbon.py
    meta: dict = field(default_factory=dict)    # 可选：设施类型、城市、气候区、人数、总面积、核对用的资料总量（meta 工作表）
    _cache: dict = field(default_factory=dict, repr=False)

    # ---------- 读写 ----------
    @classmethod
    def from_excel(cls, path, name: str | None = None) -> "Case":
        """path 可以是文件路径，也可以是内存中的文件对象（此时用 name 指定名称）。"""
        xl = pd.read_excel(path, sheet_name=None)
        missing = [s for s in SHEETS if s not in xl]
        if missing:
            raise ValueError(f"案例文件缺少工作表：{missing}")
        c = cls(xl["info"], xl["sites"], xl["annual"], xl["daytypes"], xl["profiles"], xl["tech"],
                name=name or Path(path).stem, accounting=xl.get("accounting"))
        if "meta" in xl:
            c.meta = {str(k): v for k, v in zip(xl["meta"]["key"], xl["meta"]["value"]) if k == k}
        for col in ("site_id", "carrier", "day_type"):
            if col in c.profiles:
                c.profiles[col] = c.profiles[col].astype(str)
        c.daytypes["day_type"] = c.daytypes["day_type"].astype(str)
        return c

    def to_excel(self, path: str | Path) -> None:
        with pd.ExcelWriter(path, engine="openpyxl") as w:
            for sheet, df in [("info", self.info_df), ("sites", self.sites), ("annual", self.annual),
                              ("daytypes", self.daytypes), ("profiles", self.profiles), ("tech", self.tech_df)]:
                df.to_excel(w, sheet_name=sheet, index=False)
            if self.accounting is not None:
                self.accounting.to_excel(w, sheet_name="accounting", index=False)
            if self.meta:
                pd.DataFrame({"key": list(self.meta), "value": list(self.meta.values())}).to_excel(w, sheet_name="meta", index=False)

    # ---------- 访问 ----------
    def info(self, key: str, default: float | None = None) -> float:
        row = self.info_df[self.info_df["key"] == key]
        if row.empty or pd.isna(row["value"].iloc[0]):
            if default is None:
                raise KeyError(f"info 表缺少 {key}")
            return default
        return float(row["value"].iloc[0])

    def tech(self, tech_id: str, param: str, default: float | None = None) -> float:
        row = self.tech_df[(self.tech_df["tech_id"] == tech_id) & (self.tech_df["param"] == param)]
        if row.empty or pd.isna(row["value"].iloc[0]):
            if default is None:
                raise KeyError(f"tech 表缺少 {tech_id}.{param}")
            return default
        return float(row["value"].iloc[0])

    @property
    def enterprises(self) -> list[str]:
        return self.sites.loc[self.sites["type"] == "enterprise", "site_id"].astype(str).tolist()

    @property
    def wwtp(self) -> str:
        return str(self.sites.loc[self.sites["type"] == "wwtp", "site_id"].iloc[0])

    @property
    def day_types(self) -> list[str]:
        return self.daytypes["day_type"].astype(str).tolist()

    def days(self, d: str) -> float:
        return float(self.daytypes.loc[self.daytypes["day_type"] == d, "days"].iloc[0])

    @property
    def T(self) -> list[tuple[str, int]]:
        return [(d, h) for d in self.day_types for h in range(24)]

    def site_attr(self, site: str, col: str) -> float:
        return float(self.sites.loc[self.sites["site_id"].astype(str) == site, col].iloc[0])

    def annual_val(self, site: str, col: str) -> float:
        row = self.annual[self.annual["site_id"].astype(str) == site]
        if row.empty or col not in row or pd.isna(row[col].iloc[0]):
            return 0.0
        return float(row[col].iloc[0])

    def pv_existing(self, site: str) -> float:
        """已有光伏 kWp（sites 表可选列 pv_existing_kWp），不再计投资。"""
        if "pv_existing_kWp" not in self.sites:
            return 0.0
        v = pd.to_numeric(self.sites.loc[self.sites["site_id"].astype(str) == site, "pv_existing_kWp"], errors="coerce").iloc[0]
        return float(v) if v == v else 0.0

    def pv_existing_used(self, site: str) -> float:
        """已有光伏在现状下当时用掉的电，MWh/年。"""
        k, pv = self.pv_existing(site), self.park_series("pv")
        return sum(self.days(t[0]) * min(v, k * pv[t]) for t, v in self.hourly(site, "elec_MWh").items()) / 1000 if k else 0.0

    @property
    def facility_type(self) -> str:
        return str(self.meta.get("facility_type", "工厂与园区"))

    def floor_area(self) -> float:
        """建筑总面积 m²：优先 meta，其次 sites 里单位为 m² 的产量列。"""
        if "floor_area_m2" in self.meta:
            return float(self.meta["floor_area_m2"])
        s = self.sites
        return float(pd.to_numeric(s.loc[s["output_unit"].astype(str) == "m²", "annual_output"], errors="coerce").sum())

    def dist(self, a: str, b: str) -> float:
        """管线长度（m）：直线距离 × 1.3 的绕行系数，至少 50 m。"""
        xa, ya = self.site_attr(a, "x_m"), self.site_attr(a, "y_m")
        xb, yb = self.site_attr(b, "x_m"), self.site_attr(b, "y_m")
        return max(50.0, 1.3 * math.hypot(xa - xb, ya - yb))

    def _shape(self, site: str, carrier: str) -> dict:
        key = ("shape", site, carrier)
        if key not in self._cache:
            p = self.profiles[(self.profiles["site_id"] == site) & (self.profiles["carrier"] == carrier)]
            if p.empty:  # 没有曲线就用平直曲线
                self._cache[key] = {t: 1.0 for t in self.T}
            else:
                self._cache[key] = {(str(r.day_type), int(r.hour)): float(r.value) for r in p.itertuples()}
        return self._cache[key]

    def hourly(self, site: str, annual_col: str) -> dict:
        """年度量 -> 各典型日逐时量（kW 或 m3/h），保证加权求和等于年度量。"""
        carrier, factor = ANNUAL_TO_HOURLY[annual_col]
        shape = self._shape(site, carrier)
        total = sum(self.days(d) * shape.get((d, h), 0.0) for d, h in self.T)
        a = self.annual_val(site, annual_col) * factor
        if total <= 0 or a == 0:
            return {t: 0.0 for t in self.T}
        return {t: a * shape.get(t, 0.0) / total for t in self.T}

    def park_series(self, carrier: str) -> dict:
        """_park 的绝对值曲线：pv（kW/kWp）、price_elec（元/kWh）。"""
        return dict(self._shape("_park", carrier))

    # ---------- 检查 ----------
    def validate(self) -> list[str]:
        msgs = []
        for sheet, cols in SHEETS.items():
            df = getattr(self, {"info": "info_df", "tech": "tech_df"}.get(sheet, sheet))
            miss = [c for c in cols if c not in df.columns]
            if miss:
                msgs.append(f"[{sheet}] 缺少列 {miss}")
        if abs(self.daytypes["days"].sum() - 365) > 1:
            msgs.append(f"[daytypes] 天数合计 {self.daytypes['days'].sum()}，应为 365")
        for s in self.enterprises:
            intake = sum(self.annual_val(s, c) for c in ("water_P_m3", "water_U_m3", "water_L_m3"))
            ww = self.annual_val(s, "ww_m3")
            ce = self.annual_val(s, "clean_effluent_m3")
            if ww > intake * 1.001:
                msgs.append(f"[annual] {s} 排水 {ww:.0f} 大于取水 {intake:.0f}")
            if ce > ww:
                msgs.append(f"[annual] {s} 清净排水 {ce:.0f} 大于总排水 {ww:.0f}")
        for name, df in [("sites", self.sites), ("annual", self.annual), ("info", self.info_df), ("tech", self.tech_df)]:
            if "quality" in df:
                n_c = (df["quality"].astype(str).str.upper() == "C").sum()
                if n_c:
                    msgs.append(f"[{name}] 有 {n_c} 行可信度为 C（估算值），有真实数据时优先替换")
        if "_park" not in set(self.profiles["site_id"]):
            msgs.append("[profiles] 缺少 _park 的 pv / price_elec 曲线")
        return msgs

    def quality_summary(self) -> pd.DataFrame:
        rows = []
        for name, df in [("info", self.info_df), ("sites", self.sites), ("annual", self.annual), ("tech", self.tech_df)]:
            q = df.get("quality", pd.Series(dtype=str)).astype(str).str.upper().value_counts()
            rows.append({"sheet": name, "A": int(q.get("A", 0)), "B": int(q.get("B", 0)), "C": int(q.get("C", 0)),
                         "rows": len(df)})
        return pd.DataFrame(rows)
