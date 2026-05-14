# ClickHouse Mock Source Data

本文档说明本地 ClickHouse 模拟上游表的用途、结构、初始化方式和验证查询。

## 目的

当前 Demo 主链路仍使用 SQLite seed/mock 数据。为了在正式接入生产 ClickHouse 前验证数据接入路径，需要先建立一张本地 ClickHouse 上游宽表，模拟生产规范中的 `udp.feature_{bid}`。

本阶段只提供 mock source，不替换现有 `/alerts`、`/query`、RuleEvaluator 或 SQLite 链路。后续后端 Adapter 可以从这张表读取数据，再转换为 `MetricResultDTO` 或写入统一结果层 `metric_result`。

## 表结构

初始化 SQL 会创建：

- database: `udp`
- table: `udp.feature_id01`
- SQL: `infra/clickhouse/init_feature_id01.sql`

表结构贴近生产规范：

- 基础字段：`entity_id`、`ds`、`scene`、`segment`、`request_id`、`created_at`
- 动态特征列：`app_count`、`app_loan_count`、`sms_loan_related`、`risk_score_model`、`credit_score`、`device_is_rooted`
- 规则命中列：`rule__underage_reject`、`rule__high_risk_reject`、`rule__model_high_risk`、`rule__approve`
- FlowVars：`flow__adjusted_risk`、`flow__reject_count`
- 实验分组：`exp__risk_model_ab`
- 引擎：`MergeTree`
- 分区：`toYYYYMM(ds)`
- 排序键：`(ds, scene, entity_id)`
- TTL：`ds + INTERVAL 180 DAY`

本地额外增加了 `os`、`app_id`、`channel` 三个字段。原因是当前 Demo 使用 `scene / os / customer_group / app_id / channel` 表达限定口径和定位维度，而生产 DDL 当前只明确了 `scene` 和 `segment`。本地 mock 先补齐这些字段，用于验证现有维度逻辑。后续接入真实生产表时，需要确认这些字段是否存在，或由哪个上游字段映射。

维度语义：

- `scene`、`os`、`customer_group` 是限定口径，用于定义当前指标统计的业务样本范围
- `app_id`、`channel` 是定位维度，用于定位异常发生在哪个 App 或渠道
- `app_id`、`channel` 后续可用于验证 `ALL -> app_id -> app_id + channel` 的父级聚合路径
- 当前 ClickHouse mock 表不直接存储 `customer_group` 字段，使用 `segment` 映射为当前系统的 `customer_group`

## 维度映射

- `country`：来自前端 Country Context / 后端 country_config，不要求来自 ClickHouse 表字段
- `bid`：由 country_config 映射，本地临时约定 `country = ID -> bid = id01 -> table = udp.feature_id01`
- `table`：由后端白名单解析为 `udp.feature_id01`
- `scene`：来自 ClickHouse `scene`
- `customer_group`：由 ClickHouse `segment` 映射
- `os`：来自本地 mock 字段 `os`
- `app_id`：来自本地 mock 字段 `app_id`
- `channel`：来自本地 mock 字段 `channel`
- `object_code`：动态特征列名，例如 `credit_score`
- `metric_code`：后端 Adapter/Calculator 计算出的指标名，例如 `missing_rate`
- `stat_date`：来自 `ds`
- `sample_count`：来自 `count()`
- `current_value`：来自聚合计算结果

`feature_id01` 可以在本地临时作为 ID 国家/业务线的 mock 表。正式接入时不要让前端传 ClickHouse 表名，应由后端配置完成 `country -> bid -> table` 白名单映射。

`exp__risk_model_ab` 保留为生产 `exp__` 前缀字段示例，用于模拟 ExecutionLog.Experiment。它不是当前风控预警主链路的验收重点，只要求全局存在 A/B 两组，不要求每个细粒度维度组合下都具备 A/B 对照。

父级聚合验证可基于同一组限定口径逐层聚合：

- 整体父级：不按 `app_id`、`channel` 分组，在结果 DTO 中表达为 `app_id = ALL, channel = ALL`
- App 级父级：按 `app_id` 分组，在结果 DTO 中表达为 `app_id = app_174, channel = ALL`
- App + 渠道子级：按 `app_id`、`channel` 分组，在结果 DTO 中表达为 `app_id = app_174, channel = FB`

