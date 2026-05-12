# 风控监控中心项目介绍与现状评估

> 检查日期：2026-05-09  
> 当前定位：本地 demo / 原型还原阶段项目，不是生产系统。  
> 数据声明：当前 `monitor_object`、`metric_result`、`alert_rule_config`、`alert_event` 均为 mock / demo / pending confirmation 数据，阈值和指标不代表正式业务口径。

## 1. 项目概览

风控监控中心是一个面向风控指标、模型分、规则命中情况的监控与预警 demo 系统。它的核心目标是：

- 统一管理监控对象：特征、模型分、规则。
- 存储每日指标结果：PSI、缺失率、VIF、AUC、KS、命中率等。
- 根据规则配置自动评估 P0 / P1 预警。
- 对聚合层级预警进行父子压制，减少重复告警。
- 在前端提供预警中心、深入查询分析、规则配置三个主界面。
- 尽量贴近 `风控监控系统设计_v5.html` 原型。

当前项目已经具备一条完整 demo 链路：

```text
seed demo 数据
  -> evaluate/run 评估规则
  -> 生成 alert_event
  -> /alerts 展示预警列表和详情
  -> /query 查看对象指标、分布和趋势
  -> /rules 查看规则和生效规则反查
```

## 2. 技术栈

| 层级 | 技术 |
| --- | --- |
| 后端框架 | FastAPI |
| ORM | SQLAlchemy 2.x async |
| 数据库 | SQLite，默认文件 `data/rm_monitor.db` |
| 异步驱动 | aiosqlite |
| 规则评估 | 项目内 Lightweight Evaluator |
| 前端框架 | Vue 3 |
| 构建工具 | Vite |
| 语言 | TypeScript |
| 图表 | ECharts |
| HTTP Client | Axios |
| 测试 | pytest、pytest-asyncio、httpx ASGITransport |

当前未接入：

- ClickHouse
- Drools
- 真实风控生产数据
- 规则在线编辑发布链路
- Alembic 数据库迁移

## 3. 目录结构

```text
rm_monitor/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── database.py
│   │   ├── models.py
│   │   ├── routers/
│   │   │   ├── alerts.py
│   │   │   ├── objects.py
│   │   │   ├── rules.py
│   │   │   ├── misc.py
│   │   │   └── health.py
│   │   └── services/
│   │       └── detail_builder.py
│   ├── evaluator/
│   │   ├── rule_registry.py
│   │   ├── direction_handlers.py
│   │   ├── evaluator.py
│   │   ├── alert_generator.py
│   │   ├── suppressor.py
│   │   └── run_batch.py
│   ├── seed/
│   │   ├── seed_data.py
│   │   ├── rule_importer.py
│   │   ├── sample_rules.csv
│   │   └── validators.py
│   ├── tests/
│   │   ├── conftest.py
│   │   ├── test_phase1.py
│   │   ├── test_phase2.py
│   │   └── test_phase3_api.py
│   ├── init_db.py
│   ├── pytest.ini
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/
│   │   ├── router/
│   │   ├── styles/
│   │   ├── views/
│   │   │   ├── AlertCenterPage.vue
│   │   │   ├── MonitorQueryPage.vue
│   │   │   └── RuleConfigPage.vue
│   │   ├── App.vue
│   │   └── main.ts
│   ├── package.json
│   └── vite.config.ts
├── data/
│   ├── .gitkeep
│   └── rm_monitor.db        # 本地运行生成，已被 gitignore 忽略
├── 风控监控系统设计_v5.html
├── README.md
├── DEMO_GUIDE.md
└── PROJECT_OVERVIEW.md
```

## 4. 后端架构设计

后端采用分层结构：

```text
FastAPI Router
  -> SQLAlchemy ORM / query
  -> service helper
  -> evaluator pipeline
  -> SQLite
```

### 4.1 API 层

后端入口是 `backend/app/main.py`，统一挂载 `/api/v1` 前缀。

主要路由：

