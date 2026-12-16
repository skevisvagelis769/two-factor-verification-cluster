#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
PIDS=.pf.pids
CTRL="kubectl -n edge exec deploy/failover-controller --"

forward_loop() {  # $1=ns $2=svc $3=local port $4=remote port ; reconnects when helm replaces the pod
  ( while true; do kubectl -n "$1" port-forward "svc/$2" "$3:$4" >/dev/null 2>&1 || true; sleep 1; done ) &
  echo $! >> $PIDS
}

case "${1:-help}" in
  up)
    command -v helm >/dev/null || { echo "helm not found"; exit 1; }
    minikube status >/dev/null 2>&1 || minikube start
    IMAGE="twover-controller:1.2"                 # bump this when controller.py changes
    eval "$(minikube docker-env)"
    docker build -t "$IMAGE" . || { echo "image build FAILED"; exit 1; }
    eval "$(minikube docker-env -u)" 
    helm upgrade --install primary charts/demo-app -n primary --create-namespace --set site=primary --set replicas=1 --wait --timeout 180s
    helm upgrade --install dr      charts/demo-app -n dr      --create-namespace --set site=dr      --set replicas=0 --wait
    helm upgrade --install edge    charts/edge-proxy -n edge  --create-namespace --set upstream=primary --set fenced=false --wait --timeout 180s
    helm upgrade --install failover-controller charts/failover-controller -n edge --set image="$IMAGE" --wait --timeout 60s    
    echo "Cluster ready. Next: ./demo.sh forward" ;;
  forward)
    ./demo.sh unforward
    forward_loop edge    edge-proxy          8080 80
    forward_loop primary demo-app            8081 80
    forward_loop edge    failover-controller 9000 9000
    sleep 3; echo "edge -> :8080   primary direct -> :8081   controller webhook -> :9000" ;;
  unforward)
    [ -f $PIDS ] && xargs kill < $PIDS 2>/dev/null || true
    pkill -f 'port-forward svc/(edge-proxy|demo-app|failover-controller)' 2>/dev/null || true
    rm -f $PIDS ;;
  logs)   kubectl -n edge logs -f deploy/failover-controller ;;
  status)
    helm ls -A
    kubectl get pods -n primary; kubectl get pods -n dr; kubectl get pods -n edge
    echo "--- edge config:"; helm get values edge -n edge | grep -E "upstream|fenced"
    echo "--- GET via edge:";  curl -s -m 3 localhost:8080/ || echo "(no answer)"; echo
    echo "--- POST via edge:"; curl -s -m 3 -X POST localhost:8080/write || echo "(no answer)"; echo ;;
  break)  curl -s -X POST localhost:8081/break; echo ;;
  alert)  curl -s -X POST localhost:9000/alert -H 'Content-Type: application/json' \
            -d '{"alerts":[{"labels":{"alertname":"PredictiveZoneDegradation"},"status":"firing"}]}'; echo ;;
  reset)
    curl -s -X POST localhost:8081/fix >/dev/null 2>&1 || true
    $CTRL python3 /app/controller.py reset ;;
  down)
    ./demo.sh unforward
    for r in failover-controller edge; do helm uninstall "$r" -n edge 2>/dev/null || true; done
    for r in primary dr; do helm uninstall "$r" -n "$r" 2>/dev/null || true; done
    kubectl delete ns primary dr edge --ignore-not-found
    kubectl delete clusterrole edge-failover-controller --ignore-not-found ;;
  *) echo "usage: $0 {up|forward|logs|status|break|alert|reset|down}" ;;
esac
