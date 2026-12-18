# Schema v1.0 数据契约（草案，等您确认后冻结）

冻结的是**数据契约**，不是软件。模型、页面、设施类型以后都可以改；契约只允许“增加”，不允许“破坏”。

- 允许：新增列、新增表、新增设施类型、设备类型、核算口径、约束类型、计算模型、商业模式。
- 不允许：改已有列名和含义、改 ID、让旧案例读不出来、让历史结果无法复现。

## 0. 总规则

| 规则 | 内容 |
|---|---|
| 版本 | 案例 `meta` 表写 `schema_version=1.0`。没有这一项的旧案例按 0.x 读取，**在内存里补齐新字段，不改原文件** |
| 主键外键 | 每张表有明确主键；引用其他表的字段写明外键。加载时检查孤立对象和重复主键 |
| 命名 | 已有列名保持不变。新列用英文小写加下划线；带单位的列名以单位结尾（`_kW`、`_MWh`、`_m2`） |

### 单位

- 每个数值列的单位写在本字典里，列名带单位后缀；`readings` 等长表单位写在 `unit` 列。
- 读取时统一换算到内部单位：**能量 MWh（热量 GJ）、功率 kW、水量 m³、面积 m²、质量 t、金额 CNY、排放 tCO2e**。
- 现有代码里 MWh、kWh、GJ 混用，本次不改列名，只在读取处集中换算，并用测试守住。

### 时间

- 时间戳一律 **ISO 8601，带时区**，默认 `Asia/Shanghai`（+08:00），例如 `2026-12-17T14:00:00+08:00`。
- 区间约定：**时间戳是区间的开始**，另有 `interval_min`。
- 典型日用 `day_type` 和 `hour`（0–23，当地时间），不带日期。
- 日期（生效期等）用 `YYYY-MM-DD`。

### 缺失值

| 情况 | 怎么写 |
|---|---|
| 不知道 | 空（NULL），**不能写 0** |
| 确实是零 | 0 |
| 没测量 | NULL，`quality_flag=missing` |
| 模拟数据 | 有值，`source_type=simulated` |
| 估算 | 有值，`quality_flag=estimated` |

## 1. 对象、ID 和层级

