# 风控监控中心 — 项目完整状态文档

> 生成日期：2026-05-13
> 用途：供新接手的 AI 或开发者快速了解项目现状和开发进度
> 定位：本地 demo / 原型验证阶段，**不是生产系统**

---

## 一、项目基本信息

| 项目 | 内容 |
|------|------|
| 项目名 | 风控监控中心 |
| 当前分支 | `master` |
| 定位 | Demo / 原型验证，数据均为 mock |
| 数据声明 | 所有 metric_result / alert_rule_config 阈值均为 mock，不代表业务口径 |

---

## 二、技术栈

| 层级 | 技术 |
|------|------|
| 后端 | Python 3.11+, FastAPI, SQLAlchemy 2.x async, aiosqlite |
| 数据库 | SQLite（文件 `data/rm_monitor.db`） |
| 前端 | Vue 3, Vite, TypeScript, Axios, ECharts |
| 测试 | pytest + httpx ASGITransport |

**未接入：ClickHouse, Drools, Alembic, Redis, Kong**

---

## 三、目录结构

```
rm_monitor/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI 入口，挂载 /api/v1 前缀
│   │   ├── database.py          # 异步 SQLite engine & session
│   │   ├── models.py            # 4 张表 ORM 模型
│   │   ├── routers/
│   │   │   ├── alerts.py        # /alerts/center, /alerts/{id}, /alerts/{id}/children
│   │   │   ├── objects.py      # /objects, /objects/{type}/{code}, /objects/{type}/{code}/trend, /objects/{type}/{code}/alerts
│   │   │   ├── rules.py         # /rules, /rules/effective
│   │   │   ├── misc.py          # /dimensions/options, /evaluate/run
│   │   │   └── health.py        # /health
│   │   └── services/
│   │       └── detail_builder.py  # KPI 卡构建、分布图选择
│   ├── evaluator/               # 规则引擎（内存计算，非 Drools）
│   │   ├── rule_registry.py    # 优先级匹配：object > country > global
│   │   ├── direction_handlers.py  # 阈值方向判断
│   │   ├── evaluator.py      # 单条指标评估
│   │   ├── alert_generator.py # alert_event 生成 + dedup key
│   │   ├── suppressor.py      # 父子级聚合压制
│   │   └── run_batch.py      # 批量评估入口（country 参数已支持）
│   ├── seed/
│   │   ├── seed_data.py        # 主 seed 入口（country 已支持 NG）
│   │   └── ...
│   └── tests/                  # 91 个测试（phase1/2/3）
├── frontend/
│   ├── src/
│   │   ├── api/
│   │   │   ├── client.ts        # Axios base，country interceptor 在此
│   │   │   ├── alerts.ts
│   │   │   ├── objects.ts
│   │   │   ├── rules.ts
│   │   │   ├── dimensions.ts
│   │   │   └── types.ts
│   │   ├── stores/
│   │   │   └── country.ts       # Country Context（响应式，localStorage 持久化）
│   │   ├── router/
│   │   │   └── index.ts         # 3 条路由：/alerts, /query, /rules
│   │   ├── styles/
│   │   │   └── prototype.css     # 全局样式（KPI 4列响应式、页面滚动等）
│   │   ├── views/
│   │   │   ├── AlertCenterPage.vue   # 预警看板
│   │   │   ├── MonitorQueryPage.vue  # 监控查询
│   │   │   └── RuleConfigPage.vue   # 规则配置
│   │   ├── App.vue               # 顶栏 + 国家下拉
│   │   └── main.ts
│   └── package.json
└── docs/
    └── clickhouse_integration_assessment.md  # CH 接入评估（未实施）
```

---

## 四、最近完成的功能（Country Context）

### 4.1 目标

支持外部系统传入 `?country=NG/ID/BD`，前端读取并：
1. 顶部国家下拉显示当前国家
2. API 请求自动带 country 参数
3. 页面根据 country 刷新数据
4. localStorage 持久化国家选择

### 4.2 已完成的前端文件

#### `frontend/src/stores/country.ts`（新建）

```typescript
export const currentCountry = ref<string>(_read())  // 响应式
export function setCountry(code: string): void   // 写入 + 持久化
export function initCountryFromUrl(): void       // 从 URL 读取并覆盖
```

- `ALLOWED = ['NG', 'ID', 'BD']`，非法值回退 NG
- `localStorage key = 'selected_country'`
- 优先级：URL ?country → localStorage → 默认 NG
- `initCountryFromUrl()` 在 App.vue setup 调用

#### `frontend/src/api/client.ts`（修改）

```typescript
// Request interceptor
const hasCountryParam = Object.prototype.hasOwnProperty.call(params, 'country')
if (!hasCountryParam) {
  config.params = { ...params, country: currentCountry.value }
}
```

- 用 `hasOwnProperty` 判断调用方是否**显式传递**了 country
- 显式传递 `country=''`（如 getRules）不会被覆盖
- 显式传递 `country='NG'` 不会被覆盖
- 未传 country 的 API 自动补充当前国家

