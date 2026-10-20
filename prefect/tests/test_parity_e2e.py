"""Test end-to-end opcional contra el stack real (perfil `prefect`).

Se salta salvo que se definan `TKCLIP_E2E_URL` (URL de un vídeo) y
`PREFECT_API_URL`. Valida invariantes de los artefactos producidos por Prefect:
un clip por corte, 1080x1920, y duración del clip ≈ duración del corte.
"""

import os

import pytest

E2E_URL = os.getenv("TKCLIP_E2E_URL")

pytestmark = pytest.mark.skipif(
    not E2E_URL or not os.getenv("PREFECT_API_URL"),
    reason="E2E deshabilitado: define TKCLIP_E2E_URL y PREFECT_API_URL",
)


def test_pipeline_invariantes():
    from flows.process_video import process_video

    resultado = process_video(url=E2E_URL, publish=False)

    assert resultado["failed"] == 0, "algún clip falló al renderizar"
    assert len(resultado["clips"]) == len(resultado["cuts"])

    for clip in resultado["clips"]:
        assert clip["width"] == 1080 and clip["height"] == 1920

    for cut, clip in zip(resultado["cuts"], resultado["clips"]):
        duracion_corte = cut["end"] - cut["start"]
        assert abs(clip["duration"] - duracion_corte) <= 0.5
