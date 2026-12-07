# Runbook: telemetry pipeline down

**Alert:** `LumenTelemetryPipelineDown` (page)

Prometheus cannot scrape the OpenTelemetry Collector. While this lasts, the SLO alerts are **blind**: no data means no burn-rate alert, even if users are affected.

## Triage

1. `kubectl -n lumen get pods -l app.kubernetes.io/name=otel-collector`. Is it running and ready?
2. `kubectl -n lumen logs deploy/otel-collector --tail=100`. Look for config errors or `memory_limiter` refusing data.
3. `kubectl -n lumen get endpoints otel-collector`. Is there an endpoint for the Service?
4. In Prometheus, open **Status → Targets** and look at the error on the `otel-collector` targets.

## Mitigate

- **Crash after a config change**: roll back the ConfigMap or `kubectl -n lumen rollout undo deploy/otel-collector`.
- **OOMKilled**: raise the memory limit; `memory_limiter` keeps it under 80% of the limit.
- **Backend down** (Tempo or Loki): the collector keeps running but logs export errors. Fix the backend; metrics are unaffected.

## Verify

`up{job=~"otel-collector.*"} == 1` and `lumen_http_requests_total` is increasing again.