| 模块 | 文件 | 作用 |
| --- | --- | --- |
| 健康检查 | `routers/health.py` | `/health` |
| 预警中心 | `routers/alerts.py` | 预警列表、详情、子级预警 |
| 监控对象 | `routers/objects.py` | 对象列表、对象详情、趋势、历史预警 |
| 规则配置 | `routers/rules.py` | 规则列表、生效规则反查 |
| 其他能力 | `routers/misc.py` | 维度下拉、触发 evaluate/run |

所有 API 使用统一 envelope：

```json
{
  "code": 0,
  "message": "ok",
  "data": {}
}
```

### 4.2 规则评估链路

规则评估入口是 `evaluator/run_batch.py`。

执行顺序：

```text
1. 读取 active 且 alert_enabled=1 的规则
2. 读取指定 stat_date 的 metric_result
3. 对每条 metric_result 匹配最优规则
4. 根据 direction 和阈值计算等级
5. 只为 P0 / P1 生成 alert_event
6. 根据 dedup_key 避免重复事件
7. 对新事件执行父级聚合压制
8. 返回评估 summary
```

关键文件：

| 文件 | 作用 |
| --- | --- |
| `rule_registry.py` | 规则匹配和优先级选择 |
| `direction_handlers.py` | 阈值方向判断 |
| `evaluator.py` | 单条指标评估包装 |
| `alert_generator.py` | 生成 `alert_event` 和 dedup |
| `suppressor.py` | 父子聚合压制 |
| `run_batch.py` | 批量评估编排 |

### 4.3 规则优先级

当前规则支持三层优先级：

```text
object > country > global
```

匹配条件包括：

- `object_type`
- `object_code`
- `metric_code`
- `country`
- `aggregation_hierarchy`
- `rule_status`
- `alert_enabled`

当前支持的方向包括：

- `higher_abnormal`
- `lower_abnormal`
- `baseline_increase_abnormal`
- `baseline_decrease_abnormal`
- `baseline_both_shift_abnormal`
- `display_only`
- `pending`

### 4.4 聚合压制设计

当前聚合层级：

```text
ALL > app_id > app_id+channel
```

压制规则：

- 父级 P0 压制子级 P0 / P1。
- 父级 P1 压制子级 P1。
- 父级 P1 不压制子级 P0，子级 P0 保留为独立事件，并在父级记录 `independent_child_note`。

这个设计已经支持基本的“父级异常优先展示、子级明细可展开”场景。

## 5. 数据库设计

当前数据库为 SQLite，默认路径：

```text
data/rm_monitor.db
```

测试环境已支持通过环境变量覆盖：

```text
RM_MONITOR_DATABASE_URL
```

### 5.1 monitor_object

监控对象表，用于定义所有被监控对象。

关键字段：

| 字段 | 说明 |
| --- | --- |
| `object_type` | `feature` / `model_score` / `rule` |
| `object_code` | 对象编码，当前全局唯一 |
| `object_name` | 展示名称 |
| `country` | 国家维度 |
| `description` | demo 描述 |
| `is_active` | 是否启用 |

当前 seed 中有 12 个对象：

- feature：6 个
- model_score：2 个
- rule：4 个

### 5.2 alert_rule_config

规则配置表。

关键字段：

| 字段 | 说明 |
| --- | --- |
| `rule_code` | 规则编码 |
| `rule_level` | `global` / `country` / `object` |
| `rule_status` | `draft` / `active` / `disabled` |
| `alert_enabled` | 是否参与告警 |
| `object_type` | 对象类型 |
| `object_code` | 对象编码，`ALL` 表示通用 |
| `metric_code` | 指标编码 |
| `country` | 国家 |
| `analysis_scope_expr` | 分析范围表达式 |
| `aggregation_hierarchy` | 聚合层级 |
| `direction` | 判断方向 |
| `compare_type` | 比较类型 |
| `baseline_type` | 基线类型 |
| `p1_threshold` | P1 阈值 |
| `p0_threshold` | P0 阈值 |
| `threshold_unit` | 阈值单位 |
| `remark` | mock / demo / pending 标识 |

### 5.3 metric_result

指标结果表，是评估输入。

关键字段：

