"""Cliente mínimo de la API REST de Prefect.

Control crea los flow runs; no ejecuta el pipeline. Prefect sigue siendo el
orquestador y el worker el que hace el trabajo.
"""

from __future__ import annotations

import os

import httpx

PREFECT_API_URL = os.getenv("PREFECT_API_URL", "http://prefect-server:4200/api").rstrip("/")
TIMEOUT = float(os.getenv("PREFECT_TIMEOUT", "20"))


class PrefectError(RuntimeError):
    pass


def _deployment(deployment_name: str) -> dict:
    try:
        response = httpx.get(
            f"{PREFECT_API_URL}/deployments/name/{deployment_name}", timeout=TIMEOUT
        )
    except httpx.HTTPError as exc:
        raise PrefectError(f"No se pudo conectar con Prefect: {exc}") from exc
    if response.status_code >= 400:
        raise PrefectError(
            f"Deployment {deployment_name} -> HTTP {response.status_code}: "
            f"{response.text[:300]}"
        )
    return response.json()


def create_flow_run(
    deployment_name: str,
    parameters: dict,
    scheduled_time: str | None = None,
) -> dict:
    deployment = _deployment(deployment_name)
    merged = {**(deployment.get("parameters") or {}), **parameters}
    payload: dict = {"parameters": merged}
    if scheduled_time:
        payload["state"] = {
            "type": "SCHEDULED",
            "name": "Scheduled",
            "state_details": {"scheduled_time": scheduled_time},
        }
    try:
        response = httpx.post(
            f"{PREFECT_API_URL}/deployments/{deployment['id']}/create_flow_run",
            json=payload,
            timeout=TIMEOUT,
        )
    except httpx.HTTPError as exc:
        raise PrefectError(f"No se pudo crear el flow run: {exc}") from exc
    if response.status_code >= 400:
        raise PrefectError(
            f"create_flow_run -> HTTP {response.status_code}: {response.text[:500]}"
        )
    return response.json()


def cancel_flow_run(flow_run_id: str | None) -> None:
    if not flow_run_id:
        return
    try:
        httpx.post(
            f"{PREFECT_API_URL}/flow_runs/{flow_run_id}/set_state",
            json={"state": {"type": "CANCELLED", "name": "Cancelled"}},
            timeout=TIMEOUT,
        )
    except httpx.HTTPError:
        # Cancelar es best-effort; si falla, el flow comprobará el estado del
        # clip en control antes de subir y se saltará la subida.
        pass
