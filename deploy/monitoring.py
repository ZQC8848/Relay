"""Monitoring for the deployed system: log-based metrics, one dashboard, one alert. Run again to update.

    python3 deploy/monitoring.py            create or update, and print the dashboard's address
    python3 deploy/monitoring.py --show     only print what exists

Both services already write structured logs: the hub one JSON line per audit event (who,
when, which rule, how large; never content), each Liaison one line per run (seconds and model
tokens). Everything here is derived from those lines and from Cloud Run's own request metrics.

    relay_audit               count of audit events, by type, stage, verdict and task state
    relay_run_seconds         how long a Liaison took over one question, by owner and kind
    relay_prompt_tokens       model tokens in, per run
    relay_completion_tokens   model tokens out, per run

The alert opens an incident when the services return more than five 5xx responses in five
minutes. It has no notification channel: add one in the console to be mailed or paged.
"""
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

PROJECT = os.environ.get("QCA2A_PROJECT", "qc-async-a2a-platform")
DASHBOARD, ALERT = "Relay", "Relay: 5xx responses"
RUN = 'resource.type="cloud_run_revision"'
PRICE = "DeepSeek V4.1 Flash on Vertex: $0.30 per million tokens in, $1.20 out (eval/report/prices.json)"


def call(method: str, url: str, body=None):
    token = subprocess.run(["gcloud", "auth", "print-access-token"], capture_output=True, text=True, check=True).stdout.strip()
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"authorization": f"Bearer {token}", "content-type": "application/json", "x-goog-user-project": PROJECT})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def label(key: str, description: str) -> dict:
    return {"key": key, "valueType": "STRING", "description": description}


def run_metric(name: str, field: str, unit: str, description: str, bounds: dict) -> dict:
    return {"name": name, "description": description, "filter": f'{RUN} AND jsonPayload.relay_run.owner:*',
            "metricDescriptor": {"metricKind": "DELTA", "valueType": "DISTRIBUTION", "unit": unit, "labels": [label("owner", "whose Liaison"), label("kind", "answer or research")]},
            "valueExtractor": f"EXTRACT(jsonPayload.relay_run.{field})", "bucketOptions": bounds,
            "labelExtractors": {"owner": "EXTRACT(jsonPayload.relay_run.owner)", "kind": "EXTRACT(jsonPayload.relay_run.kind)"}}


METRICS = [
    {"name": "relay_audit", "description": "Audit events written by the hub: pipeline verdicts, task transitions, policy rulings, approvals, uploads.",
     "filter": f'{RUN} AND jsonPayload.relay="audit"',
     "metricDescriptor": {"metricKind": "DELTA", "valueType": "INT64", "unit": "1",
                          "labels": [label("type", "pipeline, task, policy, approval, ingest, post"), label("stage", "pipeline stage"), label("verdict", "allow, deny, refuse, pending, flag ..."), label("state", "task state")]},
     "labelExtractors": {"type": "EXTRACT(jsonPayload.type)", "stage": "EXTRACT(jsonPayload.stage)", "verdict": "EXTRACT(jsonPayload.verdict)", "state": "EXTRACT(jsonPayload.state)"}},
    run_metric("relay_run_seconds", "seconds", "s", "Seconds a Liaison spent on one question.", {"exponentialBuckets": {"numFiniteBuckets": 24, "growthFactor": 1.6, "scale": 0.05}}),
    run_metric("relay_prompt_tokens", "prompt_tokens", "1", "Model tokens sent for one question.", {"exponentialBuckets": {"numFiniteBuckets": 24, "growthFactor": 1.8, "scale": 10}}),
    run_metric("relay_completion_tokens", "completion_tokens", "1", "Model tokens received for one question.", {"exponentialBuckets": {"numFiniteBuckets": 24, "growthFactor": 1.8, "scale": 10}}),
]


def chart(title: str, sets: list, x: int, y: int, w: int = 6, h: int = 4, stacked: bool = False) -> dict:
    return {"xPos": x, "yPos": y, "width": w, "height": h, "widget": {"title": title, "xyChart": {"dataSets": sets, "yAxis": {"scale": "LINEAR"}}}}


def series(filter_: str, aligner: str, reducer: str, group: list, legend: str = "", plot: str = "LINE", period: str = "300s") -> dict:
    out = {"plotType": plot, "minAlignmentPeriod": period,
           "timeSeriesQuery": {"timeSeriesFilter": {"filter": filter_, "aggregation": {"alignmentPeriod": period, "perSeriesAligner": aligner, "crossSeriesReducer": reducer, "groupByFields": group}}}}
    if legend:
        out["legendTemplate"] = legend
    return out


def promql(query: str, legend: str, plot: str = "STACKED_BAR") -> dict:
    return {"plotType": plot, "legendTemplate": legend, "timeSeriesQuery": {"prometheusQuery": query, "unitOverride": "1"}}