#### `frontend/src/App.vue`（修改）

- 顶栏右侧新增国家下拉 `<select class="country-select">`
- `initCountryFromUrl()` 在 setup 顶层同步执行

#### `AlertCenterPage.vue`（修改）

- 删除 `const CURRENT_COUNTRY = 'NG'`
- 删除 `country: CURRENT_COUNTRY` 传参（拦截器自动补充）
- 新增 `watch(currentCountry, () => { selectedEventId = null; detail = null; loadCenter() })`

#### `MonitorQueryPage.vue`（修改）

- 删除 `const CURRENT_COUNTRY = 'NG'`
- 删除所有 API 调用的 `country: CURRENT_COUNTRY`
- 新增 `watch(currentCountry, () => { selectedObject = null; detail = null; loadObjects() })`

#### `frontend/src/api/rules.ts`（修改）

```typescript
// getRules 显式传 country='' 阻止拦截器注入
client.get('/rules', { params: { country: '', ...params } })
```

- `getRules()` 通过显式 `country=''` 保证 `/rules` 始终全量查询
- `getEffectiveRule()` 不改，自动带当前国家

### 4.3 后端 country 支持（已在本轮之前完成）

**`backend/app/routers/misc.py`**

- `GET /dimensions/options` — 新增 `country` 参数，维度下拉按国家过滤
- `POST /evaluate/run` — 新增 `country` 参数，`run_batch` 支持 country 过滤
- 所有维度值（scene/os/cg/app_id/channel）统一排除 `None` 和 `"ALL"`

**`backend/app/routers/objects.py`**

- `GET /objects/{type}/{code}/alerts` — 新增 `country` 参数
- `GET /objects/{type}/{code}` — `latest_alerts` 子查询新增 country 过滤

**`backend/evaluator/run_batch.py`**

- `run_batch(stat_date, session, granularity, country)` — country 过滤 MetricResult
- 返回值新增 `country` 字段

**country 语义规范：**

| 输入 | 规范化 | SQL 过滤 | 返回 |
|------|--------|---------|------|
| `None` / `""` / `"ALL"` | `None` | 不过滤（全量） | `"ALL"` |
| `"NG"` / `"ng"` | `"NG"` | `WHERE country = 'NG'` | `"NG"` |
| `"XX"`（不支持） | `"XX"` | `WHERE country = 'XX'`（空结果） | `"XX"` |

---

## 五、前端页面结构

### 5.1 页面路由

| 路径 | 页面文件 | 说明 |
|------|---------|------|
| `/alerts` | AlertCenterPage.vue | 预警看板 |
| `/query` | MonitorQueryPage.vue | 监控查询 |
| `/rules` | RuleConfigPage.vue | 规则配置（只读） |

### 5.2 KPI 卡片布局

**CSS 文件：** `frontend/src/styles/prototype.css`

```css
.summary-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
@media (max-width: 1100px) { grid-template-columns: repeat(3, ...); }
@media (max-width: 900px)  { grid-template-columns: repeat(2, ...); }
@media (max-width: 600px)  { grid-template-columns: 1fr; }
```

- 桌面端一行 4 个 KPI 卡（feature/model_score 通用）
- `.feature-kpi-row` 强制 3 列已被删除

### 5.3 页面滚动结构

| 页面 | 左侧面板 | 右侧面板 |
|------|---------|---------|
| `/alerts` | `.target-list` 独立滚动 | `.right-panel` 独立滚动 |
| `/query` | `.query-results` 独立滚动 | `.right-panel` 独立滚动 |
| `/rules` | 页面整体 `overflow-y:auto` | — |

关键 CSS 规则：
- `.page` 作为 flex column 容器占满 `.content`
- `.main-layout` 用 `align-items:stretch` 让左右面板填满高度
- `.left-panel` 设置 `min-height:0; overflow:hidden` 使内部滚动区域生效

---

## 六、后端 API 完整清单

| 方法 | 路径 | country 参数 |
|------|------|------------|
| GET | `/api/v1/health` | — |
| GET | `/api/v1/alerts/center` | ✅ 可选 |
| GET | `/api/v1/alerts/{event_id}` | 内部隐含 |
| GET | `/api/v1/alerts/{event_id}/children` | — |
| GET | `/api/v1/objects` | ✅ 可选 |
| GET | `/api/v1/objects/{type}/{code}` | ✅ 可选 |
| GET | `/api/v1/objects/{type}/{code}/trend` | ✅ 可选 |
| GET | `/api/v1/objects/{type}/{code}/alerts` | ✅ 可选（新增） |
| GET | `/api/v1/rules` | ✅ 显式 `country=''` 保证全量 |
| GET | `/api/v1/rules/effective` | ✅ 可选 |
| GET | `/api/v1/dimensions/options` | ✅ 可选（新增） |
| POST | `/api/v1/evaluate/run` | ✅ 可选（新增） |

---

## 七、数据库模型

### 7.1 表结构

**4 张核心表：`monitor_object`、`alert_rule_config`、`metric_result`、`alert_event`**

所有表均有 `country` 字段，默认值 `"ALL"`。

