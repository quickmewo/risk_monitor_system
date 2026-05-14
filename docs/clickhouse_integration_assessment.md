# 风控监控中心当前表结构、预警规则与 ClickHouse 接入评估报告

---

## 1. 项目背景

### 1.1 系统定位

本项目为**风控监控中心 / 风控预警与监控查询系统 Demo**。

### 1.2 当前技术栈

| 层级 | 技术 |
|---|---|
| 后端 | FastAPI + SQLite + SQLAlchemy ORM + Python LightweightRuleEvaluator |
| 前端 | Vue 3 + Vite + TypeScript + ECharts |
| 数据库 | SQLite（Demo）/ 未来 ClickHouse（生产） |
| 数据 | Seed 模拟数据 |

### 1.3 核心链路

```
monitor_object
  → metric_result
    → alert_rule_config
      → RuleEvaluator
        → alert_event
          → API
            → 前端 /alerts、/query、/rules
```

### 1.4 核心原则

1. **规则不能长期写死在代码里**——所有规则配置在 `alert_rule_config` 表中管理。
2. **前端不能判断 P0/P1**——P0/P1 全部由后端 `RuleEvaluator` 计算，前端纯展示。
3. **阈值、判断方向、适用对象、适用国家、适用口径应由 `alert_rule_config` 配置**——配置即规则，规则即代码。
4. **P0/P1、阈值说明、原因文案应由后端规则执行或 API 返回**——所有判断在后端完成。
5. **`alert_event` 只保存已触发的 P0 / P1**——不触发则不记录。
6. **`display_only` / `pending` 不生成 `alert_event`**——仅展示，不告警。
7. **`scene / os / customer_group` 是限定口径，不能为 ALL**——代表具体业务含义（全量数据才用 ALL）。
8. **`app_id / channel` 是定位维度，可以为 ALL**——用于 drill-down，不属于业务口径限定。
9. **ClickHouse 真实表结构不一定等于当前 Demo 表结构**——未来通过 Adapter / ETL / View 映射到统一 `metric_result`。
10. **不要让前端直接绑定 ClickHouse 底表**——前端只消费 API 返回的标准化数据。
11. **不要让 RuleEvaluator 直接散乱查询各种 ClickHouse 原始表**——RuleEvaluator 只读 `metric_result`，通过 Adapter 层隔离底层数据源。

---

## 2. 当前需要盘点的表

### 盘点范围

1. `monitor_object`
2. `alert_rule_config`
3. `metric_result`
4. `alert_event`
5. `feature_distribution_snapshot`

共 **5 张表**，全部定义在 `backend/app/models.py`，通过 `Base.metadata.create_all()` 建表（无 Alembic），数据库文件为 `data/rm_monitor.db`（SQLite）。无显式外键约束，关系均通过应用层逻辑维护。

---

### 2.1 `monitor_object`（监控对象注册表）

**业务含义**：定义系统中被监控的 feature / model_score / rule 实体，是监控目标的元数据。

**链路位置**：核心元数据表，被所有 API、seed、evaluator 引用。

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | Integer | PK, autoincrement | |
| `object_type` | String | NOT NULL | `feature` / `model_score` / `rule` |
| `object_code` | String | NOT NULL, **UNIQUE** | 如 `credit_score`, `score_ng_old`, `rule_reject_age_gt_60` |
| `object_name` | String | NOT NULL | 中文展示名 |
| `country` | String | NOT NULL, default `"ALL"` | 适用国家 |
| `description` | String | nullable | 描述 |
| `is_active` | Integer | NOT NULL, default 1 | 是否启用 |
| `created_at` | DateTime | NOT NULL | |
| `updated_at` | DateTime | NOT NULL | |

**写入方**：`seed/seed_data.py`（INSERT OR IGNORE）

**读取方**：`routers/objects.py`、`routers/alerts.py`、`services/detail_builder.py`

**前端消费**：`/query`（MonitorQueryPage.vue 左侧列表）、`/alerts`（AlertCenterPage.vue 对象名展示）

**ClickHouse 接入建议**：**保留为监控系统内部表**。业务元数据，与数据源无关。

---

### 2.2 `alert_rule_config`（预警规则配置表）

**业务含义**：定义每条规则的对象类型、指标、阈值、方向、适用范围、聚合层级。是规则评估的核心输入。

**链路位置**：规则评估核心输入。`RuleEvaluator` 读取此表匹配规则。

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | Integer | PK | |
| `rule_id` | String | NOT NULL, **UNIQUE** | 规则唯一标识 |
| `rule_code` | String | NOT NULL, **UNIQUE** | 规则编码（去重键） |
| `rule_name` | String | NOT NULL | 规则展示名 |
| `rule_level` | String | NOT NULL | `global` / `country` / `object`（匹配优先级：object > country > global） |
| `rule_status` | String | NOT NULL | `draft` / `active` / `disabled` |
| `alert_enabled` | Integer | NOT NULL, default 1 | 是否启用告警 |
| `object_type` | String | NOT NULL | `feature` / `model_score` / `rule` |
| `object_code` | String | NOT NULL, default `"ALL"` | 对象编码，`"ALL"` 为通配 |
| `metric_code` | String | NOT NULL | 指标编码 |
| `country` | String | NOT NULL, default `"ALL"` | 国家 |
| `analysis_scope_dimensions` | String | nullable | 限定口径维度列表，如 `"scene,os,customer_group"` |
| `analysis_scope_expr` | String | NOT NULL, default `"ALL"` | 口径表达式 DSL，如 `"scene=apply;os=Android"` |
| `locate_dimensions` | String | nullable | 定位维度，如 `"app_id,channel"` |
| `aggregation_hierarchy` | String | nullable | 聚合层级链，如 `"ALL>app_id>app_id+channel"` |
| `direction` | String | NOT NULL | 判断方向 |
| `compare_type` | String | NOT NULL | `fixed_threshold` / `historical_baseline` |
| `baseline_type` | String | NOT NULL, default `"not_applicable"` | 基准类型 |
| `p1_threshold` | Float | nullable | P1 阈值 |
| `p0_threshold` | Float | nullable | P0 阈值 |
| `threshold_unit` | String | nullable | 阈值单位 |
| `version` | Integer | NOT NULL, default 1 | 版本号 |
| `created_at` | DateTime | NOT NULL | |
| `updated_at` | DateTime | NOT NULL | |
| `remark` | String | nullable | 备注 |

**direction 有效值**：`higher_abnormal` / `lower_abnormal` / `baseline_increase_abnormal` / `baseline_decrease_abnormal` / `baseline_both_shift_abnormal` / `display_only` / `pending`

**写入方**：`seed/seed_data.py`（UPSERT）、`seed/rule_importer.py`（CSV/Excel 导入）

**读取方**：`evaluator/rule_registry.py`（规则匹配）、`evaluator/run_batch.py`（批量评估）、`services/detail_builder.py`（KPI 卡状态）、`routers/rules.py`（规则管理页面）

