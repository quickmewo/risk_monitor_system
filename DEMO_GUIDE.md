# 推荐演示路径 (DEMO_GUIDE)

本文档为 **汇报 / 演示 / 客户沟通** 提供标准演示路径推荐。

> **前置条件**：确保已完成 README 中的「快速启动」全部步骤，包括 `seed_data.py` 和 `evaluate/run`。

---

## 推荐演示流程（全程约 10 分钟）

### Step 0：系统概览（1 分钟）

打开浏览器，访问 `http://localhost:5173/alerts`

展示内容：
- 顶部导航：预警中心 / 深入查询分析 / 规则配置
- 4 张 KPI 卡片：监控目标数、P0 异常数、P1 警告数、预警总数
- 左侧预警列表（按 P0→P1 排序）
- 日期选择器（当前默认 2025-05-07）

**讲解要点**：
> "系统每日自动评估所有监控对象的指标，根据规则引擎计算出预警等级，P0 为紧急异常，P1 为需关注警告。"

---

### Step 1：预警中心 — 查看 P0 事件（2 分钟）

在左侧列表点击一个 **P0** 预警（红点），如 `psi` / `credit_score`。

展示右侧详情区：
1. **KPI 指标卡**：当前值 / 基准值 / 变化量 / 变化率（后端返回，前端原样展示）
2. **阈值说明**：P1≥0.10, P0≥0.25（后端返回的 `threshold_text`）
3. **原因说明**：后端计算出的 `reason_text`
4. **匹配规则**：后端返回的 `matched_rule` 名称、等级、方向
5. **维度信息**：app_id / channel / scene 等维度 chips

**讲解要点**：
> "点击任意预警后，右侧展示完整详情。注意：预警等级（P0/P1）、阈值、原因全部由**后端规则引擎**计算返回，前端不做任何判断。"

---

### Step 2：预警中心 — 查看子级压制（2 分钟）

找一个 **has_children=true** 的预警（如某个 app_id 聚合事件），点击展开子级。

展示：
- 子级事件列表（aggregation_level 细化）
- 被压制的子级事件（`suppressed_by_event_id` 非空）
- **independent_child_note**：当 P1 父级压制不住 P0 子级时，显示"独立子级"标注

**讲解要点**：
> "系统支持**父级聚合压制**：高聚合层级（如 ALL）的预警会自动压制低聚合层级（如 app_id）的子级事件，避免重复告警。但如果子级是 P0 而父级是 P1，系统会保留 P0 子级并标注'独立子级'。"

---

### Step 3：监控查询 — 趋势图（2 分钟）

切换顶部导航到 **深入查询分析**。

1. 在左侧列表选择 `score_ng_old`（模型分对象）
2. 查看右侧 **趋势图**，观察 ECharts 折线
3. 切换粒度：**1d → 7d → 14d**，观察数据窗口变化

展示右侧详情：
- `latest_status`：后端返回的最新预警等级
- `kpi_cards`：各指标当前值和状态
- `latest_metrics`：详细指标列表
- `alert_history`：历史预警记录

**讲解要点**：
> "在监控查询页，可以查看任意对象的指标趋势，支持 1 天、7 天、14 天三种粒度。所有状态标签（normal / P0 / P1 / display_only / pending）均由后端返回，前端只负责渲染。"

---

### Step 4：规则配置 — 生效规则反查（2 分钟）

切换顶部导航到 **规则配置**。

1. 上方筛选栏可按规则等级 / 对象类型 / 状态 / 关键字过滤
2. 滚动查看规则列表，了解规则结构
3. **使用生效规则反查**（页面顶部工具栏）：
   - object_type: `model_score`
   - object_code: `score_ng_old`
   - metric_code: `auc`
   - 点击"查询"

展示返回结果：
- `matched`：命中的具体规则（如 object-level override）
- `candidates`：候选规则列表
- `trace`：human-readable 匹配过程说明

**讲解要点**：
> "规则配置页展示了系统中所有配置规则。最有价值的功能是**生效规则反查**：输入任意对象和指标，系统会告诉我们它命中了哪条规则、匹配优先级是怎样的。这是调试和业务对齐的重要工具。"

---

### Step 5：核心架构总结（1 分钟）

切换回 `/alerts` 页面，快速展示：

1. **后端 API 层**（浏览器 Network 面板）：
   - `GET /api/v1/alerts/center`
   - `GET /api/v1/alerts/{event_id}`
   - `GET /api/v1/rules/effective`

2. **强调前端职责**：
   - 前端**只调用 API**，不计算 P0/P1
   - 前端**不写死阈值**
   - 前端**不实现压制逻辑**
   - 所有判断由后端 `RuleRegistry` + `LightweightRuleEvaluator` 完成

3. **展示 evaluate/run**（可选）：
   ```bash
   curl -X POST "http://localhost:8000/api/v1/evaluate/run?stat_date=2025-05-07"
   ```

---

## 演示备选路径

如果时间充裕或听众感兴趣，可以补充以下内容：

### 备选 A：观察 Dedup 幂等性

1. 在 `/alerts` 页面连续点击"重新评估"按钮 2-3 次
2. 观察：`generated_count` 第一次 > 0，后续均为 0
3. 讲解：**同一 batch_id 相同 Dedup Key 的事件不会重复创建**

### 备选 B：展示 display_only 和 pending 规则

1. 在 `/query` 页面选择 `score_ng_old` 对象
2. 观察 `latest_status` 可能是 `display_only` 或 `pending`
3. 讲解：**某些指标仅做展示，不触发告警；某些指标待后续规则确认**

### 备选 C：对象详情钻取

1. 在 `/query` 页面选择 `credit_score`（特征）
2. 查看其 `kpi_cards` 和 `latest_metrics`
3. 讲解：**不同对象类型（feature / model_score / rule）展示不同的指标**

---

## 注意事项

- **数据均为 MOCK**：演示全程强调所有阈值和指标均为 demo 数据，不代表正式业务
- **不演示在线编辑**：当前系统为只读，不做规则新增/修改演示
- **网络面板可用**：汇报时可打开浏览器 DevTools Network 面板，展示 API 调用链路
- **数据一致性**：评估引擎依赖 `metric_result` 中的 `stat_date`，确保 seed 后立即执行 `evaluate/run`