| 字段 | 说明 |
| --- | --- |
| `object_type` | 对象类型 |
| `object_code` | 对象编码 |
| `metric_code` | 指标编码 |
| `stat_date` | 统计日期 |
| `granularity` | `1d` / `7d` / `14d` |
| `country` | 国家 |
| `scene` | 场景 |
| `os` | 操作系统 |
| `customer_group` | 客群 |
| `app_id` | App 维度 |
| `channel` | 渠道 |
| `aggregation_level` | 聚合层级 |
| `current_value` | 当前值 |
| `baseline_value` | 基线值 |
| `delta_value` | 差值 |
| `delta_ratio` | 变化比例 |
| `sample_count` | 样本量 |
| `extra_json` | 分布图 / 对比图等 payload |

当前 seed 生成 2025-05-07 当日数据，并补充 30 天趋势数据。

### 5.4 alert_event

预警事件表，是评估输出，也是 `/alerts` 的核心数据源。

关键字段：

| 字段 | 说明 |
| --- | --- |
| `object_type` | 对象类型 |
| `object_code` | 对象编码 |
| `metric_code` | 指标编码 |
| `stat_date` | 统计日期 |
| `granularity` | 粒度 |
| `country` / `scene` / `os` / `customer_group` / `app_id` / `channel` | 维度 |
| `aggregation_level` | 聚合层级 |
| `current_value` | 当前值 |
| `baseline_value` | 基线值 |
| `level` | P0 / P1 |
| `rule_code` / `rule_name` | 命中规则 |
| `threshold_text` | 阈值文本 |
| `reason_text` | 原因文本 |
| `reason_struct_json` | 结构化原因 |
| `suppressed_by_event_id` | 被哪个父级压制 |
| `independent_child_note` | 独立子级说明 |
| `dedup_key` | 幂等去重键 |
| `event_batch_id` | 批次 ID |

## 6. 前端设计

前端是一个 Vue 单页应用，入口为 `frontend/src/main.ts`。

路由：

| 路径 | 页面 | 文件 |
| --- | --- | --- |
| `/alerts` | 预警看板 | `AlertCenterPage.vue` |
| `/query` | 深入查询分析 | `MonitorQueryPage.vue` |
| `/rules` | 规则配置 | `RuleConfigPage.vue` |

### 6.1 /alerts 预警中心

已具备：

- KPI 顶部卡片
- 日期选择
- 对象类型 tabs
- 搜索
- P0 / P1 分组
- 左侧预警列表
- 右侧详情
- KPI 卡片
- 业务维度 chips
- 原因条
- 阈值和命中规则说明
- ECharts 分布图
- 子级预警展开
- 历史预警记录
- “深入查询分析”跳转

最近已修复：

- 左侧列表不再展示 `1 子级 / 2 子级` 工程文案。
- `children_count` 不再直接渲染。
- `has_children` 仅作为逻辑字段，用于显示“存在异常维度”。
- 右侧子级预警展开仍保留。

待继续优化：

- 默认对象优先级。
- `test_obj` 历史污染导致的展示问题。
- 部分标题区和原因条仍偏工程文案。
- 左侧聚合结构和原型仍未完全一致。
- summary 与原型演示口径仍需整理。

### 6.2 /query 深入查询分析

已具备：

- 对象类型筛选
- 关键词搜索
- App / 渠道 / 客群 / 日期 / 基线筛选
- 左侧对象列表
- 详情标题和状态 badge
- KPI 卡片
- 分布对比图
- 指标趋势图
- 趋势指标切换
- 横坐标间隔切换
- 历史预警记录

待继续优化：

- 默认选中对象应稳定优先 `credit_score`。
- 左侧对象列表应更像原型的“对象索引”，而不是预警状态列表。
- feature KPI 应稳定聚焦缺失率、PSI、VIF。
- “最新指标明细”是否保留需要按原型进一步裁剪。

### 6.3 /rules 规则配置

已具备：

- 规则列表
- 规则等级 / 类型 / 状态 / 关键词筛选
- 规则详情
- 生效规则反查
- 候选规则和 trace 展示

当前定位是只读展示，不支持在线编辑、审批、版本发布。

