# Lumen: SLO-driven observability with OpenTelemetry and the LGTM stack

[![ci](https://github.com/FRED2030/k8s-observability-otel-lgtm/actions/workflows/ci.yml/badge.svg)](https://github.com/FRED2030/k8s-observability-otel-lgtm/actions/workflows/ci.yml)

Two microservices are instrumented once with **OpenTelemetry**. The **OTel Collector** sends every signal to the right backend: **Prometheus** for metrics, **Tempo** for traces and **Loki** for logs. **Grafana** links them together, so you can go from a latency spike to the exact trace and its log lines in two clicks. Alerting is built on **SLOs and error budgets** with multi-window burn-rate alerts. Every alert has a runbook, and the alerts are unit-tested in CI.

The whole stack runs with Docker Compose in about a minute, or on Kubernetes (kind) with Helm and the Prometheus Operator.

## Architecture

```mermaid
flowchart LR
    U[k6 / users] --> O[orders API]
    O -->|HTTP, trace context propagated| I[inventory API]
    O & I -->|OTLP: traces, metrics, logs| C[OTel Collector]
    C -->|traces| T[(Tempo)]
    C -->|metrics :8889 + exemplars| P[(Prometheus)]
    C -->|logs, OTLP| L[(Loki)]
    T -->|service graph metrics| P
    P -->|SLO recording + burn-rate alert rules| A[Alerts -> runbooks]
    G[Grafana] --- P & T & L
```

| Signal | Path | What it gives you |
|---|---|---|
| **Metrics** | SDK → Collector → Prometheus | RED metrics per route (`lumen_http_requests_total`, `lumen_http_request_duration_seconds`) and SLO recording rules |
| **Traces** | SDK → Collector → Tempo | One trace across both services; Tempo also produces a service graph |
| **Logs** | SDK → Collector → Loki (native OTLP) | JSON logs where every line carries `trace_id` / `span_id` |
| **Correlation** | Grafana | exemplar → trace, trace → logs, log line → trace |

## SLOs and alerting

| SLO | Target | Error budget (30 days) |
|---|---|---|
| Availability: request does not return 5xx | 99.5% | 0.5% |
| Latency: request finishes within 300 ms | 99% | 1% |

The alerts use the **multi-window, multi-burn-rate** approach from the Google SRE Workbook:

| Alert | Condition | Meaning | Severity |
|---|---|---|---|
| `…BudgetBurnFast` | burn > 14.4× over 1h **and** 5m | 2% of the monthly budget gone in 1 hour | page |
| `…BudgetBurnSlow` | burn > 6× over 6h **and** 30m | 5% of the monthly budget gone in 6 hours | ticket |
| `LumenTelemetryPipelineDown` | collector not scraped for 2m | SLO alerts are blind | page |

The long window keeps short blips from triggering alerts, and the short window lets an alert clear quickly once the problem is fixed. Every alert links to a runbook in [`docs/runbooks`](docs/runbooks).

**The rules are tested.** [`slo_test.yml`](observability/prometheus/tests/slo_test.yml) feeds synthetic series to `promtool`. It checks that a 20% error rate pages, that healthy services stay quiet, and that a dead collector is detected. These tests found a real bug during development: a service with no errors produced *no data* instead of 0%, which hid its error budget. The fix is in the recording rules.

## Quick start (Docker Compose)

```bash
docker compose up -d --build          # services + Collector + Prometheus + Loki + Tempo + Grafana
python scripts/verify_signals.py      # proves metrics, traces, logs and rules all arrive
docker compose --profile load run --rm k6   # 3-minute load test with SLO thresholds
```

| URL | |
|---|---|
| http://localhost:3000 | Grafana: opens on the **Lumen - Service SLOs** dashboard |
| http://localhost:9090/alerts | Prometheus alerts |
| http://localhost:8000/docs | orders API (Swagger) |

### See an alert fire

```bash
make chaos-on      # inventory now fails 50% of requests
make load          # or send any traffic
# ~2-4 minutes later: LumenAvailabilityBudgetBurnFast fires for inventory AND orders
make chaos-off
```

The alert fires for **both** services, because orders turns inventory failures into 502s. Open a failed trace in Grafana to see where the error started.

## On Kubernetes (kind)

```bash
./scripts/kind-up.sh    # kind cluster + kube-prometheus-stack + Loki + Tempo + Collector + services
./scripts/kind-down.sh
```

- **kube-prometheus-stack** (Prometheus Operator, Prometheus, Alertmanager, Grafana), with Tempo and Loki added as linked datasources.
- The SLO rules are deployed as a `PrometheusRule`. It is **generated** from the same rule files that `promtool` tests (`scripts/render_prometheusrule.py`), and CI fails if it is out of date, so there is one source of truth.
- A `ServiceMonitor` scrapes the collector with `honorLabels`, so `job` stays equal to the service name.
- The collector adds `k8sattributes` (pod, namespace, node, deployment) to traces and logs.
- Workloads run under the **restricted** Pod Security Standard: non-root, read-only root filesystem, all capabilities dropped, seccomp `RuntimeDefault`.
- Tempo runs from the single-binary `grafana/tempo` chart, which suits one-node demo clusters. Grafana marks that chart as deprecated. In production, use `tempo-distributed` with object storage (S3/GCS); the collector endpoint (`tempo.observability:4317`) stays the same.

## CI pipeline

| Job | What it checks |
|---|---|
| Lint and unit tests | ruff, pytest (≥ 85% coverage) |
| SLO rules | `promtool check rules` + `promtool test rules`; the PrometheusRule is in sync |
| Kubernetes manifests | kubeconform (strict, including the CRDs); all three Helm charts render with our values |
| End-to-end | Starts the full stack, verifies all signals, runs a k6 load test against the SLO thresholds, checks the Grafana datasources and dashboard |
| Image | On `main`: builds and pushes `ghcr.io/fred2030/lumen-services` |

## Repository layout

```
services/                     orders + inventory (FastAPI), shared OTel setup, tests, Dockerfile
observability/
  otel-collector/config.yml   OTLP in -> Tempo / Prometheus / Loki out
  prometheus/rules/           SLO recording rules + burn-rate alerts  (single source of truth)
  prometheus/tests/           promtool unit tests for the alerts
  grafana/                    provisioned datasources (cross-linked) + SLO dashboard
  loki/, tempo/               backend configs
k8s/apps/                     Kustomize: collector, services, ServiceMonitor, PrometheusRule
k8s/values/                   Helm values for kube-prometheus-stack, Loki, Tempo
load/orders.js                k6 load test (thresholds = SLO targets)
scripts/                      verify_signals.py, render_prometheusrule.py, kind-up/down
docs/runbooks/                one runbook per alert
```

## Design decisions

- **OTLP everywhere, one collector.** The services only know one endpoint, so backends can change without touching application code.
- **Custom RED metrics, not only auto-instrumentation.** The SLO depends on a stable metric name and bucket boundaries, and 0.3 s is an explicit bucket edge so the latency SLO is exact.
- **Alert on symptoms (SLO burn), not causes.** CPU or pod restarts don't page anyone; users seeing errors does.
- **Fault injection built in** (`PUT /chaos`), so alerts and runbooks can be exercised on demand rather than trusted blindly.