**前端消费**：`/rules`（RuleConfigPage.vue）、`/alerts`（通过 detail API 返回 matched_rule）、`/query`（通过 KPI 卡状态间接使用）

**ClickHouse 接入建议**：**保留为监控系统内部表**。规则配置是业务逻辑层，与数据源无关。

---

### 2.3 `metric_result`（统一指标结果表）

**业务含义**：所有监控指标的聚合计算结果。是系统的核心数据层，所有下游（evaluator、API、前端）都依赖此表。

**链路位置**：数据中枢。seed/calculator 写入 → evaluator 读取评估 → API 读取返回前端。

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | Integer | PK | |
| `object_type` | String | NOT NULL | `feature` / `model_score` / `rule` |
| `object_code` | String | NOT NULL | 对象编码 |
| `metric_code` | String | NOT NULL | 指标编码 |
| `stat_date` | String | NOT NULL | 统计日期 `YYYY-MM-DD` |
| `granularity` | String | NOT NULL | `1d` / `7d` / `14d` |
| `country` | String | NOT NULL, default `"ALL"` | |
| `scene` | String | NOT NULL, default `"ALL"` | **限定口径**，不能为 ALL |
| `os` | String | NOT NULL, default `"ALL"` | **限定口径**，不能为 ALL |
| `customer_group` | String | NOT NULL, default `"ALL"` | **限定口径**，不能为 ALL |
| `app_id` | String | NOT NULL, default `"ALL"` | **定位维度**，可以为 ALL |
| `channel` | String | NOT NULL, default `"ALL"` | **定位维度**，可以为 ALL |
| `aggregation_level` | String | NOT NULL, default `"ALL"` | `ALL` / `app_id` / `app_id+channel` |
| `current_value` | Float | nullable | 当前值 |
| `baseline_value` | Float | nullable | 基准值 |
| `delta_value` | Float | nullable | 差值 |
| `delta_ratio` | Float | nullable | 变化率 |
| `baseline_code` | String | nullable | 基准来源标识 |
| `sample_count` | Integer | nullable | 样本数 |
| `extra_json` | Text | nullable | 扩展 JSON（分布数据、窗口信息等） |
| `update_time` | DateTime | NOT NULL | |

**写入方**：
- `seed/seed_feature_distribution.py` + `seed/calculate_feature_psi_metrics.py`（PSI）
- `seed/calculate_feature_missing_rate_metrics.py`（missing_rate）
- `seed/seed_feature_vif_metrics.py`（VIF，display_only）
- `seed/seed_feature_extended_metrics.py`（psi_std_4w / missing_rate_std_4w / new_cate_ratio / lift_deviation）
- `seed/seed_model_score_metrics.py`（auc / auc_baseline_drop / z_score_drift / top10_lift / ks / psi / mean / std / skew）
- `seed/seed_rule_metrics.py`（hit_rate / hit_count）

**读取方**：`evaluator/run_batch.py`（评估）、`routers/objects.py`（详情/趋势）、`routers/alerts.py`（预警中心计数）、`services/detail_builder.py`（KPI 卡构建）

**前端消费**：`/query`（KPI 卡、趋势图、分布图）、`/alerts`（monitor_target 计数、sibling_metrics）

**ClickHouse 接入建议**：**由 ClickHouse 数据映射生成**。真实接入时由 Adapter/Calculator 从 ClickHouse 聚合计算后写入此表。

---

### 2.4 `feature_distribution_snapshot`（特征分布快照表）

**业务含义**：存储特征值的分桶分布数据（baseline / current 双窗口），用于 PSI 计算和分布对比图展示。

**链路位置**：PSI 计算输入，分布图数据源。

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | Integer | PK | |
| `object_type` | String | NOT NULL, default `"feature"` | |
| `object_code` | String | NOT NULL | |
| `country` | String | NOT NULL, default `"ALL"` | |
| `scene` | String | NOT NULL, default `"ALL"` | |
| `os` | String | NOT NULL, default `"ALL"` | |
| `customer_group` | String | NOT NULL, default `"ALL"` | |
| `app_id` | String | NOT NULL, default `"ALL"` | |
| `channel` | String | NOT NULL, default `"ALL"` | |
| `aggregation_level` | String | NOT NULL | |
| `window_type` | String | NOT NULL | 窗口类型 |
| `window_start` | String | NOT NULL | 窗口起始日期 |
| `window_end` | String | NOT NULL | 窗口结束日期 |
| `window_role` | String | NOT NULL | `baseline` / `current` |
| `bin_index` | Integer | NOT NULL | 分桶序号 |
| `bin_label` | String | NOT NULL | 分桶标签 |
| `bin_left` | Float | nullable | 分桶左界 |
| `bin_right` | Float | nullable | 分桶右界 |
| `sample_count` | Integer | NOT NULL | 总样本数 |
| `bin_count` | Integer | NOT NULL | 桶内计数 |
| `bin_pct` | Float | NOT NULL | 桶内占比 |
| `stat_date` | String | NOT NULL | 统计日期 |
| `update_time` | DateTime | NOT NULL | |

**索引**：
- `idx_feature_dist_lookup`：(object_code, country, scene, os, customer_group, app_id, channel, aggregation_level, window_type, window_role, stat_date)
- `idx_feature_dist_window`：(object_code, window_type, window_start, window_end)

**写入方**：`seed/seed_feature_distribution.py`

**读取方**：`seed/calculate_feature_psi_metrics.py`（PSI 计算）、`services/detail_builder.py`（通过 `metric_result.extra_json` 间接使用）

**前端消费**：`/query`（分布对比图通过 `detail.distribution` 返回）、`/alerts`（预警详情中的分布图）

**ClickHouse 接入建议**：**由 ClickHouse 数据映射生成**。真实环境从 ClickHouse 原始特征明细聚合分桶生成。

---

### 2.5 `alert_event`（预警事件表）

**业务含义**：保存所有由 RuleEvaluator 触发的 P0 / P1 预警事件，支持父子抑制和去重（幂等）。