这些 `ALL` 是后端聚合结果层的表达，不要求 ClickHouse 原始表写入 `ALL`。

## 模拟数据

SQL 使用 `numbers(22680)` 生成模拟数据，共 22,680 行，覆盖：

- 7 天日期：`2026-05-01` 至 `2026-05-07`
- scene：`pre_credit`、`approval`、`credit`
- segment：`new`、`old`、`repeat`
- os：`iOS`、`Android`
- app_id：`app_174`、`app_175`、`app_176`
- channel：`FB`、`GG`、`organic`

数据可支持以下本地查询验证：

- `credit_score` 缺失率
- `credit_score` 分布
- `risk_score_model` 均值、标准差、偏度
- `rule__approve` approval_rate
- `rule__high_risk_reject` hit_rate
- `exp__risk_model_ab` A/B 分组对比
- `scene / segment / os / app_id / channel` 多维口径聚合

暂时不能真实计算：

- AUC / KS / Lift：当前表没有 label / y_true / 是否逾期 / 是否坏账
- PSI：还需要 baseline distribution，或明确 current / baseline 窗口，后续可通过基准分布表或历史窗口补齐

## 初始化方式

使用 clickhouse-client：

```bash
clickhouse-client --multiquery < infra/clickhouse/init_feature_id01.sql
```

使用 HTTP 8123：

```bash
curl -sS 'http://localhost:8123/?multiquery=1' --data-binary @infra/clickhouse/init_feature_id01.sql
```

## 验证查询

检查行数和日期范围：

```sql
SELECT
    count() AS rows,
    min(ds) AS min_ds,
    max(ds) AS max_ds
FROM udp.feature_id01;
```

验证维度覆盖：

```sql
SELECT
    uniqExact(scene) AS scenes,
    uniqExact(segment) AS segments,
    uniqExact(os) AS os_count,
    uniqExact(app_id) AS apps,
    uniqExact(channel) AS channels
FROM udp.feature_id01;
```

计算 `credit_score` 缺失率：

```sql
SELECT
    ds,
    scene,
    segment AS customer_group,
    os,
    app_id,
    channel,
    count() AS sample_count,
    countIf(isNull(credit_score)) / count() AS missing_rate
FROM udp.feature_id01
GROUP BY
    ds,
    scene,
    segment,
    os,
    app_id,
    channel
ORDER BY
    ds,
    scene,
    segment,
    os,
    app_id,
    channel
LIMIT 20;
```

生成 `credit_score` 分布：

```sql
SELECT
    intDiv(toInt32(credit_score), 50) * 50 AS bucket_start,
    count() AS sample_count
FROM udp.feature_id01
WHERE credit_score IS NOT NULL
GROUP BY bucket_start
ORDER BY bucket_start;
```

计算模型分均值、标准差和偏度：

```sql
SELECT
    ds,
    scene,
    segment AS customer_group,
    avg(risk_score_model) AS mean,
    stddevSamp(risk_score_model) AS std,
    skewSamp(risk_score_model) AS skew
FROM udp.feature_id01
WHERE risk_score_model IS NOT NULL
GROUP BY
    ds,
    scene,
    segment
ORDER BY
    ds,
    scene,
    segment;
```

计算规则通过率和命中率：

```sql
SELECT
    ds,
    segment AS customer_group,
    app_id,
    channel,
    avg(rule__approve) AS approval_rate,
    avg(rule__high_risk_reject) AS high_risk_reject_hit_rate
FROM udp.feature_id01
WHERE scene = 'approval'
GROUP BY
    ds,
    segment,
    app_id,
    channel
ORDER BY
    ds,
    segment,
    app_id,
    channel;
```

验证 A/B 分组差异：

```sql
SELECT
    exp__risk_model_ab,
    count() AS sample_count,
    avg(risk_score_model) AS avg_risk_score,
    avg(rule__approve) AS approval_rate
FROM udp.feature_id01
WHERE scene = 'approval'
GROUP BY exp__risk_model_ab
ORDER BY exp__risk_model_ab;
```

验证 `ALL -> app_id -> app_id + channel` 聚合路径时，可以分别执行以下三类查询。

