"""Compara dos manifiestos de ejecución y clasifica las diferencias.

Reglas:
- REQUERIDO (falla): transcripción (hash del texto), nº de cortes, nº de clips,
  resolución/códecs de cada clip y duración del clip frente a su corte.
- TOLERANTE (aviso): fronteras exactas de los cortes, porque los genera un LLM
  (DeepSeek) y no son reproducibles entre ejecuciones.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Check:
    name: str
    ok: bool
    required: bool
    detail: str = ""


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)

    def add(self, name: str, ok: bool, *, required: bool = True, detail: str = "") -> None:
        self.checks.append(Check(name, bool(ok), required, detail))

    @property
    def failures(self) -> list[Check]:
        return [c for c in self.checks if c.required and not c.ok]

    @property
    def warnings(self) -> list[Check]:
        return [c for c in self.checks if not c.required and not c.ok]

    @property
    def passed(self) -> bool:
        return not self.failures


def _iou(a: dict, b: dict) -> float:
    inter = max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))
    union = max(a["end"], b["end"]) - min(a["start"], b["start"])
    return inter / union if union > 0 else 0.0


def cuts_similarity(cuts_a: list[dict], cuts_b: list[dict]) -> float:
    """IoU medio del mejor emparejamiento greedy entre dos listas de cortes."""
    if not cuts_a or not cuts_b:
        return 0.0
    candidates = sorted(
        ((_iou(x, y), i, j) for i, x in enumerate(cuts_a) for j, y in enumerate(cuts_b)),
        reverse=True,
    )
    used_a: set[int] = set()
    used_b: set[int] = set()
    total = 0.0
    for score, i, j in candidates:
        if i in used_a or j in used_b:
            continue
        used_a.add(i)
        used_b.add(j)
        total += score
    return total / max(len(cuts_a), len(cuts_b))


def compare_manifests(
    a: dict,
    b: dict,
    *,
    duration_tol: float = 1.0,
    size_tol_pct: float = 0.10,
    allow_transcription_diff: bool = False,
    cuts_similarity_min: float = 0.5,
) -> Report:
    report = Report()

    # --- Transcripción (determinista con el mismo modelo de Whisper) ---
    ta, tb = a.get("transcription") or {}, b.get("transcription") or {}
    if ta and tb:
        report.add(
            "transcription.language",
            ta.get("language") == tb.get("language"),
            detail=f"{ta.get('language')} vs {tb.get('language')}",
        )
        same = ta.get("text_sha256") == tb.get("text_sha256")
        report.add(
            "transcription.text_sha256",
            same,
            required=not allow_transcription_diff,
            detail="texto idéntico" if same else "texto distinto (¿modelo/idioma de Whisper diferentes?)",
        )
    else:
        report.add(
            "transcription.presente",
            False,
            required=False,
            detail="falta transcripción en algún manifiesto",
        )

    # --- Plan de cortes ---
    pa, pb = a.get("plan") or {}, b.get("plan") or {}
    report.add(
        "plan.count",
        pa.get("count") == pb.get("count"),
        detail=f"{pa.get('count')} vs {pb.get('count')} cortes",
    )
    similitud = cuts_similarity(pa.get("cuts") or [], pb.get("cuts") or [])
    report.add(
        "plan.cuts_similarity",
        similitud >= cuts_similarity_min,
        required=False,
        detail=f"IoU medio={similitud:.2f} (los cortes los genera el LLM y pueden variar)",
    )

    # --- Clips ---
    ca, cb = a.get("clips") or [], b.get("clips") or []
    report.add("clips.count", len(ca) == len(cb), detail=f"{len(ca)} vs {len(cb)} clips")
    if ca and all(c.get("width") is None for c in ca):
        report.add(
            "clips.metadata",
            False,
            required=False,
            detail="ffprobe no disponible: no se comparó resolución/códecs",
        )
    for i, (x, y) in enumerate(zip(ca, cb)):
        for field_name in ("width", "height", "video_codec", "has_audio"):
            report.add(
                f"clips[{i}].{field_name}",
                x.get(field_name) == y.get(field_name),
                detail=f"{x.get(field_name)} vs {y.get(field_name)}",
            )
        da, db = x.get("duration"), y.get("duration")
        if da is not None and db is not None:
            report.add(
                f"clips[{i}].duration",
                abs(da - db) <= duration_tol,
                detail=f"{da} vs {db} (tol {duration_tol}s)",
            )
        sa, sb = x.get("size"), y.get("size")
        if sa and sb:
            report.add(
                f"clips[{i}].size",
                abs(sa - sb) <= size_tol_pct * max(sa, sb),
                required=False,
                detail=f"{sa} vs {sb} bytes (tol {int(size_tol_pct * 100)}%)",
            )

    return report