**链路位置**：评估输出。evaluator 写入 → API 读取 → 前端预警看板展示。

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | Integer | PK | |
| `object_type` | String | NOT NULL | |
| `object_code` | String | NOT NULL | |
| `metric_code` | String | NOT NULL | |
| `stat_date` | String | NOT NULL | |
| `granularity` | String | NOT NULL | |
| `country` | String | NOT NULL, default `"ALL"` | |
| `scene` | String | NOT NULL, default `"ALL"` | |
| `os` | String | NOT NULL, default `"ALL"` | |
| `customer_group` | String | NOT NULL, default `"ALL"` | |
| `app_id` | String | NOT NULL, default `"ALL"` | |
| `channel` | String | NOT NULL, default `"ALL"` | |
| `aggregation_level` | String | NOT NULL, default `"ALL"` | |
| `current_value` | Float | nullable | |
| `baseline_value` | Float | nullable | |
| `delta_value` | Float | nullable | |
| `delta_ratio` | Float | nullable | |
| `level` | String | NOT NULL | `P0` / `P1` |
| `rule_id` | String | nullable | 匹配的规则 ID |
| `rule_code` | String | nullable | 匹配的规则编码 |
| `rule_name` | String | nullable | 匹配的规则名 |
| `threshold_text` | String | nullable | 阈值说明文本 |
| `reason_text` | String | nullable | 原因文案 |
| `reason_struct_json` | Text | nullable | 结构化原因 JSON |
| `suppressed_by_event_id` | Integer | nullable | 被哪个父事件抑制（逻辑外键 → alert_event.id） |
| `independent_child_note` | String | nullable | 父事件对独立子事件的备注 |
| `status` | String | NOT NULL, default `"open"` | 事件状态 |
| `dedup_key` | String | **UNIQUE**, nullable | 去重哈希（SHA-256） |
| `event_batch_id` | String | nullable | 批次 ID |
| `created_at` | DateTime | NOT NULL | |
| `updated_at` | DateTime | NOT NULL | |

**写入方**：`evaluator/alert_generator.py`（通过 `run_batch()` 调用）

**读取方**：`routers/alerts.py`（预警中心列表/详情）、`routers/objects.py`（对象预警历史）、`evaluator/suppressor.py`（父子抑制检查）、`services/detail_builder.py`（latest_alerts）

**前端消费**：`/alerts`（AlertCenterPage.vue）、`/query`（MonitorQueryPage.vue 历史预警记录）

**ClickHouse 接入建议**：**保留为监控系统内部表**。这是 RuleEvaluator 的业务产出，不由 ClickHouse 生成。

---

## 3. 当前数据链路

### 3.1 完整数据流

```
┌─────────────────────────────────────────────────────────────────┐
│                    SEED / CALCULATOR 层                          │
│                                                                  │
│  seed_data.py                                                    │
│    ├── seed_monitor_objects()  → monitor_object (12行)           │
│    └── seed_alert_rules()      → alert_rule_config (20条)       │
│                                                                  │
│  seed_feature_distribution.py                                    │
│    └── feature_distribution_snapshot (1560行)                    │
│                                                                  │
│  calculate_feature_psi_metrics.py                                │
│    ← 读取 feature_distribution_snapshot                          │
│    → feature_metric_calculator.calculate_psi_from_distribution    │
│    → 写入 metric_result (psi)                                   │
│                                                                  │
│  calculate_feature_missing_rate_metrics.py                         │
│    → 写入 metric_result (missing_rate)                          │
│                                                                  │
│  seed_feature_vif_metrics.py                                    │
│    → 写入 metric_result (vif, display_only)                     │
│                                                                  │
│  seed_feature_extended_metrics.py                                │
│    → 写入 metric_result (psi_std_4w / missing_rate_std_4w /      │
│                          new_cate_ratio / lift_deviation)        │
│                                                                  │
│  seed_model_score_metrics.py                                     │
│    → 写入 metric_result (auc / auc_baseline_drop /               │
│         z_score_drift / top10_lift / ks / psi / mean / std / skew)│
│                                                                  │
│  seed_rule_metrics.py                                           │
│    → 写入 metric_result (hit_rate / hit_count)                  │
└─────────────────────────────────────────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────┐
│                    EVALUATOR 层                                  │
│                                                                  │
│  POST /evaluate/run?stat_date=2025-05-07&granularity=1d         │
│    │                                                             │
│    ▼                                                             │
│  run_batch(stat_date, session, granularity)                      │
│    ├── 1. 加载 alert_rule_config (active + enabled)             │
│    ├── 2. 加载 metric_result (stat_date + granularity)           │
│    ├── 3. 逐条 evaluate_one():                                  │
│    │     ├── rule_registry.find_rule_for_result() → 匹配规则     │
│    │     └── direction_handlers.evaluate_direction() → P0/P1/normal│
│    ├── 4. alert_generator.generate_alerts()                       │
│    │     ├── 仅 P0/P1 生成 alert_event                          │
│    │     ├── dedup_key 去重（幂等）                             │
│    │     └── 生成 reason_text / threshold_text                  │
│    └── 5. suppressor.apply_suppression()                          │
│          ├── 父 P0 抑制 子 P0 + 子 P1                            │
│          ├── 父 P1 抑制 子 P1                                    │
│          └── 父 P1 不抑制 子 P0（记录 independent_child_note）   │
└─────────────────────────────────────────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────┐
│                    API 层                                        │
│                                                                  │
│  /api/v1/alerts/center      → AlertCenterPage.vue               │
│    ← alert_event + monitor_object + metric_result               │
│                                                                  │
│  /api/v1/alerts/{id}        → AlertCenterPage.vue (详情)       │
│    ← alert_event + alert_rule_config + metric_result            │
│      + kpi_cards (detail_builder) + distribution                │
│                                                                  │
│  /api/v1/objects            → MonitorQueryPage.vue (左侧列表)  │
│    ← monitor_object                                             │
│                                                                  │
│  /api/v1/objects/{type}/{code} → MonitorQueryPage.vue (右侧)  │
│    ← metric_result + alert_rule_config + alert_event            │
│      + kpi_cards + distribution + latest_status                │
│                                                                  │
│  /api/v1/objects/{type}/{code}/trend → MonitorQueryPage.vue    │
│    ← metric_result 时序 + alert_rule_config (阈值线)            │
│                                                                  │
│  /api/v1/objects/{type}/{code}/alerts → MonitorQueryPage.vue   │
│    ← alert_event 历史                                           │
│                                                                  │
│  /api/v1/rules              → RuleConfigPage.vue              │
│    ← alert_rule_config                                          │
│                                                                  │
│  /api/v1/rules/effective    → RuleConfigPage.vue               │
│    ← alert_rule_config (RuleRegistry.match 模拟)                │
│                                                                  │
│  /api/v1/dimensions/options → MonitorQueryPage.vue (筛选器)    │
│    ← metric_result DISTINCT 维度值                              │
└─────────────────────────────────────────────────────────────────┘
```

### 3.2 各链路环节说明

