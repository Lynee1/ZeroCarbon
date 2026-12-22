# 设施级零碳平台（水—能—碳联合优化）

面向园区、校园、机关、医院、商场、酒店、数据中心、港口等设施的零碳规划工具。
一套数据，回答四个问题：**排放现在是多少、该投什么、投了以后谁出多少钱、怎么证明省了。**

> Facility-level zero-carbon planning platform: water–energy–carbon joint optimisation (Pyomo + HiGHS MILP),
> investment portfolio, cost allocation (Shapley), M&V settlement, and GHG inventory (Scope 1/2; Scope 3 disclosure).
> Streamlit app with a Chinese UI. The bundled cases are demonstration data; see "数据说明".

**在线演示**：[数字大屏（示范校园，离线网页）](https://lynee1.github.io/ZeroCarbon/)　点开后按 F 全屏。

## 主要功能

| 模块 | 内容 |
|---|---|
| 设施总览与项目总览 | 多设施对比；单个项目的离线数字大屏（楼栋、能量流、投资回报） |
| 现状诊断 | 用能用水现状、楼栋下钻、可调资源与需求响应 |
| 零碳核算 | 国家口径的碳排放、核心指标和达标路径；温室气体盘查（范围 1、2，范围 3 披露）；GWP 可在 AR4 / AR5 / AR6 间切换 |
| 优化方案 | 水—能—碳联合投资优化（混合整数线性规划）、电费优化、绿电组合、余电分析、减碳节水路径与 Pareto 前沿、敏感性与风险 |
| 投资测算 | 税后收益、回收期、贷款与补助、模式 A（园区自主投资与运营）、模式 B（第三方投资与运营，含合同能源管理）；调价后实时重算 |
| 落地与结算 | 行动看板、平台内部交易（Shapley 分摊）、M&V 基线回归与收益结算 |
| 可追溯 | 每个参数带来源网址、访问日期和可信度分级（A/B/C）；证据链页可从结果追到原文 |

## 快速开始

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows；macOS/Linux 用 source .venv/bin/activate
pip install -r requirements.txt

streamlit run app/streamlit_app.py --server.address localhost
python -m pytest -q                # 测试
```

`data/cases/` 里已带示范案例，打开即可使用。

## 数据说明

- `data/cases/` 里的案例分三类：
  - **示范数据**（`demo_*`）：示例园区，企业用能用水按行业基准推算，不代表任何真实对象。
  - **真实锚点案例**（`real_*`）：以公开资料为锚点，其余按基准补全。
  - **情景案例**（`scenario_*`）：商场、酒店、数据中心、港口，数据为假设值，仅供演示。
- 价格、排放因子、GWP 等参考参数来自官方或权威公开文件，每行记录来源、访问日期和可信度；登记表在 `data/sources/`。文献原文有版权，不在仓库里。
- 结果仅供规划参考，不是认证或审计结论。
- 真实企业数据放在 `data/private/`（不进 Git）。用 `data/templates/` 里的模板填写，在界面侧栏选择即可。

## 目录

```
app/            Streamlit 界面（streamlit_app.py 入口，views/ 一页一个文件，screen.py 生成数字大屏）
src/parkopt/    核心代码：案例读写、优化模型、核算、分摊、财务、M&V、温室气体盘查
data/cases/     案例文件（模型的唯一输入）
data/reference/ 参考参数库（带来源和可信度）
data/templates/ 数据填报模板
data/sources/   资料登记、逐条核对结果、参数修改记录
config/         品牌设置（产品名、公司名、logo；换客户只改这里）
scripts/        生成案例、预算结果、核对原文、生成数字大屏
tests/          测试
docs/           框架设计、数据说明、案例与数据契约
```

## 技术说明

- 优化：Pyomo 建模，HiGHS 求解；年度数据拆成典型日逐时量；四个投资情景：现状、厂内节能、加水梯级与再生水、全部措施。
- 分摊：联盟求解 + Shapley 值，并做核心检验。
- 网页上传的文件只在服务器内存中处理，不写磁盘。

## 许可

待定。添加许可证文件之前，保留所有权利。
