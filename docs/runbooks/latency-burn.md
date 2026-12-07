# Runbook: latency error budget burn

**Alerts:** `LumenLatencyBudgetBurnFast` (page), `LumenLatencyBudgetBurnSlow` (ticket)
**SLO:** 99% of requests finish within 300 ms over 30 days (error budget 1%).

## Triage

1. On the dashboard, open **Latency p50 / p95 / p99**. Is the whole distribution slower (p50 rising), or only the tail (p99)?
2. Click an **exemplar** dot on the p99 line to open a slow trace. In the trace waterfall, find the span that takes the time:
   - The inventory call span is long → inventory is slow; repeat the steps on inventory.
   - Time is spent inside orders with no child span → CPU saturation or code in orders.
3. Check saturation: `kubectl -n lumen top pods`, CPU throttling, and restarts.

## Mitigate

| Cause | Action |
|---|---|
| CPU throttling / saturation | Scale out: `kubectl -n lumen scale deploy/<svc> --replicas=<n>` or raise CPU limits |
| Slow dependency | Lower the client timeout (2 s today), add retries with jitter only for idempotent calls |
| Injected latency left on | `curl -X PUT <svc>/chaos -d '{"error_rate":0,"latency_ms":0}'` |
| Bad deploy | `kubectl -n lumen rollout undo deploy/<svc>` |

## Verify

p99 drops back under 300 ms and `job:slo_latency_slow:ratio_rate5m` falls below 1%.