| 环节 | 说明 |
|---|---|
| seed 数据生成 | `seed_data.py` → `seed_monitor_objects()` 和 `seed_alert_rules()` 写入 `monitor_object` + `alert_rule_config` |
| feature_distribution_snapshot | `seed_feature_distribution.py` 写入，存储特征分桶分布（baseline/current 双窗口） |
| PSI 进入 metric_result | `calculate_feature_psi_metrics.py` 读取 distribution → `feature_metric_calculator.calculate_psi_from_distribution()` 计算 → 写入 `metric_result` |
| model_score 进入 metric_result | `seed_model_score_metrics.py` 直接生成各指标值写入 `metric_result`（auc/ks/lift/z_score 等） |
| VIF 进入 metric_result | `seed_feature_vif_metrics.py` 生成 constant 正常值，`direction=display_only` |
| RuleEvaluator 读 metric_result | `evaluator/run_batch.py` 加载指定 stat_date + granularity 的所有 metric_result 行，逐条 evaluate |
| alert_rule_config 参与评估 | `rule_registry.find_rule_for_result()` 从 active+enabled 规则中匹配最优规则（object > country > global） |
| alert_event 生成 | `alert_generator.generate_alerts()` 仅处理 P0/P1 结果，写入 `alert_event`（幂等去重） |
| /alerts/center | `routers/alerts.py` 读取 `alert_event`（未抑制）+ `monitor_object`（对象名）+ `metric_result`（计数） |
| /objects | `routers/objects.py` 读取 `monitor_object` 分页列表 |
| /objects/{type}/{code} | detail_builder 读取 metric_result（KPI+分布+latest_metrics）+ alert_rule_config（规则匹配）+ alert_event（最新10条） |
| /rules | `routers/rules.py` 直接读取 `alert_rule_config` 表 |
| /rules/effective | 调用 `RuleRegistry.match()` 模拟规则匹配过程，不读 alert_event |

---

## 4. 当前预警规则在哪里

### 4.1 预警规则配置存储位置

**主存储**：数据库表 `alert_rule_config`（SQLite）

**数据来源**：
- **种子数据**：`backend/seed/seed_data.py` 中的 `ALERT_RULES` 列表（20 条规则）
- **CSV 导入**：`backend/seed/sample_rules.csv`（6 条测试行）+ `backend/seed/rule_importer.py`（导入逻辑）
- **前端无规则定义**：前端不做任何 P0/P1 判断

### 4.2 alert_rule_config 表结构

见第 2.2 节。

### 4.3 规则如何进入 alert_rule_config

`seed_data.py` → `seed_alert_rules()` → 遍历 `ALERT_RULES` 列表 → 每条调用 `_rule()` 辅助函数构建 dict → UPSERT（先 UPDATE 再 INSERT OR IGNORE）。

### 4.4 RuleEvaluator 如何选择规则

`evaluator/rule_registry.py` → `find_rule_for_result(metric_result, rules)`：

1. 过滤条件：`rule_status == "active"` AND `alert_enabled == 1` AND `object_type` 匹配 AND `metric_code` 匹配 AND `aggregation_hierarchy` 包含 `aggregation_level`
2. 优先级排序：`object`（rank=3）> `country`（rank=2）> `global`（rank=1）
3. 同级别内：country 具体值 > "ALL"；object_code 具体值 > "ALL"；scope 表达式更具体的优先

### 4.5 规则优先级 object > country > global 是否已实现

**已实现**。在 `evaluator/rule_registry.py` 中：
- `RULE_LEVEL_RANK = {"object": 3, "country": 2, "global": 1}`
- `sort_key` 函数综合考量 `(rule_level_rank, country_specificity, object_code_specificity, scope_dict_length)`
- `find_rule_for_result()` 返回排序后第一个通过的规则

### 4.6 P0 / P1 在哪里判断

**后端** `evaluator/direction_handlers.py` → `evaluate_direction()`：

| direction | P0 判断 | P1 判断 |
|---|---|---|
| `higher_abnormal` | `current >= p0_threshold` | `current >= p1_threshold` |
| `lower_abnormal` | `current <= p0_threshold` | `current <= p1_threshold` |
| `baseline_increase_abnormal` | `delta >= p0_threshold` | `delta >= p1_threshold` |
| `baseline_decrease_abnormal` | `delta <= -p0_threshold` | `delta <= -p1_threshold` |
| `baseline_both_shift_abnormal` | `abs(delta) >= p0_threshold` | `abs(delta) >= p1_threshold` |

### 4.7 threshold_text / reason_text 在哪里生成

`evaluator/alert_generator.py` → `generate_alerts()` 中：
- `threshold_text`：由规则阈值 + 方向生成，如 `"value >= 0.3 (P0)"`
- `reason_text`：格式化字符串，如 `"P0 alert: current value 0.35 triggered higher_abnormal, rule [GLOBAL_FEATURE_PSI]"`
- `reason_struct_json`：结构化 JSON

### 4.8 display_only / pending / no_rule / normal 在哪里产生

全部由 `evaluator/direction_handlers.py` → `evaluate_direction()` 返回：

- `direction == "display_only"` → 返回 `"display_only"`
- `direction == "pending"` → 返回 `"pending"`
- 无匹配规则 → `evaluate_one()` 返回 `"no_rule"`
- 有规则但阈值未触发 → 返回 `"normal"`

`alert_generator.py` **只处理 P0/P1**，其他状态不生成 `alert_event`。

### 4.9 前端是否有任何 P0/P1 判断

**前端无任何 P0/P1 判断逻辑。** 前端所有 P0/P1 展示均来自后端 API 返回的 `level` / `status` / `card.status` 字段。前端 `statusClass(status)` 和 `statusLabel(status)` 纯展示映射，不做阈值计算。

### 4.10 /rules 页面读取的是规则配置还是执行结果

**规则配置**。`/rules` 页面调用 `GET /api/v1/rules` 直接读取 `alert_rule_config` 表，`GET /api/v1/rules/effective` 调用 `RuleRegistry.match()` 模拟规则匹配过程。不读取 `alert_event`。

---

## 5. 当前预警规则内容清单

> 以下规则数据来源于 `backend/seed/seed_data.py` 中的 `ALERT_RULES` 列表（20 条）。

### 5.1 feature 规则

#### 5.1.1 psi

| 字段 | 值 |
|---|---|
| rule_code | `GLOBAL_FEATURE_PSI` |
| rule_name | `特征_PSI` |
| rule_level | `global` |
| rule_status | **active** |
| alert_enabled | 1 |
| object_type | `feature` |
| object_code | `ALL` |
| metric_code | `psi` |
| country | `ALL` |
| direction | `higher_abnormal` |
| compare_type | `fixed_threshold` |
| baseline_type | `last_two_natural_weeks` |
| p1_threshold | **0.20** |
| p0_threshold | **0.30** |
| threshold_unit | `value` |
| aggregation_hierarchy | `ALL>app_id>app_id+channel` |
| analysis_scope_dimensions | `scene,os,customer_group` |
| locate_dimensions | `app_id,channel` |
| remark | `[demo] 最近两个自然周之间对比计算；P1 > 0.2，P0 > 0.3` |

#### 5.1.2 psi_std_4w

| 字段 | 值 |
|---|---|
| rule_code | `FEATURE_PSI_STD_4W` |
| rule_name | `特征_PSI_多周比较` |
| rule_level | `global` |
| rule_status | **active** |
| alert_enabled | 1 |
| object_type | `feature` |
| object_code | `ALL` |
| metric_code | `psi_std_4w` |
| country | `ALL` |
| direction | `higher_abnormal` |
| compare_type | `fixed_threshold` |
| baseline_type | `last_4_natural_weeks_std` |
| p1_threshold | **0.10** |
| p0_threshold | **0.17** |
| threshold_unit | `value` |
| aggregation_hierarchy | `ALL>app_id>app_id+channel` |
| analysis_scope_dimensions | `scene,os,customer_group` |
| locate_dimensions | `app_id,channel` |
| remark | `真实规则：最近4个自然周PSI波动率；P1 > 0.1，P0 > 0.17` |