整体父级：

```sql
SELECT
    ds,
    scene,
    segment AS customer_group,
    os,
    count() AS sample_count,
    countIf(isNull(credit_score)) / count() AS missing_rate
FROM udp.feature_id01
GROUP BY
    ds,
    scene,
    segment,
    os
ORDER BY
    ds,
    scene,
    segment,
    os
LIMIT 20;
```

App 级父级：

```sql
SELECT
    ds,
    scene,
    segment AS customer_group,
    os,
    app_id,
    count() AS sample_count,
    countIf(isNull(credit_score)) / count() AS missing_rate
FROM udp.feature_id01
GROUP BY
    ds,
    scene,
    segment,
    os,
    app_id
ORDER BY
    ds,
    scene,
    segment,
    os,
    app_id
LIMIT 20;
```

App + 渠道子级：

```sql
SELECT
    ds,
    scene,
    segment AS customer_group,
    os,
    app_id,
    channel,
    count() AS sample_count,
    countIf(isNull(credit_score)) / count() AS missing_rate
FROM udp.feature_id01
GROUP BY
    ds,
    scene,
    segment,
    os,
    app_id,
    channel
ORDER BY
    ds,
    scene,
    segment,
    os,
    app_id,
    channel
LIMIT 20;
```

## 后续 Adapter 使用方式

下一阶段后端可以新增 ClickHouse client 和 probe API，先验证连接与白名单表解析，不替换现有主链路。

建议 Adapter 查询流程：

1. 从 Country Context 获取 `country`
2. 通过后端配置映射 `country -> bid -> table`
3. 校验 table 在白名单内，例如 `udp.feature_id01`
4. 按 `ds / scene / segment / os / app_id / channel` 聚合查询
5. 将 ClickHouse 聚合结果转换为 `MetricResultDTO`
6. 后续再选择实时送入 RuleEvaluator，或落入 `metric_result` 后进入现有规则链路

RuleEvaluator 不应直接散乱查询 ClickHouse 原始表，前端也不应感知 ClickHouse 底表名。

## Stage 2 Probe API

Stage 2 新增后端 ClickHouse HTTP client 和 probe API，用于验证后端能连接本地 ClickHouse mock source，并通过白名单完成 `country -> bid -> table` 映射。

Probe API 只用于连接验证和 mock source 预览，不替换现有 `/alerts`、`/query`、`/rules`、`/evaluate/run` 主链路，不写入 `metric_result`，不写入 `alert_event`。

当前白名单映射：

- `country = ID -> bid = id01 -> table = udp.feature_id01`

执行顺序：

1. 启动 ClickHouse
2. 执行 `infra/clickhouse/init_feature_id01.sql`
3. 启动 FastAPI
4. 调用 `GET /api/v1/clickhouse/probe/health`
5. 调用 `GET /api/v1/clickhouse/probe/table-summary?country=ID`
6. 调用 `GET /api/v1/clickhouse/probe/dimensions?country=ID`
7. 调用 `GET /api/v1/clickhouse/probe/metric-preview?country=ID`

默认连接配置通过环境变量读取：

- `CLICKHOUSE_HOST`，默认 `127.0.0.1`
- `CLICKHOUSE_PORT`，默认 `8123`
- `CLICKHOUSE_DATABASE`，默认 `udp`
- `CLICKHOUSE_USER`，默认 `default`
- `CLICKHOUSE_PASSWORD`，默认空
- `CLICKHOUSE_SECURE`，默认 `false`
- `CLICKHOUSE_TIMEOUT_SECONDS`，默认 `5`

ClickHouse 不可用时，FastAPI 仍可正常启动；只有调用 probe API 时才会尝试连接，并返回结构化错误。

## Stage 3 MetricResultDTO Preview

Stage 3 新增 `GET /api/v1/clickhouse/probe/metric-results-preview`，用于从 ClickHouse mock source 实时计算 `credit_score` 的 `missing_rate`，并返回逻辑层 `MetricResultDTO` 结构。

该接口只做实时 preview：

- 不写入 SQLite `metric_result`
- 不创建 ORM 记录
- 不写入 `alert_event`
- 不调用 RuleEvaluator
- 不触发 P0/P1
- 不替换 `/alerts`、`/query`、`/rules`、`/evaluate/run` 主链路

