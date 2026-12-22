"""界面公共部分：品牌、案例加载、带缓存的计算、图表样式。各页面只管展示。"""
from __future__ import annotations

import hashlib
import io
import sys
import time
import tomllib
from dataclasses import replace
from html import escape
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from parkopt import Case, SCENARIOS, precompute as PC, run, store as DISK  # noqa: E402
from parkopt.finance import FinanceInputs  # noqa: E402
from parkopt.sensitivity import sweep  # noqa: E402
from parkopt.portfolio import quick_stats  # noqa: E402

BRAND = tomllib.loads((ROOT / "config" / "brand.toml").read_text(encoding="utf-8"))
TEMPLATE = ROOT / "data" / "templates" / "园区数据填报模板.xlsx"
S0, S1, S2, S3 = SCENARIOS
MODES = {"owner": "模式 A：园区自主投资与运营", "emc": "模式 B：第三方投资与运营"}
SHORT = {S0: "现状", S1: "厂内节能", S2: "加水回用", S3: "全部措施"}

# 色盲友好的固定配色；颜色跟着含义走，不随筛选变化
BLUE, ORANGE, AQUA, YELLOW, MAGENTA, GREEN, VIOLET = (
    "#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#008300", "#9085e9")
INK, INK2, GRID, AXIS, MUTED = "#e8f2f9", "#9bb0c0", "#16283a", "#33495b", "#5b7184"
SURFACE, PANEL, CYAN = "#07101a", "#0d1b29", "#4cc9e8"


# ---------------- 案例 ----------------
def case_files() -> list[Path]:
    return sorted((ROOT / "data" / "cases").glob("*.xlsx")) + sorted(
        p for p in (ROOT / "data" / "private").glob("*.xlsx") if not p.name.startswith("~$"))


@st.cache_resource(max_entries=8, ttl=3600, show_spinner="读取案例…")
def _load(digest: str, _data: bytes, name: str) -> Case:
    return Case.from_excel(io.BytesIO(_data), name=name)


@st.cache_data(show_spinner="读取全部项目…", max_entries=4, ttl=3600)
def _portfolio(sig: tuple):
    out = []
    for p in case_files():
        try:
            out.append({"path": p, "stats": quick_stats(Case.from_excel(p))})
        except Exception:
            continue                                   # 打不开的文件在“数据安全与管理”页提示，这里跳过
    return out


def portfolio_rows() -> list:
    return _portfolio(tuple((str(p), p.stat().st_mtime_ns) for p in case_files()))


def open_project(path: str) -> None:
    """首页点“进入这个项目”：切换侧栏的项目选择（回调里改状态，下一次运行生效）。"""
    st.session_state["case_file"] = Path(path)
    st.session_state["_opened"] = True


@st.cache_data(show_spinner="正在求解现状和全部措施，约 20 秒…", max_entries=8, ttl=3600)
def _two(path: str, mtime: int):
    case = Case.from_excel(path)
    hit = DISK.load(DISK.file_digest(path), None, "scenarios")        # 预处理好的结果，直接用
    if hit:
        return case, hit[0][S0], hit[0][S3]
    return case, run(case, opt=SCENARIOS[S0]), run(case, opt=SCENARIOS[S3])


def two_scenarios(path: str):
    return _two(path, Path(path).stat().st_mtime_ns)


def load_case(data: bytes, name: str) -> tuple[Case, str]:
    """上传的文件只在内存里处理，不写入服务器磁盘。"""
    digest = hashlib.sha256(data).hexdigest()
    return _load(digest, data, name), digest


def ctx() -> tuple[Case, tuple]:
    """当前案例和缓存键（案例内容 + 影子碳价）。"""
    return st.session_state["_case"], st.session_state["_key"]


def is_demo() -> bool:
    return st.session_state.get("_demo", False)


def display_name(stem: str) -> str:
    return BRAND.get("project_names", {}).get(stem, stem)


def zh_names(case: Case) -> dict[str, str]:
    return dict(zip(case.sites["site_id"].astype(str), case.sites["name_zh"].astype(str)))


def rename_sites(df: pd.DataFrame, case: Case, cols=("企业", "位置", "联盟")) -> pd.DataFrame:
    """把内部编号换成中文名。"""
    df, names = df.copy(), zh_names(case)

    def sub(x: str) -> str:
        for k in sorted(names, key=len, reverse=True):
            x = x.replace(k, names[k])
        return x
    for c in cols:
        if c in df:
            df[c] = df[c].astype(str).map(sub)
    return df