#### 5.1.3 missing_rate

| 字段 | 值 |
|---|---|
| rule_code | `GLOBAL_FEATURE_MISSING_RATE` |
| rule_name | `特征_缺失率` |
| rule_level | `global` |
| rule_status | **active** |
| alert_enabled | 1 |
| object_type | `feature` |
| object_code | `ALL` |
| metric_code | `missing_rate` |
| country | `ALL` |
| direction | `higher_abnormal` |
| compare_type | `fixed_threshold` |
| baseline_type | `last_1d` |
| p1_threshold | **0.90** |
| p0_threshold | **0.95** |
| threshold_unit | `ratio` |
| aggregation_hierarchy | `ALL>app_id>app_id+channel` |
| analysis_scope_dimensions | `scene,os,customer_group` |
| locate_dimensions | `app_id,channel` |
| remark | `[demo] 最近一天计算；P1 > 0.9，P0 > 0.95` |

#### 5.1.4 missing_rate_std_4w

| 字段 | 值 |
|---|---|
| rule_code | `FEATURE_MISSING_RATE_STD_4W` |
| rule_name | `特征_缺失率_多周比较` |
| rule_level | `global` |
| rule_status | **active** |
| alert_enabled | 1 |
| object_type | `feature` |
| object_code | `ALL` |
| metric_code | `missing_rate_std_4w` |
| country | `ALL` |
| direction | `higher_abnormal` |
| compare_type | `fixed_threshold` |
| baseline_type | `last_4_natural_weeks_std` |
| p1_threshold | **0.05** |
| p0_threshold | **0.10** |
| threshold_unit | `ratio` |
| aggregation_hierarchy | `ALL>app_id>app_id+channel` |
| analysis_scope_dimensions | `scene,os,customer_group` |
| locate_dimensions | `app_id,channel` |
| remark | `真实规则：最近4个自然周缺失率波动率；P1 > 0.05，P0 > 0.10` |

#### 5.1.5 new_cate_ratio

| 字段 | 值 |
|---|---|
| rule_code | `FEATURE_NEW_CATE_RATIO` |
| rule_name | `特征_新类别监控` |
| rule_level | `global` |
| rule_status | **active** |
| alert_enabled | 1 |
| object_type | `feature` |
| object_code | `ALL` |
| metric_code | `new_cate_ratio` |
| country | `ALL` |
| direction | `higher_abnormal` |
| compare_type | `fixed_threshold` |
| baseline_type | `last_1d` |
| p1_threshold | **0.01** |
| p0_threshold | **0.05** |
| threshold_unit | `ratio` |
| aggregation_hierarchy | `ALL>app_id>app_id+channel` |
| analysis_scope_dimensions | `scene,os,customer_group` |
| locate_dimensions | `app_id,channel` |
| remark | `真实规则：新类别占比；P1 > 0.01，P0 > 0.05` |

#### 5.1.6 lift_deviation

| 字段 | 值 |
|---|---|
| rule_code | `FEATURE_LIFT_DEVIATION` |
| rule_name | `离散特征_Lift偏差` |
| rule_level | `global` |
| rule_status | **active** |
| alert_enabled | 1 |
| object_type | `feature` |
| object_code | `ALL` |
| metric_code | `lift_deviation` |
| country | `ALL` |
| direction | `higher_abnormal` |
| compare_type | `fixed_threshold` |
| baseline_type | `current_week_weighted_lift_deviation` |
| p1_threshold | **0.20** |
| p0_threshold | **0.40** |
| threshold_unit | `value` |
| aggregation_hierarchy | `ALL>app_id>app_id+channel` |
| analysis_scope_dimensions | `scene,os,customer_group` |
| locate_dimensions | `app_id,channel` |
| remark | `真实规则：当前周加权Lift偏差；P1 > 0.2，P0 > 0.4` |

#### 5.1.7 vif

| 字段 | 值 |
|---|---|
| rule_code | `FEATURE_VIF_DISPLAY_ONLY` |
| rule_name | `Feature Vif Display Only` |
| rule_level | `global` |
| rule_status | **active** |
| alert_enabled | 1 |
| object_type | `feature` |
| object_code | `ALL` |
| metric_code | `vif` |
| country | `ALL` |
| direction | **`display_only`** |
| compare_type | `fixed_threshold` |
| baseline_type | `not_applicable` |
| p1_threshold | — |
| p0_threshold | — |
| aggregation_hierarchy | None |
| remark | `[demo] VIF仅展示规则 display_only`，不生成 alert_event |

---

### 5.2 model_score 规则

#### 5.2.1 auc_baseline_drop

| 字段 | 值 |
|---|---|
| rule_code | `MODEL_SCORE_AUC_BASELINE_DROP` |
| rule_name | `模型分_AUC较基准下降` |
| rule_level | **object** |
| rule_status | **active** |
| alert_enabled | 1 |
| object_type | `model_score` |
| object_code | `score_ng_old` |
| metric_code | `auc_baseline_drop` |
| country | `NG` |
| direction | `higher_abnormal` |
| compare_type | `fixed_threshold` |
| baseline_type | `not_applicable` |
| p1_threshold | **0.05** |
| p0_threshold | **0.10** |
| threshold_unit | `value` |
| aggregation_hierarchy | `ALL>app_id` |
| analysis_scope_dimensions | `scene,os,customer_group` |
| locate_dimensions | `app_id,channel` |
| remark | `[demo] delta = baseline_auc - current_auc；P1 > 0.05，P0 > 0.10` |

#### 5.2.2 auc

| 字段 | 值 |
|---|---|
| rule_code | `SCORE_NG_OLD_AUC_OVERRIDE` |
| rule_name | `NG模型分_AUC` |
| rule_level | **object** |
| rule_status | **active** |
| alert_enabled | 1 |
| object_type | `model_score` |
| object_code | `score_ng_old` |
| metric_code | `auc` |
| country | `NG` |
| direction | `lower_abnormal` |
| compare_type | `fixed_threshold` |
| baseline_type | `not_applicable` |
| p1_threshold | **0.55** |
| p0_threshold | **0.52** |
| threshold_unit | `value` |
| aggregation_hierarchy | `ALL>app_id` |
| analysis_scope_dimensions | `scene,os,customer_group` |
| locate_dimensions | `app_id,channel` |
| remark | `[demo] 越低越异常；P1 < 0.55，P0 < 0.52` |

#### 5.2.3 z_score_drift

