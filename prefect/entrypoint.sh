#!/usr/bin/env bash
# Arranque idempotente del worker de Prefect:
#   1. Espera a que la API del server esté lista.
#   2. Crea el work pool (process) si no existe.
#   3. Crea/actualiza los límites globales de concurrencia (gcl).
#   4. Registra los deployments de prefect.yaml.
#   5. Arranca el worker.
set -euo pipefail

export PREFECT_API_URL="${PREFECT_API_URL:-http://prefect-server:4200/api}"
POOL="${PREFECT_WORK_POOL:-tk-clip-pool}"

echo "[worker] Esperando a la API de Prefect en ${PREFECT_API_URL} ..."
until python - <<'PY'
import os, sys, httpx
url = os.environ["PREFECT_API_URL"].rstrip("/") + "/health"
try:
    sys.exit(0 if httpx.get(url, timeout=3).status_code == 200 else 1)
except Exception:
    sys.exit(1)
PY
do
  sleep 3
done
echo "[worker] API lista."

# --- Work pool ---
if prefect work-pool create "${POOL}" --type process >/dev/null 2>&1; then
  echo "[worker] work pool '${POOL}' creado."
else
  echo "[worker] work pool '${POOL}' ya existente."
fi

# --- Límites globales de concurrencia (idempotente) ---
# En Prefect 3 el límite va como opción `--limit`, no como argumento posicional.
create_gcl() {
  local name="$1" limit="$2"
  if prefect gcl create "${name}" --limit "${limit}" >/dev/null 2>&1; then
    echo "[worker] gcl ${name} = ${limit} (creado)"
  else
    prefect gcl update "${name}" --limit "${limit}" >/dev/null
    echo "[worker] gcl ${name} = ${limit} (actualizado)"
  fi
}

# 1 réplica de editor, sin GPU: 1 render a la vez.
create_gcl editor-9x16 1
# 1 modelo Whisper en memoria (CPU).
create_gcl whisper 1
# DeepSeek: una llamada a plan-cuts a la vez (la generación es secuencial).
create_gcl deepseek 1
# Descargas simultáneas (evitar throttling de YouTube).
create_gcl downloader 2
# La API de TikTok publica de una en una.
create_gcl tiktok-publish 1

# --- Deployments ---
echo "[worker] Registrando deployments de /app/prefect.yaml ..."
prefect deploy --all --prefect-file /app/prefect.yaml

echo "[worker] Arrancando worker en el pool ${POOL} ..."
exec prefect worker start --pool "${POOL}"
