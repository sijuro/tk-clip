#!/usr/bin/env bash
# Genera/compara manifiestos de paridad entre n8n y Prefect.
# Se ejecuta con la imagen oficial de Prefect, montando el repo completo para
# que los manifiestos vean videos/transcripts y videos/clips.
#
#   ./prefect/scripts/parity.sh build --video videos/<id>.mp4 --out /tmp/n8n.json
#   ./prefect/scripts/parity.sh build --video videos/<id>.mp4 --out /tmp/prefect.json
#   ./prefect/scripts/parity.sh compare /tmp/n8n.json /tmp/prefect.json
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

docker run --rm \
  -v "$REPO_ROOT":/work \
  -w /work \
  -e PYTHONPATH=/work/prefect \
  prefecthq/prefect:3-latest \
  python -m parity.manifest "$@"
