-- Сначала ищем отклонения без is_anomaly. Пороги относятся к учебным метрикам Forever.
-- Базовый максимум урона: 140 на уровень, до х3 для DPS, х3/х5 для групп.
SELECT toStartOfHour(e.timestamp) AS hour_utc, p.server_realm AS realm,
       count() AS events,
       countIf(e.damage_dealt > 140 * toUInt64(e.player_level)
           * if(e.combat_role = 'DPS', 3, 1)
           * multiIf(e.action_type = 'raid_boss', 5, e.action_type = 'dungeon', 3, 1)) AS damage_spikes,
       countIf(e.ping_ms > 300) AS high_ping,
       countIf(e.action_type = 'dungeon' AND e.gold_delta > 300) AS excess_gold,
       countIf(e.action_type = 'dungeon' AND e.player_level < 60 AND e.score_points = 0) AS zero_score
FROM analytics_10m.fact_combat_events AS e
INNER JOIN analytics_10m.dim_players AS p ON e.player_id = p.player_id
GROUP BY hour_utc, realm
ORDER BY hour_utc, realm;

-- Пятиминутки с другими событиями, но без подземелий. Сравниваем с соседними
-- окнами и другими серверами. Полное отсутствие телеметрии этот запрос не видит.
SELECT toStartOfFiveMinutes(e.timestamp) AS window_start, p.server_realm AS realm,
       count() AS events, countIf(e.action_type = 'dungeon') AS dungeons,
       round(100 * dungeons / events, 2) AS dungeon_pct
FROM analytics_10m.fact_combat_events AS e
INNER JOIN analytics_10m.dim_players AS p ON e.player_id = p.player_id
WHERE e.timestamp >= toDateTime('2026-12-01 19:30:00', 'UTC')
  AND e.timestamp < toDateTime('2026-12-01 21:00:00', 'UTC')
GROUP BY window_start, realm
ORDER BY window_start, realm;
