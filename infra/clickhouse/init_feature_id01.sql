CREATE DATABASE IF NOT EXISTS udp;

DROP TABLE IF EXISTS udp.feature_id01;

CREATE TABLE udp.feature_id01
(
    entity_id UInt64,
    ds Date,
    scene LowCardinality(String),
    segment LowCardinality(String),
    request_id String,

    os LowCardinality(String),
    app_id LowCardinality(String),
    channel LowCardinality(String),

    app_count Nullable(Int64),
    app_loan_count Nullable(Int64),
    sms_loan_related Nullable(Int64),
    risk_score_model Nullable(Float64),
    y_label Nullable(UInt8),
    credit_score Nullable(Float64),
    device_is_rooted Nullable(UInt8),

    rule__underage_reject Nullable(UInt8),
    rule__high_risk_reject Nullable(UInt8),
    rule__model_high_risk Nullable(UInt8),
    rule__approve Nullable(UInt8),

    flow__adjusted_risk Nullable(Float64),
    flow__reject_count Nullable(Int64),

    exp__risk_model_ab Nullable(String),

    created_at DateTime64(3)
)
ENGINE = MergeTree()
PARTITION BY toYYYYMM(ds)
ORDER BY (ds, scene, entity_id)
TTL ds + INTERVAL 180 DAY;