# ---------------- 计算（按案例内容缓存） ----------------
@st.cache_data(show_spinner="正在求解四个投资情景，约 10–20 秒…", max_entries=16, ttl=24 * 3600)
def _scenarios(_case, key, persist):
    if persist and (hit := DISK.load(key[0], key[1], "scenarios")):      # 预处理或上次算好的，不再求解
        return hit[0]
    t = time.time()
    res = PC.scenarios(_case, key[1])
    if persist:
        DISK.save(key[0], key[1], "scenarios", (), res, "last", time.time() - t)
    return res


def persist() -> bool:
    """上传的数据不落服务器磁盘；示范案例和本机案例的结果可以存。"""
    return bool(st.session_state.get("_persist", False))


def scenarios() -> dict:
    case, key = ctx()
    raw = st.session_state.get("_case_raw", case)
    from parkopt import ghg
    res = ghg.rebase(_scenarios(raw, key, persist()), raw, st.session_state.get("_basis", "AR6"))
    bad = [SHORT[n] for n, r in res.items() if not r["ok"]]
    if bad:
        st.error(f"以下情景没有求出可行方案：{'、'.join(bad)}。请先到“数据安全与管理”页检查案例数据。")
        st.stop()
    return res


def full_options():
    return replace(SCENARIOS[S3], carbon_price=ctx()[1][1])


def compute_pareto(n: int, metric: str):
    return PC.pareto_task(ctx()[0], ctx()[1][1], n, metric)


def compute_allocation(progress):
    return PC.alloc(ctx()[0], ctx()[1][1], progress, zh_names(ctx()[0]))


def compute_tornado(pct: float, progress):
    return PC.tor(ctx()[0], ctx()[1][1], pct, progress)


def compute_sweep(factor: str, mults: list[float], progress):
    return sweep(ctx()[0], factor, mults, full_options(), progress=lambda f, t: progress(f, f"正在计算：{t}"))


def compute_surplus(scales: list[float], price: float, progress):
    return PC.surplus(ctx()[0], ctx()[1][1], scales, price, progress)


def compute_bill(shift: float, now: str, progress):
    return PC.bill(ctx()[0], ctx()[1][1], shift, now, progress)


def compute_flex(flex: float, buffer_h: float, progress):
    return PC.flex(ctx()[0], ctx()[1][1], flex, buffer_h, progress)


def compute_green(direct: float, extra: float, certs: bool, trade: float, cert: float, progress):
    return PC.green(ctx()[0], ctx()[1][1], direct, extra, certs, trade, cert, progress)


PERSIST = {"tornado", "sweep", "alloc", "pareto", "bill", "green", "surplus", "flex"}   # 这些结果存磁盘，刷新页面、换人打开都还在


def _find(name: str):
    """先看本次会话，再看磁盘库。返回 (值, 当时的参数, 算于何时) 或 None。"""
    key = ctx()[1]
    hit = st.session_state.get("_results", {}).get(name)
    if hit and hit[0][0] == key:
        return hit[1], hit[0][1], hit[2] if len(hit) > 2 else None
    if persist() and name in PERSIST and (d := DISK.load(key[0], key[1], name)):
        return d[0], d[1], d[2]
    return None


def stored(name: str, params: tuple = ()):
    """参数完全一致的结果；没有就返回 None。"""
    f = _find(name)
    return f[0] if f and f[1] == params else None


def latest(name: str, params: tuple = ()):
    """最近一次求解的结果：参数不同也照样显示，并提示“这不是按当前设置算的”。返回 (结果, 它用的参数)。"""
    f = _find(name)
    if f is None:
        return None, params
    if f[1] != params:
        st.caption(f"当前显示的是{'（' + f[2] + '）' if f[2] else ''}上次求解的结果，参数和上面的设置不同。要按现在的设置计算，请点按钮。")
    return f[0], f[1]


def store(name: str, value, params: tuple = (), secs: float = 0.0):
    now = time.strftime("%Y-%m-%d %H:%M")
    st.session_state.setdefault("_results", {})[name] = ((ctx()[1], params), value, now)
    if persist() and name in PERSIST:
        DISK.save(ctx()[1][0], ctx()[1][1], name, params, value, "last", secs)


def run_with_progress(fn, *args):
    bar_ = st.progress(0.0, text="准备求解…")
    try:
        return fn(*args, lambda f, t: bar_.progress(min(1.0, f), text=t))
    except (RuntimeError, ValueError) as e:
        st.error(f"计算没有完成：{e}")
        return None
    finally:
        bar_.empty()