| 字段 | 值 |
|---|---|
| rule_code | `MODEL_SCORE_Z_SCORE_DRIFT` |
| rule_name | `模型分_分布偏差` |
| rule_level | **object** |
| rule_status | **active** |
| alert_enabled | 1 |
| object_type | `model_score` |
| object_code | `score_ng_old` |
| metric_code | `z_score_drift` |
| country | `NG` |
| direction | `higher_abnormal` |
| compare_type | `fixed_threshold` |
| baseline_type | `not_applicable` |
| p1_threshold | **0.1** |
| p0_threshold | **0.5** |
| threshold_unit | `value` |
| aggregation_hierarchy | `ALL>app_id` |
| analysis_scope_dimensions | `scene,os,customer_group` |
| locate_dimensions | `app_id,channel` |
| remark | `[demo] Z = abs((μc-μb)/σb)；P1 > 0.1，P0 > 0.5` |

#### 5.2.4 top10_lift

| 字段 | 值 |
|---|---|
| rule_code | `MODEL_SCORE_TOP10_LIFT` |
| rule_name | `模型分_top10%风险偏差` |
| rule_level | **object** |
| rule_status | **active** |
| alert_enabled | 1 |
| object_type | `model_score` |
| object_code | `score_ng_old` |
| metric_code | `top10_lift` |
| country | `NG` |
| direction | `higher_abnormal` |
| compare_type | `fixed_threshold` |
| baseline_type | `not_applicable` |
| p1_threshold | **0.6** |
| p0_threshold | **1.0** |
| threshold_unit | `value` |
| aggregation_hierarchy | `ALL>app_id` |
| analysis_scope_dimensions | `scene,os,customer_group` |
| locate_dimensions | `app_id,channel` |
| remark | `[demo] 越高越异常；P1 > 0.6，P0 > 1.0` |
| **展示名** | **Lift**（在 detail_builder 中映射为 `Lift`） |

#### 5.2.5 展示型指标（ks / mean / std / skew）

| metric_code | rule_code | rule_status | direction | 说明 |
|---|---|---|---|---|
| `ks` | `GLOBAL_MODEL_SCORE_KS` | **disabled** | `lower_abnormal` | 旧规则已禁用，暂不纳入真实规则链路 |
| `mean` | `MODEL_SCORE_MU_DISPLAY_ONLY` | **disabled** | `display_only` | 展示型指标已禁用 |
| `std` | `MODEL_SCORE_SIGMA_DISPLAY_ONLY` | **disabled** | `display_only` | 展示型指标已禁用 |
| `skew` | `MODEL_SCORE_SKEW_DISPLAY_ONLY` | **disabled** | `display_only` | 展示型指标已禁用 |

#### 5.2.6 特别检查

| 检查项 | 结果 |
|---|---|
| top10_lift 展示名为 Lift | ✅ rule_name=`模型分_top10%风险偏差`，KPI 卡通过 detail_builder 映射展示名为 `Lift` |
| 存在重复 lift 卡或 lift 规则 | ❌ 无重复，仅一条 active 规则 |
| 旧 AUC 阈值规则是否已停用 | ✅ `GLOBAL_MODEL_SCORE_AUC`（P1<0.68, P0<0.62）已 **disabled**，被 `SCORE_NG_OLD_AUC_OVERRIDE`（object 级）替代 |
| 旧 hit_rate 规则是否已停用 | ✅ `GLOBAL_RULE_HIT_RATE` 已 **disabled**，remark 明确写着"本轮不生成 hit_rate 事件" |
| rule_reject_age_gt_60 是否已退出真实规则链路 | ✅ 是。`GLOBAL_RULE_HIT_RATE`（唯一 rule 类型规则）已 disabled；`rule_reject_age_gt_60` 的 hit_rate/hit_count 数据存在于 `metric_result` 但**不参与规则评估**，不生成 alert_event |

### 5.3 规则状态汇总

| 状态 | 数量 | 规则编码 |
|---|---|---|
| **active** | 10（含 1 个 display_only） | GLOBAL_FEATURE_PSI, GLOBAL_FEATURE_MISSING_RATE, FEATURE_PSI_STD_4W, FEATURE_MISSING_RATE_STD_4W, FEATURE_NEW_CATE_RATIO, FEATURE_LIFT_DEVIATION, FEATURE_VIF_DISPLAY_ONLY, SCORE_NG_OLD_AUC_OVERRIDE, MODEL_SCORE_AUC_BASELINE_DROP, MODEL_SCORE_Z_SCORE_DRIFT, MODEL_SCORE_TOP10_LIFT |
| **disabled** | 9 | CREDIT_SCORE_PSI_OVERRIDE, GLOBAL_MODEL_SCORE_AUC, NG_MODEL_SCORE_AUC, ID_MODEL_SCORE_AUC, GLOBAL_MODEL_SCORE_KS, MODEL_SCORE_MU_DISPLAY_ONLY, MODEL_SCORE_SIGMA_DISPLAY_ONLY, MODEL_SCORE_SKEW_DISPLAY_ONLY, GLOBAL_RULE_HIT_RATE |
| **draft** | 1 | GLOBAL_FEATURE_PSI_PENDING |
| **总计** | 20 | |

实际产出 P0/P1 告警的 active 规则 = **9 条**（排除 display_only 的 VIF）。

---

## 6. ClickHouse 接入评估

### 6.1 应保留在监控系统内部业务库的表

| 表 | 理由 |
|---|---|
| `monitor_object` | 业务元数据，定义监控对象。与 ClickHouse 数据无关。 |
| `alert_rule_config` | 规则配置是业务逻辑层。P0/P1 阈值、判断方向、适用范围由风控团队维护，不应依赖数据源。 |
| `alert_event` | 监控系统自身的业务产出。由 RuleEvaluator 生成，不由 ClickHouse 直接生成。 |

### 6.2 应由 ClickHouse 数据生成或替代的表

| 表 | 理由 |
|---|---|
| `metric_result` | 核心数据表。真实环境中从 ClickHouse 原始明细聚合计算得来。 |
| `feature_distribution_snapshot` | 分布快照。真实环境中从 ClickHouse 特征值明细聚合分桶得来。 |

### 6.3 ClickHouse 真实表映射方式

| ClickHouse 真实表 | 映射目标 | 映射方式 |
|---|---|---|
| 特征值 EAV 表（feature_name, feature_value, bin_label） | `feature_distribution_snapshot` + `metric_result` | Calculator 聚合分桶 → 生成分布快照 + PSI |
| 申请/订单明细表（app_id, channel, scene, os, customer_group, order_status） | 维度上下文 | 按 scope + locate 维度 GROUP BY 聚合 |
| 模型评分日志表（model_id, score, label） | `metric_result`（auc/ks/lift/mean/std/skew） | Calculator 计算 AUC/KS/Lift 等指标 |
| 规则命中日志表（rule_id, hit_flag） | `metric_result`（hit_rate/hit_count） | Calculator 按维度聚合命中率和命中数 |
| 指标宽表（已预计算的 metric_value per dimension） | `metric_result` | 字段直接映射，计算层仅做格式转换 |

### 6.4 是否建议让 RuleEvaluator 直接查 ClickHouse

**不建议。**

