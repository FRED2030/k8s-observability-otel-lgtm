.PHONY: up down verify load chaos-on chaos-off test rules kind-up kind-down

up:            ## start services + LGTM stack with Docker Compose
	docker compose up -d --build

down:          ## stop everything and delete data
	docker compose down -v

verify:        ## prove metrics, traces, logs and SLO rules all arrive
	python scripts/verify_signals.py

load:          ## run the k6 load test
	docker compose --profile load run --rm k6

chaos-on:      ## make inventory fail 50% of requests (fires the fast-burn alert)
	curl -s -X PUT localhost:8001/chaos -H 'content-type: application/json' -d '{"error_rate":0.5,"latency_ms":0}'

chaos-off:
	curl -s -X PUT localhost:8001/chaos -H 'content-type: application/json' -d '{"error_rate":0,"latency_ms":0}'

test:          ## unit tests
	cd services && pytest

rules:         ## promtool unit tests for the SLO alerts + regenerate the PrometheusRule
	docker run --rm -v "$(CURDIR)/observability/prometheus:/p" -w /p/tests --entrypoint promtool prom/prometheus:v3.1.0 test rules slo_test.yml
	python scripts/render_prometheusrule.py

kind-up:       ## run it all on a local Kubernetes cluster
	./scripts/kind-up.sh

kind-down:
	./scripts/kind-down.sh