def finance_inputs(mode: str) -> FinanceInputs:
    """财务条件：优先用本次会话在测算页设过的，否则取案例数据。"""
    return stored(f"fin_{mode}") or FinanceInputs.from_case(ctx()[0], mode=mode)


@st.cache_data
def finance_reference() -> pd.DataFrame:
    df = pd.read_csv(ROOT / "data" / "reference" / "finance_policy.csv", encoding="utf-8-sig")
    df["取值"] = df["value"].map("{:g}".format) + " " + df["unit"].where(df["unit"] != "-", "")
    return df.rename(columns={"name_zh": "项目", "source": "依据", "quality": "可信度", "note": "说明", "url": "原文"})[
        ["项目", "取值", "可信度", "依据", "原文", "说明"]]


def headline(res: dict) -> dict:
    """全部措施相对现状的核心指标。回收期按年现金节约算，不含影子碳价。"""
    a, b = res[S0], res[S3]
    cash = a["cash_cost"] - b["cash_cost"]
    return {
        "invest": b["capex"] / 1e4, "cash": cash / 1e4, "net": (a["cost"] - b["cost"]) / 1e4,
        "payback": b["capex"] / cash if cash > 0 else float("inf"),
        "co2": a["emis"] - b["emis"], "co2_pct": 1 - b["emis"] / a["emis"] if a["emis"] else 0.0,
        "water": (a["water"] - b["water"]) / 1e4, "water_pct": 1 - b["water"] / a["water"] if a["water"] else 0.0,
    }


# ---------------- 展示 ----------------
def style():
    """深色底上的两处装饰：页面顶部的微光，指标卡的青色细线。其余交给主题。"""
    st.html(f"""<style>
[data-testid="stAppViewContainer"]{{background:radial-gradient(70rem 34rem at 62% -12rem,#12324a 0,{SURFACE} 70%)}}
[data-testid="stHeader"]{{background:transparent}}
[data-testid="stMainBlockContainer"]{{padding-top:3.2rem}}
[data-testid="stMetric"]{{background:linear-gradient(180deg,#10263a,#0a1725);border-color:#1d3448;border-top:2px solid {CYAN}}}
[data-testid="stMetricValue"]{{font-family:Bahnschrift,"DIN Alternate","Segoe UI",sans-serif;font-variant-numeric:tabular-nums}}
</style>""")


def brand():
    """侧栏顶部的品牌：有 logo 用 logo，没有就用名称排成的字标。"""
    if BRAND.get("logo"):
        return st.logo(str(ROOT / BRAND["logo"]), size="large")
    name = escape(BRAND["name"])
    font = "font-family=\"system-ui,'Microsoft YaHei','PingFang SC',sans-serif\""
    w = 46 + 21 * len(BRAND["name"])
    st.logo(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="36" viewBox="0 0 {w} 36">'
            '<rect y="3" width="30" height="30" rx="8" fill="#1f78d8"/>'
            '<path d="M15 9c5 6 7 8.500 7 11.500a7 7 0 0 1-14 0C8 17.500 10 15 15 9z" fill="#ffffff"/>'
            f'<text x="40" y="25" {font} font-size="20" font-weight="600" fill="{INK}">{name}</text></svg>', size="large")


def metrics(items: list[dict]):
    """一排等高的指标卡。单位写进标签，数值就不会被截断。"""
    for col, kw in zip(st.columns(len(items)), items):
        if kw.pop("plain", False):
            kw.update(delta_color="off", delta_arrow="off")
        col.metric(border=True, height="stretch", **kw)


def header(title: str, sub: str):
    st.title(title)
    st.markdown(f":gray[{sub}]")
    if is_demo():
        st.caption(":material/info: 示范数据：示例园区，企业数据按行业基准推算。")


def years(x: float) -> str:
    return f"{x:.1f} 年" if x < 100 else "无法回收"


def rate(x: float | None) -> str:
    return "—" if x is None else f"{x:.1%}"


def table(df: pd.DataFrame, digits: int = 1, **kw):
    cfg = {c: st.column_config.NumberColumn(format="localized") for c in df.select_dtypes("number")}
    st.dataframe(df.round(digits), hide_index=True, width="stretch", column_config=cfg, placeholder="—", **kw)


