# Runbook: availability error budget burn

**Alerts:** `LumenAvailabilityBudgetBurnFast` (page), `LumenAvailabilityBudgetBurnSlow` (ticket)
**SLO:** 99.5% of requests return a non-5xx response over 30 days (error budget 0.5%).

## What it means

- **Fast burn**: over both the last hour and the last 5 minutes, errors are above 14.4 × the budget (7.2%). If this continues, about 2% of the monthly budget goes every hour. Act now.
- **Slow burn**: over 6 hours and 30 minutes, errors are above 6 × the budget (3%). This is not urgent, but it will use up the budget within days.

## Triage (first 5 minutes)

1. Open the **Lumen - Service SLOs** dashboard. Which `job` is burning? Did both start together?
   - Both `orders` and `inventory` → start with **inventory**. Orders turns inventory failures into 502s.
   - Only `orders` → the problem is in orders itself, or in its connection to inventory.
2. Look at **Recent failed traces**. Open one and find the first span with `status = error`. That is where the failure starts.
3. From the trace, open **Logs for this span** to see the error message (`inventory failed`, `inventory unreachable`, ...).
4. Check what changed: recent deploys (`kubectl -n lumen rollout history deploy/<svc>`), config changes, node problems.

## Mitigate

| Cause | Action |
|---|---|
| Bad deploy | `kubectl -n lumen rollout undo deploy/<svc>` |
| Fault injection left on | `curl -X PUT <svc>/chaos -d '{"error_rate":0,"latency_ms":0}'` |
| Pods crash-looping / OOM | `kubectl -n lumen describe pod -l app.kubernetes.io/name=<svc>`; raise limits or roll back |
| Dependency down | Restore the dependency; consider failing fast or degrading gracefully |

## Verify

The 5-minute error ratio drops below 0.5% and the alert resolves within about 5 minutes. Fast-burn alerts clear quickly because of the 5-minute confirmation window.

## Follow-up

If more than 25% of the monthly budget was spent, write a short postmortem and consider freezing feature releases until the budget recovers.
