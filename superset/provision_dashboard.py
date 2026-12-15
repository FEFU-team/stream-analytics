"""Create the ClickHouse datasets and charts for the MMORPG dashboard."""

import http.cookiejar
import json
import os
import urllib.error
import urllib.parse
import urllib.request

KPI = "События"
PLAYERS = "Игроки"
PING = "Средний пинг, мс"
RATE = "Доля аномалий"
EVENTS = "Динамика игровой активности по серверам · события за час"
ACTIONS = "Распределение активностей"
HEAT = "Активность по дням и часам · UTC"
COMBAT = "mmorpg_overview"

COMBAT_SQL = """
SELECT e.timestamp AS timestamp, e.player_id AS player_id,
       p.server_realm AS server_realm, p.char_class AS char_class,
       e.action_type AS action_type, e.ping_ms AS ping_ms, e.is_anomaly AS is_anomaly,
       leftPad(toString(toHour(e.timestamp)), 2, '0') AS hour_utc,
       arrayElement(['1 Пн','2 Вт','3 Ср','4 Чт','5 Пт','6 Сб','7 Вс'],
                    toDayOfWeek(e.timestamp)) AS weekday,
       CASE e.action_type WHEN 'raid_boss' THEN 'Рейд' WHEN 'mythic_dungeon' THEN 'Подземелье'
            WHEN 'pvp_arena' THEN 'Арена PvP' WHEN 'crafting' THEN 'Крафт'
            ELSE e.action_type END AS activity
FROM fact_combat_events AS e
INNER JOIN dim_players AS p ON e.player_id = p.player_id
""".strip()


class SupersetAPI:
    def __init__(self):
        self.base = os.getenv("SUPERSET_BASE", "http://127.0.0.1:8088/api/v1").rstrip("/")
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        self.headers = {"Content-Type": "application/json", "Referer": self.base}
        auth = self.request("POST", "/security/login", {
            "username": "admin", "password": os.getenv("SUPERSET_ADMIN_PASSWORD", "admin"),
            "provider": "db", "refresh": True,
        })
        self.headers["Authorization"] = "Bearer " + auth["access_token"]
        self.headers["X-CSRFToken"] = self.request("GET", "/security/csrf_token/")["result"]

    def request(self, method, path, payload=None):
        request = urllib.request.Request(
            self.base + path, method=method, headers=self.headers,
            data=json.dumps(payload).encode() if payload is not None else None,
        )
        try:
            with self.opener.open(request, timeout=45) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            body = error.read().decode(errors="replace")
            raise RuntimeError(f"{method} {path}: HTTP {error.code}: {body}") from error

    def find(self, resource, **fields):
        def quote(value):
            if isinstance(value, int):
                return str(value)
            return "'" + value.replace("!", "!!").replace("'", "!'") + "'"

        filters = ",".join(
            f"(col:{field},opr:eq,value:{quote(value)})" for field, value in fields.items()
        )
        query = urllib.parse.urlencode({"q": f"(filters:!({filters}))"})
        rows = self.request("GET", f"/{resource}/?{query}")["result"]
        if len(rows) > 1:
            raise RuntimeError(f"Multiple {resource} records matched {fields}")
        return rows[0] if rows else None

    def save(self, resource, payload, **fields):
        existing = self.find(resource, **fields)
        if existing:
            key = existing["id"]
            if resource == "dataset":
                payload = {field: value for field, value in payload.items() if field != "database"}
            self.request("PUT", f"/{resource}/{key}", payload)
        else:
            key = self.request("POST", f"/{resource}/", payload)["id"]
        return key


def metric(expression, label):
    return {"expressionType": "SQL", "sqlExpression": expression, "label": label}


def save_chart(api, name, viz, dataset, temporal, *, columns=(), expression, label, timeseries=False):
    measure = metric(expression, label)
    limit = 100000 if timeseries else 168
    form = {
        "datasource": f"{dataset}__table", "viz_type": viz,
        "granularity_sqla": temporal, "time_range": "No filter",
        "adhoc_filters": [], "row_limit": limit, "color_scheme": "supersetColors",
    }
    grouped = list(columns)
    if viz == "big_number_total":
        form.update(metric=measure, y_axis_format=".2%" if name == RATE else ".1f" if name == PING else ",.0f")
    elif timeseries:
        form.update(x_axis=temporal, time_grain_sqla="PT1H", metrics=[measure],
                    groupby=grouped, show_legend=True, rich_tooltip=True,
                    zoomable=False, truncateYAxis=False, y_axis_format=",.0f")
    elif viz == "heatmap_v2":
        form.update(all_columns_x=grouped[0], all_columns_y=grouped[1],
                    x_axis=grouped[0], groupby=[grouped[1]], metric=measure,
                    linear_color_scheme="schemeBlues", normalize_across="heatmap",
                    sort_x_axis="alpha_asc", sort_y_axis="alpha_desc",
                    show_legend=False, show_values=False)
    else:
        form.update(groupby=grouped, metric=measure, show_legend=True, label_type="percent",
                    donut=True, show_labels=True, legendOrientation="right")

    query = {
        "columns": ([temporal] if timeseries else []) + grouped,
        "metrics": [measure], "filters": [], "row_limit": limit, "time_range": "No filter",
        "granularity": temporal, "is_timeseries": timeseries,
        "orderby": [[measure, False]] if grouped and not timeseries else [],
    }
    if timeseries:
        query["extras"] = {"time_grain_sqla": "PT1H"}
    context = {
        "datasource": {"id": dataset, "type": "table"}, "queries": [query],
        "form_data": form, "result_format": "json", "result_type": "full",
    }
    chart_id = api.save("chart", {
        "slice_name": name, "viz_type": viz, "datasource_id": dataset,
        "datasource_type": "table", "params": json.dumps(form),
        "query_context": json.dumps(context),
    }, slice_name=name)
    result = api.request("POST", "/chart/data", context)["result"][0]
    if result.get("status") != "success":
        raise RuntimeError(f"Chart {name}: {result.get('error')}")
    print(f"{name}: id={chart_id}, rows={len(result['data'])}")


def main():
    api = SupersetAPI()
    database = api.find("database", database_name="ClickHouse")
    if database is None:
        raise RuntimeError("Start Superset with the ClickHouse connection first")
    schema = os.getenv("CLICKHOUSE_DATABASE", "analytics")
    database_id = database["id"]
    dataset = api.save("dataset", {
        "table_name": COMBAT, "database": database_id, "schema": schema, "sql": COMBAT_SQL,
    }, table_name=COMBAT)
    for name, expression in (
        (KPI, "COUNT(*)"), (PLAYERS, "uniqExact(player_id)"),
        (PING, "AVG(ping_ms)"), (RATE, "countIf(is_anomaly) / nullIf(count(), 0)"),
    ):
        save_chart(api, name, "big_number_total", dataset, "timestamp",
                   expression=expression, label=name)
    for name, viz, columns in (
        (EVENTS, "echarts_timeseries_line", ("server_realm",)),
        (ACTIONS, "pie", ("activity",)),
        (HEAT, "heatmap_v2", ("hour_utc", "weekday")),
    ):
        save_chart(api, name, viz, dataset, "timestamp", columns=columns,
                   expression="COUNT(*)", label="События", timeseries=name == EVENTS)


if __name__ == "__main__":
    main()
