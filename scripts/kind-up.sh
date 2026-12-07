#!/usr/bin/env bash
# Build the whole Lumen platform on a local kind cluster:
#   kube-prometheus-stack (Prometheus Operator, Prometheus, Alertmanager, Grafana),
#   Loki, Tempo, the OTel Collector and both services.
# Needs: docker, kind, kubectl, helm.
set -euo pipefail

CLUSTER=${CLUSTER:-lumen}
IMAGE=ghcr.io/fred2030/lumen-services:latest
KPS_VERSION=94.5.0
LOKI_VERSION=7.7.0
TEMPO_VERSION=1.24.4
cd "$(dirname "$0")/.."

if ! kind get clusters | grep -qx "$CLUSTER"; then
  kind create cluster --name "$CLUSTER" --wait 120s
fi
kubectl config use-context "kind-$CLUSTER" >/dev/null

echo "==> Helm repositories"
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null
helm repo add grafana https://grafana.github.io/helm-charts >/dev/null
helm repo update >/dev/null

echo "==> Observability backends (namespace: observability)"
kubectl create namespace observability --dry-run=client -o yaml | kubectl apply -f - >/dev/null
helm upgrade --install kps prometheus-community/kube-prometheus-stack --version "$KPS_VERSION" \
  -n observability -f k8s/values/kube-prometheus-stack.yaml --wait --timeout 10m
helm upgrade --install loki grafana/loki --version "$LOKI_VERSION" \
  -n observability -f k8s/values/loki.yaml --wait --timeout 10m
helm upgrade --install tempo grafana/tempo --version "$TEMPO_VERSION" \
  -n observability -f k8s/values/tempo.yaml --wait --timeout 10m

echo "==> Grafana dashboard"
kubectl -n observability create configmap lumen-dashboards \
  --from-file=observability/grafana/dashboards/ --dry-run=client -o yaml \
  | kubectl label --local -f - grafana_dashboard=1 -o yaml \
  | kubectl annotate --local -f - grafana_folder=Lumen -o yaml \
  | kubectl apply -f - >/dev/null

echo "==> Services image"
docker build -q -t "$IMAGE" services >/dev/null
kind load docker-image "$IMAGE" --name "$CLUSTER"

echo "==> Lumen apps (namespace: lumen)"
kubectl apply -k k8s/apps
kubectl -n lumen rollout restart deployment/orders deployment/inventory >/dev/null
kubectl -n lumen rollout status deployment/otel-collector --timeout=180s
kubectl -n lumen rollout status deployment/orders --timeout=180s
kubectl -n lumen rollout status deployment/inventory --timeout=180s

cat <<EOF

Lumen is running on kind-$CLUSTER. In separate terminals:
  kubectl -n observability port-forward svc/kps-grafana 3000:80        # Grafana  (admin / lumen-admin)
  kubectl -n observability port-forward svc/kps-prometheus 9090:9090   # Prometheus
  kubectl -n lumen port-forward svc/orders 8000:8000                   # orders API
Then generate traffic:  k6 run load/orders.js   or   python scripts/verify_signals.py
Tear down:             ./scripts/kind-down.sh
EOF