INSERT INTO udp.feature_id01
(
    entity_id,
    ds,
    scene,
    segment,
    request_id,
    os,
    app_id,
    channel,
    app_count,
    app_loan_count,
    sms_loan_related,
    risk_score_model,
    y_label,
    credit_score,
    device_is_rooted,
    rule__underage_reject,
    rule__high_risk_reject,
    rule__model_high_risk,
    rule__approve,
    flow__adjusted_risk,
    flow__reject_count,
    exp__risk_model_ab,
    created_at
)
SELECT
    toUInt64(100000000 + number) AS entity_id,
    addDays(toDate('2026-05-01'), ds_idx) AS ds,
    scene,
    segment,
    concat('req_id01_', toString(number)) AS request_id,
    os,
    app_id,
    channel,
    if(number % 23 = 0, CAST(NULL, 'Nullable(Int64)'), CAST(3 + number % 42, 'Nullable(Int64)')) AS app_count,
    if(number % 29 = 0, CAST(NULL, 'Nullable(Int64)'), CAST(number % 18, 'Nullable(Int64)')) AS app_loan_count,
    if(number % 31 = 0, CAST(NULL, 'Nullable(Int64)'), CAST(number % 27, 'Nullable(Int64)')) AS sms_loan_related,
    if(
        number % 37 = 0,
        CAST(NULL, 'Nullable(Float64)'),
        CAST(0.08 + ((number * 17) % 900) / 1000 + if(segment = 'old', 0.04, 0) + if(channel = 'FB', 0.03, 0), 'Nullable(Float64)')
    ) AS risk_score_model,
    if(
        number % 37 = 0,
        CAST(NULL, 'Nullable(UInt8)'),
        CAST(
            toUInt8(
                (cityHash64(toUInt64(100000000 + number), concat('req_id01_', toString(number))) % 10000) / 10000.0
                < least(
                    0.95,
                    greatest(
                        0.05,
                        0.05 + 0.75 * (0.08 + ((number * 17) % 900) / 1000 + if(segment = 'old', 0.04, 0) + if(channel = 'FB', 0.03, 0))
                    )
                )
            ),
            'Nullable(UInt8)'
        )
    ) AS y_label,
    multiIf(
        ds_idx = 6
            AND scene = 'approval'
            AND segment = 'old'
            AND os = 'iOS'
            AND NOT (app_id = 'app_176' AND channel = 'organic' AND sample_idx >= 13),
        CAST(NULL, 'Nullable(Float64)'),
        ds_idx = 6
            AND scene = 'approval'
            AND segment = 'new'
            AND os = 'Android'
            AND (
                (
                    app_id = 'app_175'
                    AND NOT (channel = 'organic' AND sample_idx >= 18)
                )
                OR (
                    app_id != 'app_175'
                    AND NOT (channel = 'organic' AND sample_idx >= 14)
                )
            ),
        CAST(NULL, 'Nullable(Float64)'),
        number % 100 < if(app_id = 'app_174' AND channel = 'FB' AND segment = 'old', 18, 7),
        CAST(NULL, 'Nullable(Float64)'),
        CAST(320 + ((number * 13) % 520) + if(segment = 'old', 25, 0) - if(channel = 'organic', 20, 0), 'Nullable(Float64)')
    ) AS credit_score,
    if(number % 41 = 0, CAST(NULL, 'Nullable(UInt8)'), CAST(toUInt8(number % 17 = 0), 'Nullable(UInt8)')) AS device_is_rooted,
    if(scene = 'approval', CAST(toUInt8(number % 97 = 0), 'Nullable(UInt8)'), CAST(NULL, 'Nullable(UInt8)')) AS rule__underage_reject,
    if(
        scene = 'approval',
        CAST(
            toUInt8(
                number % 37 != 0
                AND (
                    (
                        0.08 + ((number * 17) % 900) / 1000 + if(segment = 'old', 0.04, 0) + if(channel = 'FB', 0.03, 0)
                        >= if(channel = 'FB', 0.86, 0.90)
                        AND (number * 11) % 100 < 70
                    )
                    OR (
                        0.08 + ((number * 17) % 900) / 1000 + if(segment = 'old', 0.04, 0) + if(channel = 'FB', 0.03, 0)
                        >= if(channel = 'FB', 0.70, 0.74)
                        AND (number * 11) % 100 < if(channel = 'FB', 18, 10)
                    )
                    OR (number * 11) % 100 < if(channel = 'FB', 4, 2)
                )
            ),
            'Nullable(UInt8)'
        ),
        CAST(NULL, 'Nullable(UInt8)')
    ) AS rule__high_risk_reject,
    if(scene = 'approval', CAST(toUInt8((number * 7) % 100 < if(segment = 'new', 14, 8)), 'Nullable(UInt8)'), CAST(NULL, 'Nullable(UInt8)')) AS rule__model_high_risk,
    if(scene = 'approval', CAST(toUInt8((number * 5) % 100 >= if(channel = 'FB', 38, 28)), 'Nullable(UInt8)'), CAST(NULL, 'Nullable(UInt8)')) AS rule__approve,
    if(
        number % 37 = 0,
        CAST(NULL, 'Nullable(Float64)'),
        CAST(0.05 + ((number * 19) % 850) / 1000 + if(segment = 'new', 0.03, 0), 'Nullable(Float64)')
    ) AS flow__adjusted_risk,
    if(scene = 'approval', CAST(number % 5, 'Nullable(Int64)'), CAST(NULL, 'Nullable(Int64)')) AS flow__reject_count,
    CAST(if(number % 2 = 0, 'A', 'B'), 'Nullable(String)') AS exp__risk_model_ab,
    addMilliseconds(
        addSeconds(toDateTime64(addDays(toDate('2026-05-01'), ds_idx), 3), toInt64(number % 86400)),
        toInt64((number * 17) % 1000)
    ) AS created_at
FROM
(
    SELECT
        number,
        toInt32(number % 7) AS ds_idx,
        arrayElement(['pre_credit', 'approval', 'credit'], toUInt8((intDiv(number, 7) % 3) + 1)) AS scene,
        arrayElement(['new', 'old', 'repeat'], toUInt8((intDiv(number, 21) % 3) + 1)) AS segment,
        arrayElement(['iOS', 'Android'], toUInt8((intDiv(number, 63) % 2) + 1)) AS os,
        arrayElement(['app_174', 'app_175', 'app_176'], toUInt8((intDiv(number, 126) % 3) + 1)) AS app_id,
        arrayElement(['FB', 'GG', 'organic'], toUInt8((intDiv(number, 378) % 3) + 1)) AS channel,
        toInt32(intDiv(number, 1134)) AS sample_idx
    FROM numbers(22680)
);
