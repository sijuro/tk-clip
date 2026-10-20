"""Tests del comparador de manifiestos (paridad n8n vs Prefect)."""

from parity.compare import compare_manifests, cuts_similarity


def _clip(idx: int, **over):
    base = {
        "name": f"{idx}.mp4",
        "duration": 40.0,
        "width": 1080,
        "height": 1920,
        "video_codec": "h264",
        "audio_codec": "aac",
        "has_audio": True,
        "size": 1_000_000,
    }
    base.update(over)
    return base


def _manifest(**over):
    base = {
        "video": {"filename": "v.mp4", "file_id": "v", "duration": 120.0, "width": 1920, "height": 1080},
        "transcription": {"language": "es", "sentences": 3, "words": 10, "text_sha256": "abc"},
        "plan": {
            "count": 2,
            "cuts": [{"start": 0.0, "end": 40.0, "sign": "a"}, {"start": 40.0, "end": 80.0, "sign": "b"}],
            "cuts_sha256": "z",
        },
        "clips": [_clip(0), _clip(1)],
    }
    base.update(over)
    return base


def test_manifiestos_identicos_pasan():
    assert compare_manifests(_manifest(), _manifest()).passed


def test_distinto_numero_de_clips_falla():
    b = _manifest(clips=[_clip(0)])
    assert not compare_manifests(_manifest(), b).passed


def test_resolucion_distinta_falla():
    b = _manifest(clips=[_clip(0, height=1080), _clip(1)])
    assert not compare_manifests(_manifest(), b).passed


def test_texto_de_transcripcion_distinto_falla_por_defecto():
    b = _manifest(transcription={"language": "es", "sentences": 3, "words": 10, "text_sha256": "otro"})
    assert not compare_manifests(_manifest(), b).passed
    # Con el flag, la diferencia de transcripción baja a aviso.
    assert compare_manifests(_manifest(), b, allow_transcription_diff=True).passed


def test_cortes_distintos_solo_avisan():
    b = _manifest(
        plan={
            "count": 2,
            "cuts": [{"start": 5.0, "end": 45.0, "sign": "x"}, {"start": 90.0, "end": 120.0, "sign": "y"}],
            "cuts_sha256": "diferente",
        }
    )
    rep = compare_manifests(_manifest(), b)
    assert rep.passed  # el LLM puede mover los cortes
    assert any(c.name == "plan.cuts_similarity" for c in rep.warnings)


def test_similitud_iou():
    a = [{"start": 0.0, "end": 40.0}]
    assert cuts_similarity(a, a) == 1.0
    assert cuts_similarity(a, [{"start": 100.0, "end": 140.0}]) == 0.0