## 7. API 能力清单

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/health` | 健康检查 |
| GET | `/api/v1/alerts/center` | 预警中心列表和 summary |
| GET | `/api/v1/alerts/{event_id}` | 预警详情 |
| GET | `/api/v1/alerts/{event_id}/children` | 被压制子级预警 |
| GET | `/api/v1/objects` | 监控对象列表 |
| GET | `/api/v1/objects/{object_type}/{object_code}` | 对象详情 |
| GET | `/api/v1/objects/{object_type}/{object_code}/trend` | 对象趋势 |
| GET | `/api/v1/objects/{object_type}/{object_code}/alerts` | 对象历史预警 |
| GET | `/api/v1/rules` | 规则列表 |
| GET | `/api/v1/rules/effective` | 生效规则反查 |
| GET | `/api/v1/dimensions/options` | 维度选项 |
| POST | `/api/v1/evaluate/run` | 触发批量评估 |

## 8. 当前数据状态

本地 demo SQLite 当前检查结果：

| 表 | 当前行数 |
| --- | ---: |
| `monitor_object` | 12 |
| `alert_rule_config` | 14 |
| `metric_result` | 211 |
| `alert_event` | 26 |

当前可见 alert_event 中仍存在历史测试污染：

| 对象 | 可见事件数 |
| --- | ---: |
| `test_obj` | 9 |
| `device_risk` | 2 |
| `credit_score` | 1 |
| `dedup_obj_*` | 1 |
| `obj_*` | 2 |
| `score_ng_old` | 1 |

说明：

- 这些 `test_obj / obj_* / dedup_obj_*` 来自早期后端测试写入共享 SQLite。
- 已经完成测试隔离修复，后续 pytest 使用临时 SQLite，不会继续污染 demo DB。
- 但当前 `data/rm_monitor.db` 中的历史残留还没有清理。

## 9. 测试与质量现状

后端测试覆盖三个阶段：

| 文件 | 覆盖内容 |
| --- | --- |
| `test_phase1.py` | 数据校验、seed 数据、规则合法性 |
| `test_phase2.py` | 规则匹配、方向判断、告警生成、聚合压制 |
| `test_phase3_api.py` | API envelope、预警详情、对象详情、趋势、规则查询 |

最近验证结果：

```text
91 passed
```

已完成的重要工程修复：

- pytest 使用临时 SQLite，避免污染 demo 数据库。
- `RM_MONITOR_DATABASE_URL` 支持测试环境覆盖。
- `.gitignore` 已排除本地 DB、构建产物、依赖目录和缓存。
- 项目已初始化 git，并完成首次提交。

前端最近验证：

```text
npm run build
通过
```

存在 Vite 警告：

- Vite CJS Node API deprecation。
- ECharts / bundle chunk 较大。
- `dimensions.ts` 同时被静态和动态导入，影响 chunk 拆分。

这些不是功能阻塞。

## 10. 当前进度判断

### 已完成

- 后端基础 API。
- SQLite demo 数据存储。
- 规则评估核心链路。
- P0 / P1 预警生成。
- dedup 幂等。
- 父子聚合压制。
- 预警中心基本展示。
- 对象查询基本展示。
- 规则配置只读展示。
- ECharts 分布和趋势图。
- 后端 91 个测试通过。
- 测试数据库隔离。
- Git 初始化和首次提交。

### 进行中

- Phase 4 原型结构级还原。
- `/alerts` 左侧列表接近原型。
- `/alerts` 详情区文案业务化。
- `/query` 默认对象和对象列表结构优化。
- demo summary 口径和演示语义贴近。

### 未开始或不在当前阶段

- Phase 5。
- ClickHouse 接入。
- Drools 接入。
- 规则在线编辑发布。
- 生产级权限体系。
- 真实数据采集。
- 中文采集表导入器。
- Alembic 迁移。
- 多环境配置管理。

## 11. 主要问题与风险

### 11.1 demo DB 历史污染

问题：

- 当前 `data/rm_monitor.db` 仍有 `test_obj` 等测试事件。
- `/alerts/center` 会按当前 API 口径展示这些事件。

影响：

- 预警中心默认展示可能不符合原型。
- summary 可能显示 7 / 9 / 7 / 0 这类偏离演示语义的数据。

建议：

- 做一次 demo DB reset。
- 或给 seed 增加显式 demo reset 选项，清理 `alert_event`。
- 不建议用前端过滤作为根本修复。

### 11.2 seed 不是完整 reset

`seed_data.py` 当前会清空并重插 `metric_result`，但不会清空：

- `alert_event`
- 部分可能历史遗留的规则或对象

建议：

- 增加明确的 reset 模式。
- 或提供 `scripts/reset_demo_db.py`，清表顺序明确，不影响测试隔离。

### 11.3 数据库缺少生产化设计

当前适合 demo，但生产前至少需要：

- Alembic migration。
- 索引设计。
- 外键或约束策略。
- 规范日期字段类型。
- 并发写入和幂等策略复核。

推荐索引候选：

```text
alert_event(stat_date, granularity, country, suppressed_by_event_id, level)
alert_event(object_type, object_code, stat_date)
metric_result(object_type, object_code, stat_date, granularity)
metric_result(stat_date, granularity, country)
alert_rule_config(rule_status, alert_enabled, object_type, metric_code)
```

### 11.4 前端仍有原型差异

已经完成基础可用，但与 `风控监控系统设计_v5.html` 仍有差异：

- `/alerts` 左侧仍偏事件列表，不完全是“对象 + 维度明细”结构。
- 默认对象排序尚未业务化。
- 详情标题区仍有部分技术字段。
- 原因条需要进一步去工程化。
- `/query` 左侧对象列表还可更像对象索引。

### 11.5 规则引擎为轻量实现

当前 evaluator 清晰、可测，但不是复杂规则平台。

限制：

- 不支持复杂 DSL。
- 不支持规则生命周期。
- 不支持审批发布。
- 不支持多版本灰度。
- 不支持 Drools 类外部规则引擎。

## 12. 推荐下一步路线

### 优先级 1：清理 demo 数据

目标：

- 当前 demo DB 不再出现 `test_obj / obj_* / dedup_obj_*`。
- `/alerts/center` 默认展示业务对象。
- summary 与业务 demo 口径一致。

建议方式：

1. 明确 demo reset 命令。
2. 清空 `alert_event`。
3. 重新 seed。
4. 重新 evaluate/run。
5. 验证 `/alerts/center`。

### 优先级 2：继续 Phase 4 原型还原

重点：

- `/alerts` 左侧列表按对象聚合。
- 显示业务维度明细，而非后端事件字段。
- 默认优先 `credit_score`。
- 详情区隐藏工程标签。
- 原因条转为业务语言。

### 优先级 3：补充工程化 reset / scripts

建议增加：

- `scripts/reset_demo_db.py`
- `scripts/smoke_api.sh`
- `scripts/check_demo_state.py`

### 优先级 4：数据库和规则配置生产化

进入生产化前再做：

- Alembic。
- 索引。
- 配置文件。
- 多环境数据库 URL。
- 更完整的规则版本模型。

## 13. 快速启动

后端：

```bash
cd backend
pip install -r requirements.txt
python3 init_db.py
python3 seed/seed_data.py
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

触发评估：

```bash
curl -X POST "http://127.0.0.1:8000/api/v1/evaluate/run?stat_date=2025-05-07&granularity=1d"
```

前端：

```bash
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5174
```

访问：

```text
http://127.0.0.1:5174/alerts
http://127.0.0.1:5174/query
http://127.0.0.1:5174/rules
```

测试：

```bash
cd backend
python3 -m pytest tests/test_phase1.py tests/test_phase2.py tests/test_phase3_api.py -v

cd ../frontend
npm run build
```

## 14. 总结

当前项目已经完成了风控监控系统 demo 的主体工程：

- 数据层有基础模型和 mock 数据。
- 后端有完整评估、生成、压制、查询链路。
- 前端有三大核心页面和图表展示。
- 测试覆盖核心规则和 API。
- 已修复 pytest 污染 demo SQLite 的关键工程问题。

当前最需要推进的是“demo 数据清洁 + 原型还原收尾”。完成这两点后，该项目可以作为一个比较完整的风控监控中心演示版本；若要进入生产化，还需要补数据库迁移、索引、真实数据接入、规则生命周期和权限体系。
