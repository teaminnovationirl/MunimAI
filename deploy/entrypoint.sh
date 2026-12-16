#!/usr/bin/env bash
# Container entrypoint: bundled Postgres -> migrations -> API/worker -> demo seed.
# The seed runs after the API is up because seeded jobs call the sandbox over HTTP (INV-03).
set -euo pipefail

PORT="${PORT:-7860}"
PGDATA="${PGDATA:-/tmp/pgdata}"
PGBIN="$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -n 1)"

gen_secret() { python -c 'import secrets; print(secrets.token_urlsafe(32))'; }
export SECRET_KEY="${SECRET_KEY:-$(gen_secret)}"
export SANDBOX_API_KEY="${SANDBOX_API_KEY:-$(gen_secret)}"
export DEMO_ADMIN_TOKEN="${DEMO_ADMIN_TOKEN:-$(gen_secret)}"
export DEMO_ADMIN_PASSWORD="${DEMO_ADMIN_PASSWORD:-$(gen_secret)}"
export DEMO_ACCOUNTANT_PASSWORD="${DEMO_ACCOUNTANT_PASSWORD:-demo-ca-pass}"
export SANDBOX_BASE_URL="${SANDBOX_BASE_URL:-http://127.0.0.1:${PORT}/sandbox}"
export APP_BASE_URL="${APP_BASE_URL:-http://127.0.0.1:${PORT}}"
if [ -n "${LLM_API_KEY:-}" ] && [ -z "${LLM_PROVIDER:-}" ]; then export LLM_PROVIDER=gemini; fi

if [ ! -s "${PGDATA}/PG_VERSION" ]; then
  echo "[entrypoint] initialising bundled Postgres in ${PGDATA}"
  "${PGBIN}/initdb" -D "${PGDATA}" -U munim --auth=trust --encoding=UTF8 >/dev/null
fi
"${PGBIN}/pg_ctl" -D "${PGDATA}" -l /tmp/postgres.log -w \
  -o "-c listen_addresses=127.0.0.1 -c port=5432 -c unix_socket_directories=/tmp" start
"${PGBIN}/createdb" -h 127.0.0.1 -U munim munim 2>/dev/null || true

cd /app/backend
alembic upgrade head

echo "[entrypoint] starting API on :${PORT}"
uvicorn app.main:app --host 0.0.0.0 --port "${PORT}" --proxy-headers --forwarded-allow-ips='*' &
API_PID=$!
trap 'kill ${API_PID} 2>/dev/null; "${PGBIN}/pg_ctl" -D "${PGDATA}" -m fast stop' TERM INT

for _ in $(seq 1 90); do
  if python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:${PORT}/health', timeout=2)" 2>/dev/null; then
    break
  fi
  sleep 1
done

echo "[entrypoint] seeding demo stage ${DEMO_SEED_STAGE:-month_end}"
python -m scripts.seed --if-empty --stage="${DEMO_SEED_STAGE:-month_end}" \
  || echo "[entrypoint] ERROR: seed failed; the API keeps running so logs stay visible" >&2

wait "${API_PID}"