```
facility ─┬ zone ─┬ building（典型楼宇，detail）
          │       └ residual（剩余楼宇汇总）
          └ meter（电表、水表，挂在任一层）
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `facility_id` | str，PK | 设施。一个案例文件一个，`meta.facility_id`；旧案例迁移时取文件名 |
| `zone_id` | str，PK | 功能区。**旧案例的 `site_id` 直接作为 `zone_id`，不改** |
| `building_id` | str，PK | 典型楼宇。功能区行为 NULL |
| `parent_zone_id` | str，FK→zone_id | 典型楼宇和剩余楼宇所属功能区 |
| `aggregation_role` | enum | `zone` 未拆分、整体建模的功能区；`detail` 典型楼宇；`residual` 功能区剩余楼宇的汇总，**不是真实单栋建筑** |
| `optimization_enabled` | bool | 是否参与优化。默认 True |

**规则**

1. ID 永不复用、永不修改；名称（`name_zh`）可以改。
2. **功能区总量不是数据行**，只是算出来的汇总视图，不进优化也不进核算。拆分后模型里只有 `detail` 和 `residual` 行。
3. 守恒：对每个拆分的功能区，`来源给出的总量 = Σ detail + residual`，对用电、用水、热、面积、屋顶、栋数分别检查，偏差超过 0.1% 不通过。
4. 总量写在可选表 `zones` 里，只有拆分的功能区才需要。

### `zones`（可选，新增）

| 字段 | 类型 | 说明 |
|---|---|---|
| `zone_id` | str，PK | |
| `facility_id` | str，FK | |
| `name_zh`、`kind`、`n_buildings` | str、str、int | |
| `total_elec_MWh`、`total_floor_m2`、`total_roof_m2`、`total_water_m3` | float，可空 | 来源给出的总量，用来核对守恒 |

### `sites` 新增列

`building_id`、`parent_zone_id`、`aggregation_role`、`optimization_enabled`、`uncertainty_pct`（已有 `kind`、`n_buildings`、`flex` 保持不变）。

## 2. 数据质量

| 维度 | 字段 | 取值 |
|---|---|---|
| 来源质量 | `quality`（已有） | A 实测、账单、官方原文；B 二手整理、可交叉验证；C 估算、假设 |
| 不确定性 | `uncertainty_pct` | 相对不确定性，如 5 表示 ±5%；**NULL 表示未知，0 表示已知无误差** |
| 完整性 | `completeness` | 只用在 `readings` 汇总上，0–1 |

不确定性要进入结果：方案页显示“数据误差 ±X% 时方案是否仍成立”（复用敏感性分析），结果旁标出依赖 C 级数据的比例。

## 3. 新增表

### `constraints`（工程约束）

| 字段 | 类型 | 说明 |
|---|---|---|
| `constraint_id` | str，PK | |
| `scope_level` | enum | facility / zone / building / meter |
| `scope_id` | str，FK | 对应层级的 ID |
| `constraint_type` | str | 并网容量 `grid_connection_kW`、变压器 `transformer_kVA`、屋顶 `roof_area_m2`、土地 `land_area_m2`、储能空间 `storage_space_m2`、投资上限 `capex_cap_CNY`、设备寿命 `equipment_life_yr`。**类型可扩展**，不认识的类型警告、不拒绝 |
| `sense` | enum | max / min / eq |
| `value`、`unit` | float、str | |
| `valid_from`、`valid_to` | date，可空 | |
| `source`、`quality` | str | |

兼容：现有 `sites.transformer_kVA`、`roof_area_m2` 继续有效，加载时转成约束；`constraints` 表有同类约束时以它为准。

### `meters`（计量点）

| 字段 | 类型 | 说明 |
|---|---|---|
| `meter_id` | str，PK | 永久唯一 |
| `scope_level`、`scope_id` | enum、str，FK | 一栋楼可以有多块表 |
| `carrier` | enum | electricity / gas / heat / water / … |
| `unit`、`installed_at`、`note` | | |

### `readings`（实测）

| 字段 | 类型 | 说明 |
|---|---|---|
| `meter_id` | str，FK | |
| `timestamp` | datetime | ISO 8601，带时区，区间开始 |
| `interval_min` | int | |
| `variable` | str | 一块表可以对应多个变量（电量、功率、电压等） |
| `value`、`unit` | float 可空、str | |
| `quality_flag` | enum | ok / estimated / missing / suspect |
| `source_type` | enum | **collected 采集 / manual 人工导入 / simulated 模拟** |
| `ingested_at` | datetime | 入库时间 |

主键：`(meter_id, timestamp, variable)`，重复就拒绝。

**存放：**数据量大，不放进案例 Excel。正式数据放 `data/readings/<facility_id>/*.csv`（同样的列），Excel 里的 `readings` 页只用于小样本演示。

### `boundaries` 和 `boundary_members`（核算边界）

| 字段 | 类型 | 说明 |
|---|---|---|
| `boundary_id` | str，PK | |
| `facility_id` | str，FK | |
| `accounting_method` | enum | national_zero_carbon_910 / public_institution / product_cf / … |
| `boundary_type` | str | 园区、运营方、企业、范围 |
| `reporting_period` | str | 如 2026 |
| `valid_from`、`valid_to` | date | |

`boundary_members(boundary_id, scope_id)` 列出这个边界包含哪些对象。

## 4. 参考库因子版本

| 字段 | 说明 |
|---|---|
| `factor_id` | 永久标识。**沿用现有 `param_id`，不改** |
| `factor_version` | 整数，从 1 起。**修改数值不覆盖，而是新增一行，版本加 1** |
| `valid_from`、`valid_to` | **现实世界里适用的时间**，不是入库时间。2026 年录入、适用于 2024 年的因子，`valid_from` 写 2024 |
| `region`（已有） | 即适用地区 |
| `source_id`、`unit`（已有） | |

核算和计算结果**必须保存实际用到的 `factor_id` 加 `factor_version`**，不能每次重新读最新值。已有 `value` 等列不动，新列旧行缺省 `factor_version=1`。

## 5. `run_log`（运行记录）

每一次规划、核算、预测、校准都产生一条，**失败和无解也记录**，写明原因。

| 字段 | 说明 |
|---|---|
| `run_id` | 唯一 |
| `run_type` | planning / accounting / prediction / calibration |
| `run_status` | success / failed / infeasible |
| `scenario_id`、`case_id` | |
| `case_version` | 案例内容校验码 |
| `reference_version` | 参考库全部表的校验码 |
| `model_version` | 代码版本加校验码 |
| `parameter_version` | **本次求解选项（Options）的校验码**，含影子碳价、上网价、约束等 |
| `solver_name`、`solver_version`、`solver_settings` | |
| `objective_value`、`constraint_check` | |
| `factors_used` | 用到的 `factor_id`、`factor_version` 清单 |
| `input_hash_raw`、`input_hash_norm` | 输入的**原始文件校验码**和**规范化数据校验码**（见下） |
| `input_meta` | 文件名、大小、上传时间、Schema 版本、解析与标准化状态 |
| `input_ref` | 输入快照的引用（内容寻址）。**没有保存授权时为空** |
| `output_summary` | **每次必记**的关键输出摘要（见下） |
| `output_ref` | 完整输出快照的引用，**只在用户保存方案时有** |
| `repro_status` | `reproducible` / `traceable_only` / `incomplete`（见 8.3） |
| `elapsed_s` | 运行耗时 |
| `started_at`、`completed_at`、`error` | |

**存放：** `data/runs/<run_id>.json`，输入和输出按内容校验码存在 `data/runs/blobs/<sha256>`，相同内容只存一份；另有索引 `data/runs/index.csv`。

**不能只存输入文件路径**：路径指向的文件会变，必须保存内容，才能恢复和重现。

**规范化校验码：**Excel 文件的二进制校验码会因为内部格式、元数据变化而改变，不能当作数据的逻辑标识。所以两个都记：
- `input_hash_raw`：原始文件的 SHA-256，用来识别“是不是同一个文件”；
- `input_hash_norm`：规范化后的数据的 SHA-256。规范化的做法：按表名、列名、主键排序，数值按固定精度写成文本，忽略文件元数据、格式和空白行列。用来识别“是不是同一份数据”。

**`output_summary` 内容：**目标函数值、求解状态、总投资、总碳排放、光伏装机、储能容量、约束违反情况、运行耗时。没有它，只知道算过、不知道算出了什么。

## 6. 兼容与测试

1. **旧案例兼容测试：**每次改内核，自动跑全部旧案例，关键输出和“金标准”对比，超过阈值就停下。
   关键输出：总用电、总排放、光伏装机、储能容量、总投资、目标函数值。金标准取自存档里的 `results.json`。
2. **验证引擎**分类：Schema、层级、守恒、能量平衡、碳平衡、优化可行性、时间序列、回归。现有 `audit.py` 作为其中的守恒、能量、碳、范围部分，并入同一入口。
3. 每次更新仍用 `update_workflow.py`。

## 7. 落地顺序

1. 本字典，经您确认后冻结；
2. 旧案例兼容性测试（先把现有 4 个案例的结果定为金标准）；
3. ID、层级、守恒检查、`schema_version` 和迁移；
4. 因子版本、`run_log`、内容寻址存储；
5. 用现有 4 个案例跑通；
6. **然后**才做典型楼宇的深度展示。

## 8. 两项最终决策（2026-12-17）

> “可追溯”不等于“可复现”。只有校验码时，不能让用户以为以后能重新运行这次计算。

### 8.1 上传数据的保存策略

默认不落盘，用户明确授权后才持久化。

| 数据类型 | 默认处理 | 是否保存内容 |
|---|---|---|
| 本地示范案例 | 正常存储 | 是 |
| 我们自己的案例 | 正常存储 | 是 |
| 用户临时上传 | 只在内存处理 | **否** |
| 用户勾选保存 | 持久化保存 | 是 |

- 未授权保存时，只记录：原始文件 SHA-256、规范化数据 SHA-256、文件名、文件大小、上传时间、Schema 版本、解析和标准化状态。
- **保存授权必须明确：**不能默认勾选，不能因为上传了文件就当作同意。勾选时界面要写明保存位置、用途和删除方式，并提供删除入口。
- 不保存内容时，计算记录**不得**标为可复现。

### 8.2 计算运行记录

每次计算自动写一条轻量 `run_log`，**成功、失败、无解都记**，失败要写原因和求解器状态。

| 层次 | 保存内容 | 触发条件 |
|---|---|---|
| Run log | 每次计算的轻量记录，含输出摘要 | 自动 |
| Input snapshot | 输入数据，按内容去重 | 本地案例，或用户明确授权保存 |
| Output snapshot | 完整计算结果 | 用户点“保存方案” |

每条记录必须能关联输入、模型、参考库、参数、求解器和输出摘要的版本或校验码。

### 8.3 追溯状态

| 状态 | 含义 |
|---|---|
| `reproducible` | 输入快照和必要的计算环境（模型版本、参考库、求解器版本）都能恢复 |
| `traceable_only` | 只能识别输入是哪份文件，恢复不了原始数据 |
| `incomplete` | 必要的记录或依赖缺失 |

**“可复现”的含义：**同样的输入、版本和求解设置。混合整数规划用求解器容差，不同求解器版本的结果会有微小差别，所以复现时用 `output_summary` 在容差内比对，不要求每个数字逐位相同。

这两项决策不改变现有 Excel 旧列，不破坏历史案例兼容性。

## 9. 版本节点

| 节点 | 条件 |
|---|---|
| `pre-schema-v1.0` | 当前稳定版本：完整测试全部通过，已同步 |
| `schema-v1.0` | 数据契约、迁移和旧案例兼容性测试通过 |
| `schema-v1.0-verified` | 全部示范案例完整运行，守恒检查通过 |

节点用 Git 标签标记，需要先建立 Git 提交，见下面待办。