def chart(fig: go.Figure, height: int = 340, legend: bool = True, unit: str = "", key: str | None = None, select: bool = False):
    """统一样式。unit 写在图左上角，代替旋转的纵轴标题。"""
    fig.update_layout(
        height=height, margin=dict(l=8, r=16, t=44, b=8), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family='system-ui, "Microsoft YaHei", "PingFang SC", sans-serif', size=16, color=INK2),
        showlegend=legend, legend=dict(orientation="h", y=1.02, yanchor="bottom", x=1, xanchor="right"),
        barcornerradius=4, hoverlabel=dict(bgcolor=PANEL, bordercolor=AXIS, font_color=INK), separators=".,")
    flat = any(getattr(t, "orientation", None) == "h" for t in fig.data)      # 横条图只留竖向网格，其余只留横向
    common = dict(gridcolor=GRID, linecolor=AXIS, zeroline=False, automargin=True, exponentformat="none",
                  separatethousands=True)
    fig.update_xaxes(showgrid=flat, **common)
    fig.update_yaxes(showgrid=not flat, **common)
    if unit:
        fig.add_annotation(text=unit, x=0, y=1.02, xref="paper", yref="paper", xanchor="left", yanchor="bottom",
                           showarrow=False, font=dict(color=INK2, size=14))
    return st.plotly_chart(fig, width="stretch", theme=None, config={"displayModeBar": False}, key=key, on_select="rerun" if select else "ignore", selection_mode="points")


def bar(x, y, name="", color=BLUE, horizontal=False, text=None, digits=0) -> go.Bar:
    """x 是类别，y 是数值；horizontal=True 时画横条。"""
    f = f",.{digits}f"
    hover = f"%{{y}}：%{{x:{f}}}" if horizontal else f"%{{x}}：%{{y:{f}}}"
    return go.Bar(
        x=y if horizontal else x, y=x if horizontal else y, name=name, orientation="h" if horizontal else "v",
        marker=dict(color=color, line=dict(color=SURFACE, width=2)), text=text, textposition="outside",
        textfont=dict(color=INK), cliponaxis=False, hovertemplate=f"{hover}<extra>{name}</extra>")


def park_map(case: Case, r: dict) -> go.Figure:
    """园区平面示意图：站点和方案选中的跨企业管网。"""
    names, pos = zh_names(case), {str(s.site_id): (s.x_m, s.y_m) for s in case.sites.itertuples()}
    fig, seen = go.Figure(), set()
    style = {"沼气蒸汽管网": ORANGE, "再生水管网": AQUA, "清净排水梯级利用管线": BLUE}
    caps = r["capacities"].to_dict("records")
    for c in caps:
        if c["技术"] not in style or "→" not in c["位置"]:
            continue
        a, b = c["位置"].split("→")
        a = case.wwtp if a == "污水厂" else a
        fig.add_trace(go.Scatter(x=[pos[a][0], pos[b][0]], y=[pos[a][1], pos[b][1]], mode="lines", name=c["技术"],
                                 line=dict(color=style[c["技术"]], width=3), showlegend=c["技术"] not in seen,
                                 hoverinfo="skip"))
        seen.add(c["技术"])
    ent = [s for s in pos if s != case.wwtp]
    for ids, color, label in [(ent, BLUE, "企业"), ([case.wwtp], MUTED, zh_names(case)[case.wwtp])]:
        hover = []
        for s in ids:
            own = [f"{c['技术']} {c['容量']:,.0f} {c['单位']}" for c in caps
                   if c["位置"] == s or (s == case.wwtp and c["位置"] == "污水厂")]
            hover.append(f"<b>{names[s]}</b><br>" + ("<br>".join(own) or "无新增设备"))
        fig.add_trace(go.Scatter(
            x=[pos[s][0] for s in ids], y=[pos[s][1] for s in ids], mode="markers+text", name=label,
            text=[names[s] for s in ids], textposition="top center" if label == "企业" else "bottom center", textfont=dict(color=INK, size=16),
            marker=dict(size=20, color=color, line=dict(color=SURFACE, width=2)),
            hovertext=hover, hoverinfo="text"))
    xs, ys = [p[0] for p in pos.values()], [p[1] for p in pos.values()]
    px, py = 0.15 * ((max(xs) - min(xs)) or 100), 0.2 * ((max(ys) - min(ys)) or 100)
    fig.update_xaxes(visible=False, range=[min(xs) - px, max(xs) + px])
    fig.update_yaxes(visible=False, range=[min(ys) - py, max(ys) + py])
    return fig
