# park-wec-opt：园区多企业 水—能—碳 联合优化

园区内多家企业的 **水—能—碳联合优化 + 投资组合 + 成本分摊 + 收益结算（M&V）**。
回答两个问题：园区下一块钱该投在哪里；投了以后谁出多少钱、怎么证明省了、怎么分钱。

## 快速开始

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows；macOS/Linux 用 source .venv/bin/activate
pip install -r requirements.txt

python scripts/build_demo_case.py  # 由参考库生成示范园区案例（已生成过可跳过）
python scripts/build_logistics_case.py  # 生成物流园示范案例
python scripts/build_facility_cases.py  # 生成校园和政府机关示范案例
python scripts/update_workflow.py "说明" --test --sync  # 每次更新：检查、存档、测试、同步
python scripts/run_demo.py         # 跑全流程，结果在 outputs/
streamlit run app/streamlit_app.py --server.address localhost   # 打开界面；Windows 可直接双击 start.bat
python scripts/build_screen.py     # 只生成数字大屏，不用开服务器：outputs/<案例>/数字大屏.html
python -m pytest -q                # 测试
```

## 目录

```
docs/                  框架设计、数据说明、示范结果
data/reference/        公开资料收集的参考参数（每行带来源网址、访问日期、可信度 A/B/C）
data/cases/            案例文件（模型唯一输入），示范两个：demo_food_park_jiangsu.xlsx（食品园）、demo_logistics_park_chengdu.xlsx（物流园）
data/templates/        真实园区数据填报模板
data/sources/          参考资料登记：网址、下载日期、校验码、逐条核对结果、参数修改记录（原文只存本地）
data/private/          真实企业数据放这里（不进 Git）
src/parkopt/           核心代码
  case.py              案例读写、年度量拆成典型日逐时量、数据检查
  params.py            参考库
  accounting.py        现状核算：能源账、水账、碳账
  model.py             超结构 MILP（Pyomo + HiGHS）与情景
  pareto.py            ε-约束 Pareto 前沿
  allocation.py        联盟求解、Shapley 分摊、核心检验
  sensitivity.py       敏感性分析：多因素 ± 变动、单因素临界点
  finance.py           税后收益测算：增值税、所得税、贷款、补助，企业自投或合同能源管理
  zerocarbon.py        零碳园区核算：国家口径的碳排放、指标和达标路径
  boundaries.py        三套核算边界：园区、运营方、企业
  portfolio.py         设施总览：不求解，直接算各设施现状数字
  audit.py             数据和机理检查
  power.py             电费优化（错峰、计费方式、功率因数）、绿电组合、充电站和冷库的灵活性
  surplus.py           余电分析：自用、储能、上网、园区共享的比较和政策比例检查
  mv.py                M&V 基线回归与收益结算
  typical_days.py      8760 h 数据聚类成典型日
app/                   界面
  streamlit_app.py     入口：导航、项目选择、数据检查
  ui.py                品牌、缓存计算、图表样式
  report.py            Word 报告
  screen.py            数字大屏，导出为单个离线 HTML（模板 assets/screen.html）
  views/               各页面，一页一个文件
config/brand.toml      产品名、公司名、logo、项目显示名称（换客户只改这里）
start.bat              Windows 双击启动，仅本机可访问
scripts/               生成案例、跑示范、生成模板和大屏、原文存档与核对、同步 GitHub 副本
```

## 换成真实数据

1. 用 `data/templates/园区数据填报模板.xlsx`（或复制示范案例）填入企业数据，quality 改成 A。
2. 存到 `data/private/`，界面侧栏即可选择；或 `python scripts/run_demo.py data/private/xxx.xlsx`。
3. 园区不在江苏时，按 `data/reference/` 里对应省份的值替换 info 表的电价、电网因子、水价、气价。

详见 `docs/02_数据说明与缺口.md`。

## 部署注意

- 目前**没有登录和权限控制**。能打开网址的人就能看到 `data/private/` 里的全部案例，所以默认只允许本机访问。
- 对外提供服务前，先加登录（Streamlit 自带 `st.login`，接 OIDC 身份服务）、按客户隔离数据、启用 HTTPS。
- 网页上传的文件只在服务器内存中处理，不写磁盘；计算结果在内存中最多缓存 24 小时。

## 说明

示范园区是虚构的江苏食品饮料园区（啤酒、乳品、饮料、肉类加工 + 园区污水厂）。价格、排放因子来自官方公开文件；企业用能用水是按行业基准推算的，**不代表任何真实企业**。


## 真实锚点案例与预处理

- 4 个以真实公开数据为锚点的案例（杭州城北数字能源港、安庆师范大学、营口理工学院、金风亦庄智慧园区），见 `docs/09_真实锚点案例与预处理.md`。
- 每个案例的默认结果事先算好存在 `data/results/`，页面直接读取；点“开始计算”后的新结果保留到下一次求解。`python scripts/precompute.py` 预算，`scripts/update_workflow.py --precompute` 更新时一并重算。
