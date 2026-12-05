#!/bin/sh
set -e

# OPA listens on loopback only; just the app in this container can reach it.
opa run --server --addr=127.0.0.1:8181 /app/policies/decision.rego &

i=0
until python -c "import requests; requests.get('http://127.0.0.1:8181/health', timeout=1).raise_for_status()" 2>/dev/null; do
  i=$((i + 1))
  [ "$i" -ge 60 ] && echo "OPA did not start" && exit 1
  sleep 1
done

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*'
