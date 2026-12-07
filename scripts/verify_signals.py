"""End-to-end check: send orders, then prove that all three signals arrived.

  metrics -> Prometheus has lumen_http_requests_total for both services
  traces  -> Tempo has a trace that spans orders AND inventory
  logs    -> Loki has log lines for orders that carry a trace_id
  rules   -> Prometheus loaded the SLO rules without errors

Standard library only, so it runs anywhere:  python scripts/verify_signals.py
"""

import json
import os
import sys
import time
import urllib.parse
import urllib.request

ORDERS = os.getenv("ORDERS_URL", "http://localhost:8000")
PROMETHEUS = os.getenv("PROMETHEUS_URL", "http://localhost:9090")
TEMPO = os.getenv("TEMPO_URL", "http://localhost:3200")
LOKI = os.getenv("LOKI_URL", "http://localhost:3100")
TIMEOUT_S = int(os.getenv("VERIFY_TIMEOUT", "120"))


def get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=10) as resp:
        return json.load(resp)


def post_order(item: str) -> int:
    req = urllib.request.Request(
        f"{ORDERS}/orders",
        data=json.dumps({"item": item, "qty": 1}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as err:
        return err.code


def wait_for(name: str, check) -> None:
    deadline = time.time() + TIMEOUT_S
    last_error = ""
    while time.time() < deadline:
        try:
            detail = check()
            if detail:
                print(f"  OK  {name}: {detail}")
                return
        except Exception as exc:  # noqa: BLE001 - keep polling until the deadline
            last_error = str(exc)
        time.sleep(5)
    sys.exit(f"  FAIL {name} (waited {TIMEOUT_S}s) {last_error}")


def metrics_present():
    q = urllib.parse.quote("sum by (job) (lumen_http_requests_total)")
    result = get(f"{PROMETHEUS}/api/v1/query?query={q}")["data"]["result"]
    jobs = sorted(r["metric"].get("job", "?") for r in result)
    return f"series for {jobs}" if {"orders", "inventory"} <= set(jobs) else None


def distributed_trace_present():
    q = urllib.parse.quote('{ resource.service.name = "orders" } && { resource.service.name = "inventory" }')
    traces = get(f"{TEMPO}/api/search?q={q}&limit=5").get("traces", [])
    return f"{len(traces)} traces crossing orders -> inventory" if traces else None


def logs_with_trace_ids():
    q = urllib.parse.quote('{service_name="orders"}')
    start = int((time.time() - 900) * 1e9)
    data = get(f"{LOKI}/loki/api/v1/query_range?query={q}&limit=20&start={start}")["data"]["result"]
    with_trace = [s for s in data if s["stream"].get("trace_id")]
    lines = sum(len(s["values"]) for s in data)
    return f"{lines} log lines, {len(with_trace)} streams carry trace_id" if with_trace else None


def rules_healthy():
    groups = get(f"{PROMETHEUS}/api/v1/rules")["data"]["groups"]
    rules = [r for g in groups if g["name"].startswith("lumen-") for r in g["rules"]]
    bad = [r["name"] for r in rules if r.get("health") not in ("ok", "unknown")]
    if bad:
        raise RuntimeError(f"unhealthy rules: {bad}")
    return f"{len(rules)} Lumen SLO rules loaded and healthy" if len(rules) == 17 else None


def main() -> None:
    print("Sending orders ...")
    deadline = time.time() + TIMEOUT_S
    while True:
        try:
            statuses = [post_order(item) for item in ("keyboard", "mouse", "headset", "laptop") * 10]
            break
        except OSError:
            if time.time() > deadline:
                sys.exit("orders API never became reachable")
            time.sleep(3)
    print(f"  sent {len(statuses)} orders, statuses: {sorted(set(statuses))}")
    if 201 not in statuses:
        sys.exit("no order succeeded")

    print("Checking signals ...")
    wait_for("metrics in Prometheus", metrics_present)
    wait_for("distributed traces in Tempo", distributed_trace_present)
    wait_for("correlated logs in Loki", logs_with_trace_ids)
    wait_for("SLO rules in Prometheus", rules_healthy)
    print("All signals verified.")


if __name__ == "__main__":
    main()