- RuleEvaluator 的职责是**规则匹配 + 阈值比较**，不是数据计算。它应接收标准化的 `metric_result`，而非理解多种 ClickHouse 原始表结构。
- 直接查 ClickHouse 会让 RuleEvaluator 与底层数据表结构强耦合，每次 ClickHouse 表结构变更都需要改 RuleEvaluator。
- 违反单一职责原则：计算层负责聚合指标，评估层负责规则判断。

**例外**：如果 ClickHouse 已有预计算好的指标宽表且口径完全匹配 `metric_result`，可以通过 View 直接映射，但仍应通过 Adapter 层完成字段映射。

### 6.5 是否建议让前端直接消费 ClickHouse 查询结果

**不建议。**

- 前端无法理解 ClickHouse 原始表结构（EAV 明细、分桶逻辑等）。
- 前端不做 P0/P1 判断——这是后端 RuleEvaluator 的职责。
- 直接查 ClickHouse 绕过了 `metric_result` 统一指标层，会导致前端展示与规则评估使用不同的数据源。
- ClickHouse 查询延迟不稳定，直接暴露给前端影响用户体验。

### 6.6 推荐数据接入方式

#### 方案 A（推荐——ClickHouse 只有原始明细表时）

```
ClickHouse 原始表
  → backend/adapters/clickhouse_adapter.py（查询原始数据）
  → backend/calculators/（聚合计算：PSI / AUC / missing_rate 等）
  → 写入 metric_result
  → RuleEvaluator
  → alert_event
```

**优点**：清晰分层；计算逻辑可测试；metric_result 作为统一中间层；RuleEvaluator 不直接接触 ClickHouse。
**缺点**：需要维护 Adapter + Calculator 层；数据同步有延迟。

#### 方案 B（备选——ClickHouse SQL 聚合能力强时）

```
ClickHouse 原始表
  → ClickHouse Materialized View / View（SQL 预聚合）
  → Adapter 读取 View 结果
  → 写入 metric_result
  → RuleEvaluator
  → alert_event
```

**优点**：利用 ClickHouse 的计算能力做预聚合；后端 Adapter 更轻量。
**缺点**：View 定义分散；调试困难。
**适用**：团队对 ClickHouse SQL 熟悉，预聚合逻辑稳定。

#### 方案 C（备选——ClickHouse 已有指标宽表时）

```
ClickHouse 指标宽表（已按维度预聚合）
  → Adapter 字段映射
  → 写入 metric_result
  → RuleEvaluator
  → alert_event
```

**优点**：Adapter 最轻量；计算已由上游完成。
**缺点**：依赖上游指标宽表的口径正确性。
**适用**：ClickHouse 上游已有标准化的指标宽表。

#### 方案 D（不推荐）

```
完全跳过 metric_result，API 直接查 ClickHouse
```

**风险**：
- 绕过统一指标层，前端展示和规则评估使用不同数据源
- RuleEvaluator 需要理解 ClickHouse 原始表结构
- ClickHouse 查询延迟不稳定
- 违反系统核心设计原则

**结论**：**方案 A 为主 + 方案 C 为备选**。无论哪种方案，RuleEvaluator 始终只读 `metric_result`。

---

## 7. ClickHouse 到 metric_result 的字段映射建议

| metric_result 字段 | ClickHouse 可能字段 | 映射方式 | 说明 |
|---|---|---|---|
| `object_type` | 由 Adapter 根据 ClickHouse 表来源推断 | Adapter 映射 | 特征值表 → `feature`；模型评分表 → `model_score`；规则日志表 → `rule` |
| `object_code` | `feature_name` / `model_id` / `rule_id` | 直接映射 | ClickHouse 列名不同但语义相同 |
| `metric_code` | 由 Calculator 输出或宽表列名 | Calculator 生成 / 直接映射 | 如 `psi` 由 Calculator 计算输出；`auc` 可能直接来自宽表列 |
| `stat_date` | `stat_date` / `dt` / `report_date` | 直接映射 | ClickHouse 分区键，日期格式标准化为 `YYYY-MM-DD` |
| `granularity` | 由 Adapter 根据聚合窗口推断 | Adapter 映射 | 1d / 7d / 14d，对应不同的聚合 SQL |
| `country` | `country` / `country_code` | 直接映射 | |
| `scene` | `scene` / `order_status` / `apply_type` | Adapter 映射 | **限定口径，不能为 ALL**；Adapter 应做值域映射 |
| `os` | `os` / `platform` | Adapter 映射 | **限定口径，不能为 ALL**；需标准化为 `Android`/`iOS`/`Web` 等 |
| `customer_group` | `customer_group` / `segment` / `user_type` | Adapter 映射 | **限定口径，不能为 ALL**；需与风控配置对齐 |
| `app_id` | `app_id` / `application_id` | 直接映射 | **定位维度，可以为 ALL**；聚合时 ALL 行由全量聚合生成 |
| `channel` | `channel` / `channel_code` | 直接映射 | **定位维度，可以为 ALL**；同上 |
| `aggregation_level` | 由 Adapter 根据维度是否为 ALL 推断 | Adapter 推断 | 全部为 ALL → `"ALL"`；app_id 具体 → `"app_id"`；app_id+channel 具体 → `"app_id+channel"` |
| `current_value` | 聚合计算结果 或宽表列 | Calculator 输出 / 直接映射 | PSI/AUC 等由 Calculator 计算；宽表可能已有预计算值 |
| `baseline_value` | 由 Calculator 基准窗口计算补全 | **Calculator 补全** | ClickHouse 原始表通常没有 baseline；需要计算层取历史窗口对比 |
| `delta_value` | `current_value - baseline_value` | Calculator 计算 | |
| `delta_ratio` | `delta_value / baseline_value` | Calculator 计算 | baseline 为 0 时需特殊处理 |
| `baseline_code` | 基准来源标识 | Calculator 生成 | 如 `last_30d` / `snapshot` / `custom` |
| `sample_count` | `COUNT(*)` 或宽表列 | 聚合计算 / 直接映射 | |
| `extra_json` | 分布数据、窗口信息等 | Calculator 构建 | JSON 格式，前端分布图消费此字段 |
| `update_time` | 同步时间戳 | Adapter 写入时自动填充 | |

### 特别说明

1. **scene / os / customer_group 是限定口径，不能映射成 ALL**——Adapter 从 ClickHouse 读取时必须保留原始维度值，不能映射为 ALL。ALL 行由聚合层（ALL 聚合）单独生成，不代表"丢失维度信息"。
2. **app_id / channel 是定位维度，可以为 ALL**——ALL 行 = 全量聚合行。
3. **如果 ClickHouse 原始表没有 baseline_value，应该由计算层补**——Calculator 需要取历史窗口数据对比计算。
4. **如果 ClickHouse 只有原始明细，不应该直接给前端用**——必须先经 Calculator 聚合为指标结果写入 `metric_result`。
5. **如果 ClickHouse 已经有指标宽表，可以直接字段映射到 metric_result**——Adapter 做列名/格式转换即可。

