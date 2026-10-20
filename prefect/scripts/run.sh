#!/usr/bin/env bash
# Ejecuta el pipeline manualmente, sin `prefect deployment run`.
#
#   ./prefect/scripts/run.sh mi-trabajo.yml
#   ./prefect/scripts/run.sh --url 'https://...' --clip-min 45 --clip-max 90 --publish
#
# Reenvía todos los argumentos a `python -m flows.run` dentro del contenedor.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

exec docker compose exec -T prefect-worker python -m flows.run "$@"