当前仅支持：

- `country = ID`
- `object_code = credit_score`
- `metric_code = missing_rate`
- `granularity = 1d`

默认请求示例：

```bash
curl 'http://127.0.0.1:8000/api/v1/clickhouse/probe/metric-results-preview?country=ID&object_code=credit_score&metric_code=missing_rate&granularity=1d&stat_date=2026-05-07'
```

返回结果包含三层聚合：

- `aggregation_level = ALL`，输出 `app_id = ALL`、`channel = ALL`
- `aggregation_level = app_id`，输出真实 `app_id`、`channel = ALL`
- `aggregation_level = app_id+channel`，输出真实 `app_id`、真实 `channel`

响应中的 `summary` 基于返回的 DTO items 在内存中统计聚合层级和维度覆盖，不改变 SQL、DTO 或主链路。

这些结果是实时计算结果，不代表系统历史上实际生成过预警。历史回溯、预警频率统计和告警快照落库需要后续单独设计。

Stage 3.1 扩展了 `risk_score_model` 的 model_score preview，当前支持 `metric_code = mean / std / skew`，分别对应 `avg(risk_score_model)`、`stddevSamp(risk_score_model)`、`skewSamp(risk_score_model)`。本阶段的 `object_code = risk_score_model` 只是 ClickHouse source column preview object；正式生产对象映射时，后续可能需要建立 `source_column = risk_score_model -> monitor_object.object_code = score_id_old / score_ng_old` 的配置映射。

## Stage 4 Realtime Alert Preview

Stage 4 新增 `GET /api/v1/clickhouse/probe/alert-preview`，用于验证 ClickHouse 实时生成的 `MetricResultDTO` 能否进入 RuleEvaluator 的纯判断逻辑，并返回内存级 `AlertPreviewDTO`。

当前仅支持：

- `country = ID`
- `object_code = credit_score`
- `metric_code = missing_rate`
- `granularity = 1d`

该接口会复用 Stage 3 的 `MetricResultDTO` 生成逻辑，读取 SQLite 中 active 的规则配置，并在内存中判断 `normal / no_rule / P0 / P1`。Preview suppression 也是纯内存处理，仅用于观察 `ALL -> app_id -> app_id+channel` 层级下父级预警是否会压制子级预警。

该接口仍然只是调试和阶段验收能力：

- 不写入 SQLite `metric_result`
- 不创建 `MetricResult` ORM 记录
- 不写入 `alert_event`
- 不创建 `AlertEvent` ORM 记录
- 不调用正式告警生成批处理
- 不替换 `/alerts` 主链路
- 返回结果不是历史预警快照

后续如果需要让 ID 的 ClickHouse 数据正式出现在 `/alerts`，需要单独设计 `MetricResultDTO -> RuleEvaluator -> alert_event` 的落库批次、去重、压制、回溯和查询口径。

## Stage 4.1 P0/P1 Preview Demo

Stage 4.1 在 `GET /api/v1/clickhouse/probe/alert-preview` 上增加受控演示参数：

```bash
curl 'http://127.0.0.1:8000/api/v1/clickhouse/probe/alert-preview?country=ID&object_code=credit_score&metric_code=missing_rate&granularity=1d&stat_date=2026-05-07&demo_mode=force_missing_rate_alert'
```

`demo_mode = force_missing_rate_alert` 只用于阶段汇报时演示 P0/P1 preview 和纯内存 preview suppression。它会先复用 ClickHouse 生成的 `MetricResultDTO`，再在内存中复制并改写少量 DTO 的 `current_value`，构造 P1、P0、父级压制和 independent child 示例。

该模式有明确边界：

- 不代表 ClickHouse 原始表中的真实异常
- 不修改 ClickHouse 原始数据
- 不写入 SQLite `metric_result`
- 不写入 `alert_event`
- 不修改规则阈值
- 不影响 `/alerts` 主链路
- 返回结果不是历史预警快照

Demo 响应会显式返回 `demo_mode`、`simulated = true`、`not_from_raw_clickhouse = true`；被改写的 DTO 也会在 `extra_json` 中标记 `simulated = true` 和 `original_current_value`。
