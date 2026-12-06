"""Create the ClickHouse datasets and charts for the MMORPG dashboard."""

import http.cookiejar
import json
import os
import urllib.error
import urllib.parse
import urllib.request

KPI = "MMORPG — всего событий"
EVENTS = "MMORPG — события по часам и серверам"
ANOMALIES = "MMORPG — аномалии по часам и серверам"
ACTIONS = "MMORPG — активности по типам"
GOLD = "MMORPG — топ игроков по золоту"
HOURLY = "hourly_realm_activity"
COMBAT = "combat_events_enriched"

COMBAT_SQL = """
SELECT e.timestamp AS timestamp, e.player_id AS player_id, p.nickname AS nickname,
       p.server_realm AS server_realm, p.char_class AS char_class,
       e.action_type AS action_type, e.gold_delta AS gold_delta,
       e.score_points AS score_points, e.is_anomaly AS is_anomaly
FROM fact_combat_events AS e
INNER JOIN dim_players AS p ON e.player_id = p.player_id
""".strip()


class SupersetAPI:
    def __init__(self):
        self.base = os.getenv("SUPERSET_BASE", "http://localhost:8088/api/v1").rstrip("/")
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
    limit = 10000 if timeseries else 10
    form = {
        "datasource": f"{dataset}__table", "viz_type": viz,
        "granularity_sqla": temporal, "time_range": "No filter",
        "adhoc_filters": [], "row_limit": limit, "color_scheme": "supersetColors",
    }
    grouped = list(columns)
    if timeseries:
        form.update(x_axis=temporal, time_grain_sqla="PT1H", metrics=[measure],
                    groupby=grouped, show_legend=True)
    elif viz == "table":
        form.update(query_mode="aggregate", groupby=grouped, metrics=[measure],
                    order_desc=True, include_search=True)
    else:
        form.update(groupby=grouped, metric=measure, show_legend=True, label_type="percent")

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
    datasets = {}
    for name, sql in ((HOURLY, None), (COMBAT, COMBAT_SQL)):
        payload = {"table_name": name, "database": database_id, "schema": schema}
        if sql:
            payload["sql"] = sql
        datasets[name] = api.save("dataset", payload, table_name=name)

    hourly, combat = datasets[HOURLY], datasets[COMBAT]
    save_chart(api, KPI, "big_number_total", hourly, "hour", expression="SUM(events)", label="События")
    save_chart(api, EVENTS, "echarts_timeseries_line", hourly, "hour", columns=("server_realm",),
               expression="SUM(events)", label="События", timeseries=True)
    save_chart(api, ANOMALIES, "echarts_timeseries_line", hourly, "hour", columns=("server_realm",),
               expression="SUM(anomalies)", label="Аномалии", timeseries=True)
    save_chart(api, ACTIONS, "pie", combat, "timestamp", columns=("action_type",),
               expression="COUNT(*)", label="События")
    save_chart(api, GOLD, "table", combat, "timestamp", columns=("nickname",),
               expression="SUM(gold_delta)", label="Золото")


if __name__ == "__main__":
    main()
