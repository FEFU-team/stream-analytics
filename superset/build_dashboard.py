"""Build the MMORPG dashboard from the charts registered in Superset."""

import json

from provision_dashboard import (
    ACTIONS, COMBAT, EVENTS, HEAT, KPI, PING, PLAYERS, RATE, SupersetAPI,
)

TITLE = "Боевая телеметрия MMORPG"
SLUG = "mmorpg-telemetry"
ROWS = ((KPI, PLAYERS, PING, RATE), (EVENTS,), (ACTIONS, HEAT))
CSS = """
@media (min-width: 1000px) and (max-height: 849px) {
  .grid-container { zoom: .84; }
}
@media (min-width: 1000px) and (max-height: 739px) {
  .grid-container { zoom: .72; }
}
"""


def build_layout(charts):
    layout = {
        "DASHBOARD_VERSION_KEY": "v2",
        "ROOT_ID": {"id": "ROOT_ID", "type": "ROOT", "children": ["GRID_ID"]},
        "GRID_ID": {"id": "GRID_ID", "type": "GRID", "children": [], "parents": ["ROOT_ID"]},
        "HEADER_ID": {"id": "HEADER_ID", "type": "HEADER", "meta": {"text": TITLE}},
    }
    for index, names in enumerate(ROWS):
        row_id = f"ROW-{index}"
        parents = ["ROOT_ID", "GRID_ID"]
        layout["GRID_ID"]["children"].append(row_id)
        row = {"id": row_id, "type": "ROW", "children": [], "parents": parents,
               "meta": {"background": "BACKGROUND_TRANSPARENT"}}
        layout[row_id] = row
        for name in names:
            chart_id = charts[name]
            node_id = f"CHART-{chart_id}"
            row["children"].append(node_id)
            layout[node_id] = {
                "id": node_id, "type": "CHART", "children": [], "parents": [*parents, row_id],
                "meta": {"chartId": chart_id, "sliceName": name, "width": (5, 7)[names.index(name)] if index == 2 else 12 // len(names),
                         "height": (15, 27, 33)[index]},
            }
    return layout


def native_filter(key, title, kind, targets, controls):
    return {
        "id": f"NATIVE_FILTER-{key}", "name": title, "type": "NATIVE_FILTER", "filterType": kind,
        "targets": targets, "scope": {"rootPath": ["ROOT_ID"], "excluded": []},
        "controlValues": controls, "defaultDataMask": {"extraFormData": {}, "filterState": {}},
        "cascadeParentIds": [], "description": "",
    }


def main():
    api = SupersetAPI()
    names = [name for row in ROWS for name in row]
    charts = {name: api.find("chart", slice_name=name) for name in names}
    dataset = api.find("dataset", table_name=COMBAT)
    if not all(charts.values()) or not dataset:
        raise RuntimeError("Run provision_dashboard.py before building the dashboard")
    chart_ids = {name: chart["id"] for name, chart in charts.items()}
    filters = [native_filter("time", "Период", "filter_time", [{}], {"enableEmptyFilter": False})]
    for column, title in (("server_realm", "Сервер"), ("char_class", "Класс"),
                          ("activity", "Тип активности")):
        filters.append(native_filter(column, title, "filter_select", [
            {"datasetId": dataset["id"], "column": {"name": column}},
        ], {"multiSelect": True, "searchAllOptions": False, "enableEmptyFilter": False}))
    dashboard = api.save("dashboard", {
        "dashboard_title": TITLE, "slug": SLUG, "published": True, "css": CSS,
        "position_json": json.dumps(build_layout(chart_ids)),
        "json_metadata": json.dumps({
            "positions": build_layout(chart_ids),
            "native_filter_configuration": filters, "filter_bar_orientation": "HORIZONTAL",
            "label_colors": {"Gordunni": "#007C91", "Silvermoon": "#7856B5", "Warsong": "#CC661D"},
            "cross_filters_enabled": False, "default_filters": "{}",
        }),
    }, slug=SLUG)
    for chart_id in chart_ids.values():
        chart = api.request("GET", f"/chart/{chart_id}")["result"]
        linked = [item["id"] for item in chart["dashboards"]]
        if dashboard not in linked:
            api.request("PUT", f"/chart/{chart_id}", {"dashboards": [*linked, dashboard]})
    print(f"Dashboard id={dashboard}: /superset/dashboard/{SLUG}/")


if __name__ == "__main__":
    main()
