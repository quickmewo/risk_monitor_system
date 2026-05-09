# 风控监控中心 (Risk Monitor)

> **⚠️ 数据声明**：当前系统所有数据（metric_result / alert_rule_config / monitor_object）均为 **mock / demo / pending_confirmation** 数据，不代表正式业务阈值。规则中的 P0/P1 阈值配置尚未经过业务确认，请勿用于生产决策。

## 技术栈

| 层级 | 技术 |
|------|------|
| 后端 | Python 3.11+, FastAPI 0.111, SQLAlchemy 2.0 (async), SQLite (aiosqlite) |
| 前端 | Vue 3.4, Vite 5, TypeScript 5, Vue Router 4, Axios, ECharts 5 |
| 数据库 | SQLite — 文件位于 `data/rm_monitor.db` |
| 规则引擎 | LightweightRuleEvaluator（内存计算，无 Drools） |

## 目录结构

```
rm_monitor/
├── backend/
│   ├── app/
│   │   ├── main.py            # FastAPI 入口，11 条路由
│   │   ├── database.py        # 异步 SQLite engine & session
│   │   ├── models.py          # SQLAlchemy ORM 模型（4 张表）
│   │   └── routers/
│   │       ├── alerts.py      # /alerts/* 预警中心 API
│   │       ├── objects.py      # /objects/* 监控对象 API
│   │       ├── rules.py        # /rules/* 规则配置 API
│   │       ├── misc.py         # /dimensions/options, /evaluate/run
│   │       └── health.py       # /health
│   ├── evaluator/              # 规则引擎（Phase 2）
│   │   ├── rule_registry.py    # RuleRegistry 优先级匹配
│   │   ├── direction_handlers.py # 阈值方向判断
│   │   ├── evaluator.py        # LightweightRuleEvaluator
│   │   ├── alert_generator.py  # 告警生成 + Dedup
│   │   ├── suppressor.py       # 父级聚合压制
│   │   └── run_batch.py       # 批量评估入口
│   ├── seed/                   # 数据导入（Phase 1）
│   │   ├── seed_data.py       # monitor_object + metric_result
│   │   └── rule_importer.py   # alert_rule_config 导入
│   ├── tests/
│   │   ├── test_phase1.py     # 35 tests
│   │   ├── test_phase2.py     # 32 tests
│   │   └── test_phase3_api.py  # 18 tests
│   ├── init_db.py
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/               # API 客户端
│   │   │   ├── client.ts       # Axios base → /api/v1
│   │   │   ├── types.ts       # TypeScript 类型
│   │   │   ├── alerts.ts      # 预警 API
│   │   │   ├── objects.ts     # 对象 API
│   │   │   ├── rules.ts       # 规则 API
│   │   │   └── dimensions.ts  # 维度 + 评估触发
│   │   ├── views/
│   │   │   ├── AlertCenterPage.vue   # 预警中心 /alerts
│   │   │   ├── MonitorQueryPage.vue  # 监控查询 /query
│   │   │   └── RuleConfigPage.vue    # 规则配置 /rules
│   │   └── App.vue            # 顶栏导航
│   └── package.json
├── data/
│   └── .gitkeep
├── 风控监控系统设计_v5.html   # UI 原型（不修改）
└── DEMO_GUIDE.md             # 推荐演示路径
```

---

## 快速启动

### 前置依赖

```bash
# Python
python3 --version   # 需要 3.11+

# Node
node --version     # 需要 18+
npm --version
```

### 1. 安装后端依赖

```bash
cd backend
pip install -r requirements.txt
```

### 2. 初始化数据库（仅首次或需重置时）

```bash
cd backend
python3 init_db.py
```

输出示例：
```
Initializing database...
Tables created successfully:
  - monitor_object
  - alert_rule_config
  - metric_result
  - alert_event
Database initialization complete.
```

### 3. 导入 Seed 数据（mock / demo）

```bash
cd backend
python3 seed/seed_data.py
```

> **数据说明**：seed 数据中的阈值（P0/P1 临界值）均为 mock 示例，不代表正式业务阈值。规则配置中包含 `remark: "MOCK"` / `"demo"` / `"pending_confirmation"` 标注。

输出示例：
```
=== Phase 1 Seed ===
  monitor_object:    12 rows
  alert_rule_config: 18 rows
  metric_result:     17 rows
```

### 4. 运行评估引擎（生成预警事件）

```bash
# 评估 2025-05-07 的数据（与 seed 数据日期一致）
curl -X POST "http://localhost:8000/api/v1/evaluate/run?stat_date=2025-05-07"

# 或在浏览器访问（触发 AlertCenterPage 时会自动调用）
```