---

## 8. 当前设计是否需要变动

### 8.1 现在不建议改的部分

| 模块 | 理由 |
|---|---|
| 前端页面结构（/alerts, /query, /rules） | 页面已稳定，消费 API 返回的标准数据结构，不需要为 ClickHouse 做任何改动 |
| RuleEvaluator 主流程（evaluator/ 全部 6 个模块） | 评估逻辑完全基于 metric_result + alert_rule_config，与数据源无关 |
| alert_rule_config 规则配置表和结构 | 规则配置是业务逻辑，与底层数据源无关 |
| alert_event 事件模型 | 评估产出模型，与数据源无关 |
| metric_result 统一指标结果层 | 系统的核心抽象，所有下游（evaluator、API、前端）都依赖此表结构，应保持稳定 |
| API 层（routers/ + detail_builder） | API 层读 metric_result 和 alert_event，不需要接触 ClickHouse |
| detail_builder（KPI 卡构建逻辑） | 基于 metric_result + alert_rule_config 构建，与数据源无关 |

### 8.2 未来接入时建议新增的部分

| 新增模块 | 路径 | 说明 |
|---|---|---|
| ClickHouse Adapter | `backend/adapters/clickhouse_adapter.py` | 封装 ClickHouse 连接、查询、结果解析，隔离 ClickHouse SDK 依赖 |
| 指标计算器 | `backend/calculators/psi_calculator.py` 等 | 将现有 seed 中的计算逻辑重构为 Calculator 类 |
| 数据同步任务 | `backend/sync/sync_task.py` | 定时从 ClickHouse 拉取数据，经 Calculator 写入 metric_result |
| Adapter 注册机制 | `backend/adapters/registry.py` | 管理多个数据源（Demo 用 seed，生产用 ClickHouse），通过配置切换 |
| metric_result 新增字段 | 数据血缘 | `source_table`、`source_batch_id`、`calculation_version` |
| metric_result 新增字段 | 数据就绪 | `data_ready_time` |
| alert_rule_config 新增字段 | 多模型多产品 | `model_version`、`product_id` |
| alert_event 新增字段 | 告警处理闭环 | `owner`、`ack_status`、`resolved_at` |

### 8.3 如果真实业务需要，才考虑扩展的部分

| 扩展方向 | 说明 |
|---|---|
| 新限定维度 | 如 `product_line`、`region`，需同步修改 metric_result、alert_rule_config、evaluator scope_parser |
| 新定位维度 | 如 `partner_id`，需同步修改 metric_result、aggregation_hierarchy |
| 多模型版本 | 同一模型多版本并行监控，需在 alert_rule_config 中增加版本匹配逻辑 |
| 多产品线 | 不同产品线独立规则配置，需增加 product_id 维度 |
| 告警处理闭环 | alert_event 增加 owner/ack/resolved 状态流转 |
| 通知/工单集成 | alert_event 触发后推送到 Slack/飞书/Jira |
| 自定义规则 DSL | 允许风控团队通过 UI 配置复杂规则表达式 |

---

## 9. 风险点

| # | 风险 | 说明 |
|---|---|---|
| 1 | **不要让前端直接查 ClickHouse 底表** | 前端无法理解原始表结构，且绕过 P0/P1 判断逻辑。所有数据必须经过 metric_result 统一层。 |
| 2 | **不要把 P0/P1 判断写散在 SQL 中** | SQL 不是规则引擎。P0/P1 判断应由 RuleEvaluator 统一执行，基于 alert_rule_config 配置。SQL 只负责数据聚合。 |
| 3 | **不要绕过 metric_result** | metric_result 是系统唯一的指标数据层。无论 ClickHouse 数据如何产出，最终必须落入 metric_result 的统一结构。 |
| 4 | **不要让 RuleEvaluator 理解多种 ClickHouse 真实表结构** | RuleEvaluator 应只读 metric_result。Adapter/Calculator 负责将异构 ClickHouse 表映射到 metric_result。 |
| 5 | **不要因 ClickHouse 表结构不同就推翻监控系统业务模型** | 监控系统的表结构（metric_result / alert_rule_config / alert_event）是业务抽象，不应因底层数据源变化而改变。 |
| 6 | **不要把所有异构字段都塞进 extra_json** | extra_json 应只存分布数据、窗口信息等。业务维度应提升为 metric_result 一等字段。 |
| 7 | **不要让 scene/os/customer_group 出现 ALL** | 限定口径维度代表具体业务口径（如"申请+iOS+老客"），不能为 ALL。ALL 只在定位维度（app_id、channel）和聚合层中使用。 |
| 8 | **不要把 display_only 指标生成 alert_event** | display_only 指标（如 VIF、mean、std、skew）仅供展示，不应触发告警。当前实现已正确处理。 |
| 9 | **不要一次性接入所有指标** | 建议按 object_type 逐步接入：先 feature PSI/missing_rate → 再 model_score AUC → 再 rule hit_rate。每步验证数据一致性。 |
| 10 | **不要把 Demo seed 和真实 Adapter 混在一起** | 通过 Adapter 注册机制切换数据源。Demo 环境使用 seed adapter，生产环境使用 ClickHouse adapter。两者不应同时运行。 |

---

## 10. 下一步建议

### Stage 1：当前 Demo 盘点（已完成）

- [x] 输出当前表结构（5 张表）
- [x] 输出当前规则清单（20 条规则，9 条 active）
- [x] 确认规则执行链路（seed → metric_result → evaluator → alert_event → API）
- [x] 确认前端不判断 P0/P1

### Stage 2：ClickHouse 字段映射设计

- [ ] 拿到真实 ClickHouse 表结构
- [ ] 设计 ClickHouse → metric_result 字段映射
- [ ] 区分原始明细表、指标宽表、分布快照表
- [ ] 输出 ClickHouse 真实表到 metric_result 的字段映射文档

### Stage 3：Adapter / ETL 原型

- [ ] 新增 `backend/adapters/clickhouse_adapter.py`
- [ ] 新增 `backend/calculators/`（PSI 计算器、缺失率计算器等）
- [ ] 实现 Adapter 注册机制
- [ ] 从 ClickHouse 读取少量真实指标
- [ ] 写入 metric_result
- [ ] 沿用 RuleEvaluator 生成 alert_event
- [ ] 对比 Demo seed 数据与 ClickHouse 产出数据的一致性

### Stage 4：接入调度

- [ ] 加入定时任务（APScheduler / cron）
- [ ] 按 stat_date / granularity 生成指标
- [ ] 支持失败重试和批次记录（event_batch_id）
- [ ] 实现数据新鲜度检查（data_ready_time）
- [ ] 实现 Adapter 健康检查

### Stage 5：生产系统集成（未来方向，不执行）

- [ ] 接统一风控系统
- [ ] 接权限
- [ ] 接通知（Slack / 飞书 / 邮件）
- [ ] 接工单
- [ ] 接告警处理闭环（owner / ack_status / resolved_at）
