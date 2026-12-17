"""生成 Word 报告。数字全部来自当次计算结果。"""
from __future__ import annotations

import io
from datetime import date

import pandas as pd
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

import ui
from parkopt.finance import evaluate


def _font(style, size: float, color: str | None = None):
    style.font.name = "Microsoft YaHei"
    fonts = style.element.get_or_add_rPr().get_or_add_rFonts()
    for k in list(fonts.attrib):          # 去掉主题字体，否则中文会回退到默认字体
        if k.endswith("Theme"):
            del fonts.attrib[k]
    fonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    style.font.size = Pt(size)
    if color:
        style.font.color.rgb = RGBColor.from_string(color)


def _table(doc, df: pd.DataFrame, digits: int = 1):
    t = doc.add_table(rows=1, cols=len(df.columns), style="Light Grid Accent 1")
    for cell, c in zip(t.rows[0].cells, df.columns):
        cell.text = str(c)
    numeric = [pd.api.types.is_numeric_dtype(df[c]) for c in df.columns]
    for row in df.itertuples(index=False):
        for cell, v, num in zip(t.add_row().cells, row, numeric):
            cell.text = "—" if pd.isna(v) else f"{v:,.{digits}f}" if num else str(v)
            if num:
                cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
    for r in t.rows:
        for cell in r.cells:
            for run in cell.paragraphs[0].runs:
                run.font.size = Pt(9)
    doc.add_paragraph()


def build_report(case, res, h, tornado, alloc, demo: bool, finance=()) -> bytes:
    doc = Document()
    _font(doc.styles["Normal"], 10.5)
    for k, size in [("Title", 24), ("Heading 1", 15), ("Heading 2", 12)]:
        _font(doc.styles[k], size, "1B64BE")
    base, best = res[ui.S0], res[ui.S3]
    numerals = iter("一二三四五六七八九十")

    def section(title: str):
        doc.add_heading(f"{next(numerals)}、{title}", 1)

    doc.add_heading("园区水能碳优化方案报告", 0)
    doc.add_paragraph("　".join(x for x in [ui.display_name(case.name), ui.BRAND.get("company", ""), date.today().isoformat()] if x))
    if demo:
        doc.add_paragraph().add_run("示范数据：园区是虚构的，企业数据按行业基准推算，结果不代表任何真实企业。").bold = True

    section("结论")
    if h["net"] > 0 and h["invest"] >= 1:
        doc.add_paragraph(
            f"推荐方案总投资 {h['invest']:,.0f} 万元，每年减少现金支出 {h['cash']:,.0f} 万元，"
            f"静态回收期约 {ui.years(h['payback'])}。碳排放每年减少 {h['co2']:,.0f} 吨（{h['co2_pct']:.1%}），"
            f"新鲜水每年减少 {h['water']:,.1f} 万立方米（{h['water_pct']:.1%}）。")
    else:
        doc.add_paragraph("按当前数据，没有找到比现状更省钱的投资方案。")

    section("情景对比")
    _table(doc, pd.DataFrame([{"情景": ui.SHORT[n], "总投资 万元": r["capex"] / 1e4, "年化总成本 万元": r["cost"] / 1e4,
                               "碳排放 t/年": r["emis"], "新鲜水 万m³/年": r["water"] / 1e4} for n, r in res.items()]))
    section("推荐投资")
    inv = pd.Series(best["capex_by_tech"]).div(1e4)
    inv = inv[inv > 0.1].sort_values(ascending=False)
    if len(inv):
        _table(doc, pd.DataFrame({"设备": inv.index, "投资 万元": inv.values}))
        doc.add_heading("设备清单", 2)
        _table(doc, ui.rename_sites(best["capacities"], case), 0)
    section("年度支出")
    _table(doc, pd.DataFrame([{"项目": k, "现状 万元": base["costs"][k] / 1e4, "推荐方案 万元": best["costs"][k] / 1e4}
                              for k in base["costs"]]))
    section("分企业台账（推荐方案）")
    led = ui.rename_sites(best["ledger"], case)
    _table(doc, led[["企业", "购电 MWh", "光伏自用 MWh", "天然气 万Nm3", "自来水 万m3", "梯级来水 万m3"]])

    if finance and best["capex"] > 1:
        section("投资收益测算（税后）")
        rows = {}
        for inp in finance:
            r = evaluate(case, base, best, inp)
            yr = lambda x: "无法回收" if x == float("inf") else f"{x:.1f}"
            rows[ui.MODES[inp.mode]] = {
                "测算年限": f"{r['years']}", "投资方出资 万元": f"{r['equity'] / 1e4:,.0f}", "贷款 万元": f"{r['loan'] / 1e4:,.0f}",
                "贷款年利率": f"{inp.loan_rate:.2%}", "所得税税率": f"{inp.cit_rate:.0%}",
                "服务方分成": f"{inp.emc_share:.0%}" if inp.mode == "emc" else "—",
                "投资补助": f"{inp.grant_rate:.0%}" if inp.grant_rate else "未计入",
                "贷款贴息": "已计入" if inp.interest_subsidy else "未计入",
                "项目收益率（税后）": ui.rate(r["irr_post"]), "资本金收益率（税后）": ui.rate(r["irr_equity"]),
                "税后净现值 万元": f"{r['npv_post'] / 1e4:,.0f}", "税后回收期 年": yr(r["payback_post"]),
                "最低偿债倍数": "—" if r["dscr_min"] is None else f"{r['dscr_min']:.2f}"}
        _table(doc, pd.DataFrame(rows).rename_axis("指标").reset_index())
        doc.add_paragraph("节约按不含增值税的价格计算，所以低于前面按账单计算的年节约。价格按不变处理，不计残值。"
                          "税收处理需由税务师按项目实际情况确认。")

    if tornado:
        section("敏感性分析")
        doc.add_paragraph(f"基准年净节约 {tornado['base']['年净节约 万元']:,.0f} 万元。"
                          f"各因素单独变动 ±{tornado['pct']:.0%} 并重新优化：")
        _table(doc, tornado["table"][["因素", "变动", "年净节约 万元", "节约变化 万元", "技术组合变化"]])
    if alloc:
        section("成本分摊")
        doc.add_paragraph(
            f"全园区联合比各自单干每年多节约 {alloc['grand_saving']:,.0f} 万元，按 Shapley 值分配。"
            + ("没有任何企业或小团体单独行动会更划算。" if alloc["in_core"]
               else "该分配不稳定，部分企业单独合作更划算，需要调整。"))
        _table(doc, ui.rename_sites(alloc["table"], case))

    section("数据与假设")
    q = case.quality_summary()
    n = q["rows"].sum()
    doc.add_paragraph(f"输入数据共 {n} 项：官方或实测 {q['A'].sum() / n:.0%}，可靠二手 {q['B'].sum() / n:.0%}，"
                      f"估算 {q['C'].sum() / n:.0%}。")
    for s in ["年化总成本包括投资年金、运维、能源、水和污水处理支出。",
              "“结论”中的回收期是静态的，未计税收、补贴、融资成本和设备更换；税后结果见“投资收益测算”。",
              "运行按典型日逐时模拟，并假设能完全预知负荷和光伏出力，实际节约可能略低。",
              f"折现率 {case.info('discount_rate'):.1%}；电网排放因子 {case.info('ef_grid_tCO2_per_MWh'):.4f} tCO2/MWh。",
              "本报告用于方案比选，不能代替工程设计和正式报价。"]:
        doc.add_paragraph(s, style="List Bullet")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
