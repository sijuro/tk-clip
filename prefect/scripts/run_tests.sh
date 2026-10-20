#!/usr/bin/env bash
# Ejecuta los tests offline (no necesitan servicios ni server de Prefect)
# usando la imagen oficial de Prefect, que ya trae el runtime instalado.
set -euo pipefail
cd "$(dirname "$0")/.."

docker run --rm -v "$PWD":/app -w /app prefecthq/prefect:3-latest \
  sh -c "pip install -q -r requirements-dev.txt && python -m pytest"