def dashboard() -> dict:
    user = lambda m: f'metric.type="logging.googleapis.com/user/{m}" AND resource.type="cloud_run_revision"'
    run = lambda m: f'metric.type="run.googleapis.com/{m}" AND resource.type="cloud_run_revision"'
    tiles = [
        chart("Guardrail verdicts (hub pipeline, policy, approvals)", [series(user("relay_audit") + ' AND metric.label.verdict!=""', "ALIGN_DELTA", "REDUCE_SUM", ["metric.label.type", "metric.label.verdict"], "${metric.labels.type}: ${metric.labels.verdict}", "STACKED_BAR")], 0, 0),
        chart("Task states", [series(user("relay_audit") + ' AND metric.label.type="task" AND metric.label.state!=""', "ALIGN_DELTA", "REDUCE_SUM", ["metric.label.state"], "${metric.labels.state}", "STACKED_BAR")], 6, 0),
        chart("Seconds per question at a Liaison (median and 95th percentile)", [
            series(user("relay_run_seconds"), "ALIGN_DELTA", "REDUCE_PERCENTILE_50", ["metric.label.kind"], "p50 ${metric.labels.kind}"),
            series(user("relay_run_seconds"), "ALIGN_DELTA", "REDUCE_PERCENTILE_95", ["metric.label.kind"], "p95 ${metric.labels.kind}")], 0, 4),
        chart("Request latency by service (95th percentile, ms)", [series(run("request_latencies"), "ALIGN_DELTA", "REDUCE_PERCENTILE_95", ["resource.label.service_name"], "${resource.labels.service_name}")], 6, 4),
        # A distribution cannot be summed by a filter query; its running sum is reachable from PromQL.
        chart("Model tokens per five minutes", [
            promql('sum by (owner) (increase(logging_googleapis_com:user_relay_prompt_tokens_sum{monitored_resource="cloud_run_revision"}[5m]))', "in: ${metric.labels.owner}"),
            promql('sum by (owner) (increase(logging_googleapis_com:user_relay_completion_tokens_sum{monitored_resource="cloud_run_revision"}[5m]))', "out: ${metric.labels.owner}")], 0, 8),
        chart("Responses by class and service", [series(run("request_count"), "ALIGN_DELTA", "REDUCE_SUM", ["resource.label.service_name", "metric.label.response_code_class"], "${resource.labels.service_name} ${metric.labels.response_code_class}", "STACKED_BAR")], 6, 8),
        {"xPos": 0, "yPos": 12, "width": 12, "height": 2, "widget": {"title": "Reading this page", "text": {"format": "MARKDOWN", "content":
            "Every chart is derived from the services' own logs and Cloud Run's request metrics. Spend on the model = tokens in and out times the price: "
            + PRICE + ". Hosting spend is in Billing, with a budget alert on this project. Audit events carry sizes and rule names, never message content."}}},
    ]
    return {"displayName": DASHBOARD, "mosaicLayout": {"columns": 12, "tiles": tiles}}


def alert() -> dict:
    return {"displayName": ALERT, "combiner": "OR", "enabled": True,
            "documentation": {"mimeType": "text/markdown", "content": "The hub or a Liaison returned more than five 5xx responses in five minutes. Look at the service's logs; a Liaison that cannot be reached leaves its tasks queued at the hub, which retries on `POST /admin/sweep`."},
            "conditions": [{"displayName": "5xx responses above 5 in 5 minutes", "conditionThreshold": {
                "filter": 'metric.type="run.googleapis.com/request_count" AND resource.type="cloud_run_revision" AND metric.label.response_code_class="5xx"',
                "aggregations": [{"alignmentPeriod": "300s", "perSeriesAligner": "ALIGN_DELTA", "crossSeriesReducer": "REDUCE_SUM", "groupByFields": ["resource.label.service_name"]}],
                "comparison": "COMPARISON_GT", "thresholdValue": 5, "duration": "0s", "trigger": {"count": 1}}}]}


def main() -> None:
    show = "--show" in sys.argv
    logging, monitoring = f"https://logging.googleapis.com/v2/projects/{PROJECT}/metrics", f"https://monitoring.googleapis.com"
    _, have = call("GET", logging)
    names = {m["name"] for m in have.get("metrics", [])}
    for m in METRICS:
        if show:
            print(("have  " if m["name"] in names else "missing  ") + m["name"])
            continue
        status, out = call("PUT", f"{logging}/{m['name']}", m) if m["name"] in names else call("POST", logging, m)
        print(f"metric {m['name']}: {status}" + ("" if status == 200 else f" {json.dumps(out)[:300]}"))

    _, boards = call("GET", f"{monitoring}/v1/projects/{PROJECT}/dashboards")
    board = next((d for d in boards.get("dashboards", []) if d.get("displayName") == DASHBOARD), None)
    if not show:
        body = dashboard()
        status, out = call("PATCH", f"{monitoring}/v1/{board['name']}", {**body, "etag": board["etag"]}) if board else call("POST", f"{monitoring}/v1/projects/{PROJECT}/dashboards", body)
        print(f"dashboard: {status}" + ("" if status == 200 else f" {json.dumps(out)[:600]}"))
        board = out if status == 200 else board
    if board:
        print(f"dashboard: https://console.cloud.google.com/monitoring/dashboards/builder/{board['name'].rsplit('/', 1)[1]}?project={PROJECT}")

    _, policies = call("GET", f"{monitoring}/v3/projects/{PROJECT}/alertPolicies")
    policy = next((p for p in policies.get("alertPolicies", []) if p.get("displayName") == ALERT), None)
    if show:
        print(("have  " if policy else "missing  ") + ALERT)
    else:
        status, out = call("PATCH", f"{monitoring}/v3/{policy['name']}", alert()) if policy else call("POST", f"{monitoring}/v3/projects/{PROJECT}/alertPolicies", alert())
        print(f"alert: {status}" + ("" if status == 200 else f" {json.dumps(out)[:600]}"))


if __name__ == "__main__":
    main()