此步骤调用 `POST /api/v1/evaluate/run`，执行：
1. 从 `metric_result` 读取当日数据
2. 通过 `RuleRegistry` 匹配最优规则
3. 通过 `LightweightRuleEvaluator` 计算等级
4. 通过 `alert_generator` 生成 `alert_event`（含 Dedup）
5. 通过 `suppressor` 执行父级压制

### 5. 启动后端 API

```bash
cd backend
uvicorn app.main:app --reload --port 8000
```

- API 地址：`http://localhost:8000`
- API 文档：`http://localhost:8000/docs`（FastAPI Auto-generated）
- 健康检查：`http://localhost:8000/api/v1/health`

### 6. 启动前端

```bash
cd frontend
npm install          # 仅首次
npm run dev
```

- 前端地址：`http://localhost:5173`
- Vite 代理：`/api/*` → `http://localhost:8000`（无需 CORS 配置）

---

## 页面说明

| 路径 | 页面 | 说明 |
|------|------|------|
| `/alerts` | 预警中心 | 展示 P0/P1 预警列表、详情、KPI 卡片、子级事件 |
| `/query` | 监控查询 | 展示监控对象列表、趋势图（1d/7d/14d）、历史预警 |
| `/rules` | 规则配置 | 规则列表、生效规则反查（human-readable trace） |

---

## API 路由清单（11 条）

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/health` | 健康检查 |
| GET | `/api/v1/alerts/center` | 预警中心列表 |
| GET | `/api/v1/alerts/{event_id}` | 预警详情 |
| GET | `/api/v1/alerts/{event_id}/children` | 子级预警 |
| GET | `/api/v1/objects` | 监控对象列表 |
| GET | `/api/v1/objects/{type}/{code}` | 对象详情 |
| GET | `/api/v1/objects/{type}/{code}/trend` | 趋势数据 |
| GET | `/api/v1/objects/{type}/{code}/alerts` | 对象历史预警 |
| GET | `/api/v1/rules` | 规则列表 |
| GET | `/api/v1/rules/effective` | 生效规则反查 |
| GET | `/api/v1/dimensions/options` | 维度下拉选项 |
| POST | `/api/v1/evaluate/run` | 触发评估引擎 |

所有 API 返回统一 Envelope：`{ "code": 0, "message": "ok", "data": {...} }`

---

## 运行测试

```bash
# 后端测试（Phase 1 + Phase 2 + Phase 3）
cd backend
python3 -m pytest tests/test_phase1.py tests/test_phase2.py tests/test_phase3_api.py -v

# 前端 TypeScript 检查
cd frontend
npm run build
```

---

## 系统架构

```
┌─────────────┐     ┌──────────────┐     ┌──────────────────────────┐
│  Frontend   │────▶│  FastAPI     │────▶│  SQLite                  │
│  Vue 3      │     │  (Phase 3)   │     │  ─ monitor_object        │
│  ECharts    │     │              │     │  ─ metric_result         │
└─────────────┘     │  /alerts/*   │     │  ─ alert_rule_config    │
                    │  /objects/*  │     │  ─ alert_event           │
                    │  /rules/*    │     └──────────────────────────┘
                    │  /evaluate   │              ▲
                    └──────────────┘              │
                           │                     │
                    ┌──────▼──────────────────────┴────┐
                    │  Evaluator (Phase 2)              │
                    │  ─ RuleRegistry 优先级匹配        │
                    │  ─ LightweightRuleEvaluator       │
                    │  ─ alert_generator (Dedup)       │
                    │  ─ suppressor (父级压制)           │
                    └──────────────────────────────────┘
```

---

## 数据说明

### Mock 数据分布

| 表 | 行数 | 说明 |
|----|------|------|
| `monitor_object` | 12 | feature / model_score / rule 三类对象 |
| `metric_result` | 17 | 2025-05-07 的 PSI / AUC 等指标 |
| `alert_rule_config` | 18 | global / country / object 三级规则 |
| `alert_event` | 0→N | evaluate/run 后生成 |

### 阈值说明

当前阈值（如 PSI P1≥0.10 / P0≥0.25）均为 **MOCK 示例**，未经业务确认。
所有规则 `remark` 字段均标注了数据状态（`MOCK` / `demo` / `pending_confirmation`）。

---

## 已知限制

- 评估引擎为内存计算，不接 Drools
- 数据存储为 SQLite，不接 ClickHouse
- 所有页面为只读展示，不做在线规则编辑
- ECharts chunk 较大（1.2MB），可通过 dynamic import 优化
