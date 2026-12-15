-- Запускать после загрузки. Все счётчики нарушений должны быть нулевыми.
SELECT count() AS events, count() >= 10000000 AS target_reached,
       uniqExact(player_id) AS active_characters,
       countIf(timestamp < toDateTime('2026-11-04 23:00:00', 'UTC')) AS before_launch,
       countIf(player_level NOT BETWEEN 1 AND 60) AS invalid_level,
       countIf(action_type = 'dungeon' AND player_level < 13) AS early_dungeon,
       countIf(action_type = 'raid_boss' AND (player_level < 60 OR
               timestamp < toDateTime('2026-12-09 00:00:00', 'UTC'))) AS early_raid,
       countIf(action_type = 'crafting' AND (damage_dealt > 0 OR healing_done > 0)) AS combat_craft,
       countIf(player_id NOT IN (SELECT player_id FROM analytics_10m.dim_players)) AS unknown_player
FROM analytics_10m.fact_combat_events;

-- Проверка прокачки по всей истории каждого персонажа.
SELECT countIf(player_level < previous_max) AS level_regressions
FROM (
    SELECT player_level, max(player_level) OVER (
        PARTITION BY player_id ORDER BY timestamp
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS previous_max
    FROM analytics_10m.fact_combat_events
);

-- Сравнивать полные дни UTC. Показываем долю аномалий вместе с их числом.
SELECT toDate(timestamp, 'UTC') AS day, action_type, count() AS events,
       uniqExact(player_id) AS characters, countIf(is_anomaly) AS anomalies,
       round(100 * anomalies / events, 3) AS anomaly_pct,
       round(avg(gold_delta), 2) AS avg_gold,
       quantile(0.95)(ping_ms) AS p95_ping_ms
FROM analytics_10m.fact_combat_events
GROUP BY day, action_type
ORDER BY day, action_type;

-- При остановленной записи результат должен быть пустым. Суммируем части витрины
-- независимо от того, завершилось ли фоновое слияние SummingMergeTree.
SELECT hour_utc, realm, sum(event_delta) AS event_difference,
       sum(anomaly_delta) AS anomaly_difference
FROM (
    SELECT toStartOfHour(e.timestamp) AS hour_utc, p.server_realm AS realm,
           toInt64(count()) AS event_delta, toInt64(countIf(e.is_anomaly)) AS anomaly_delta
    FROM analytics_10m.fact_combat_events AS e
    INNER JOIN analytics_10m.dim_players AS p ON e.player_id = p.player_id
    GROUP BY hour_utc, realm
    UNION ALL
    SELECT hour AS hour_utc, server_realm AS realm,
           -toInt64(events) AS event_delta, -toInt64(anomalies) AS anomaly_delta
    FROM analytics_10m.hourly_realm_activity
)
GROUP BY hour_utc, realm
HAVING event_difference != 0 OR anomaly_difference != 0
ORDER BY hour_utc, realm;
