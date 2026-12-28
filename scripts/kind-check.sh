#!/usr/bin/env bash
set -euo pipefail
port="${LAB_PORT:-18081}"
ctx="kind-${CLUSTER:-enterprise-ai}"
mkdir -p .local
kubectl --context "$ctx" -n enterprise-ai port-forward service/enterprise-ai-api "$port:8080" >.local/forward.log 2>&1 &
child=$!
trap 'kill "$child" 2>/dev/null || true' EXIT
for i in {1..40}; do
  kill -0 "$child" || { cat .local/forward.log; exit 1; }
  if grep -q 'Forwarding from' .local/forward.log; then
    BASE_URL="http://127.0.0.1:$port" python3 scripts/check.py "$@"
    exit 0
  fi
  sleep 1
done
exit 1