| 表 | 说明 |
|---|---|
| `monitor_object` | 监控对象（feature/model_score/rule），country 标识归属 |
| `alert_rule_config` | 规则配置，支持 object/country/global 三级优先级 |
| `metric_result` | 每日指标结果（PSI/AUC/KS/缺失率等） |
| `alert_event` | 预警事件，含 dedup_key 和父子压制关系 |

### 7.2 规则优先级（已验证）

```
object > country > global
```

`evaluator/rule_registry.py` 中 `RULE_LEVEL_RANK = {"object": 3, "country": 2, "global": 1}`

### 7.3 聚合压制

```
ALL > app_id > app_id+channel
```

父级 P0 压制子级 P0/P1；父级 P1 压制子级 P1。

---

## 八、数据状态

### 8.1 Seed 数据

- **country 主要为 `NG`**，少量 `ID`，无 `BD` 数据
- `monitor_object` 12 条
- `metric_result` 当前约 211 条（2025-05-07 为主）
- `alert_rule_config` 当前约 21 条
- `alert_event` 数量取决于 evaluate/run 执行情况

### 8.2 已知污染

`test_obj / obj_* / dedup_obj_*` 存在历史测试残留，当前 API 会展示这些对象。**建议：重新 seed 并重新 evaluate 覆盖。**

---

## 九、最近 Git 提交

```
9881908 Refine alert KPI metrics and alert center layout
3fffce4 fix: remove date-info bar from alert list header
334d3ec feat: alert detail polish — formatting, VIF seed, model_score distribution chart
b0030db feat: left panel grouping + tab counts fix + model_score seed rebuild
7217302 feat: PSI 链路 + missing_rate 链路 + 多频率预警中心前端
```

---

## 十、快速启动

### 后端

```bash
cd backend
pip install -r requirements.txt
python3 init_db.py
python3 seed/seed_data.py
uvicorn app.main:app --reload --port 8000
```

### 前端

```bash
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

### 触发评估

```bash
# 当前国家（默认 NG）
curl -X POST "http://localhost:8000/api/v1/evaluate/run?stat_date=2025-05-07&granularity=1d"

# 指定国家
curl -X POST "http://localhost:8000/api/v1/evaluate/run?stat_date=2025-05-07&granularity=1d&country=NG"
```

### 测试

```bash
cd backend
python3 -m pytest tests/ -x -q --ignore=tests/test_phase1.py  # test_phase1 有 fixture 问题

cd frontend
npm run build
```

---

## 十一、待完成事项

| 优先级 | 事项 | 说明 |
|--------|------|------|
| 高 | 清理 demo DB 历史污染 | `test_obj` 等测试数据残留 |
| 高 | /rules 页面 country 行为明确 | 目前 `getRules` 用 `country=''` 全量，是否需要 country 过滤？ |
| 中 | ID / BD 国家 seed 数据 | 当前 NG 为主，其他国家无数据 |
| 中 | 页面与原型细节对齐 | 左列表格、原型差异仍在 |
| 低 | ClickHouse 接入 | 未开始 |
| 低 | Alembic 数据库迁移 | 未开始 |
| 低 | 生产化（多环境配置、权限） | 未开始 |

---

## 十二、关键文件索引

### 前端
| 文件 | 作用 |
|------|------|
| `stores/country.ts` | Country Context（响应式 store） |
| `api/client.ts` | Axios base + country interceptor |
| `App.vue` | 顶栏 + 国家下拉 + initCountryFromUrl() |
| `AlertCenterPage.vue` | 预警看板（watch country 刷新） |
| `MonitorQueryPage.vue` | 监控查询（watch country 刷新） |
| `RuleConfigPage.vue` | 规则配置（country='' 全量查询） |
| `styles/prototype.css` | 全局样式（KPI 4列、滚动隔离） |

### 后端
| 文件 | 作用 |
|------|------|
| `evaluator/run_batch.py` | 批量评估（country 参数） |
| `evaluator/rule_registry.py` | 规则优先级匹配 |
| `routers/misc.py` | dimensions/options + evaluate/run（country） |
| `routers/objects.py` | objects alerts + latest_alerts（country） |
| `routers/alerts.py` | alerts center + detail |
| `services/detail_builder.py` | KPI 卡构建、分布图选择 |
| `models.py` | SQLAlchemy ORM（country 字段全部存在） |
| `seed/seed_data.py` | Demo 数据 seed |

---

## 十三、禁止事项（踩过的坑）

1. **不要**把 `country=ALL` 当成用户可选国家 — 后端会将 ALL 视为全量
2. **不要**让前端传 ClickHouse 表名 — 只传 country，后端用配置映射
3. **不要**在 `evaluator/run_batch` 里过滤 country 时传入未经 `_normalize_country` 处理的值
4. **不要**把 scene/os/customer_group 维度值中出现 "ALL" 当 bug — "ALL" 是这些维度的默认值（表示"全部"）
5. **不要**直接删 `test_phase1.py` — 虽然有 fixture 问题，但其他 90 个测试有效
