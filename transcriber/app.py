import glob
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone

# --- CUDA runtime libs instaladas vía pip (cuBLAS/cuDNN 9) ---
# Deben estar en LD_LIBRARY_PATH antes de importar faster_whisper (CTranslate2).
def _configure_ld_library_path():
    libs = []
    for pattern in (
        "/usr/local/lib/python*/site-packages/nvidia/cublas/lib",
        "/usr/local/lib/python*/site-packages/nvidia/cudnn/lib",
        "/usr/local/lib/python*/site-packages/nvidia/cuda_runtime/lib",
    ):
        libs.extend(glob.glob(pattern))
    if libs:
        current = os.environ.get("LD_LIBRARY_PATH", "")
        os.environ["LD_LIBRARY_PATH"] = ":".join(libs) + (os.pathsep + current if current else "")


_configure_ld_library_path()

HF_HOME = os.environ.setdefault("HF_HOME", "/data/hf-cache")
os.makedirs(HF_HOME, exist_ok=True)

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from faster_whisper import WhisperModel
from openai import OpenAI

logger = logging.getLogger("transcriber")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
    logger.propagate = False

app = FastAPI(title="transcriber")

# --- Directorios ---
VIDEO_DIR = "/data/videos"
TRANSCRIPTS_DIR = os.path.join(VIDEO_DIR, "transcripts")
os.makedirs(TRANSCRIPTS_DIR, exist_ok=True)

# --- Config Whisper ---
MODEL_SIZE = os.getenv("WHISPER_MODEL", "base")
DEVICE = os.getenv("WHISPER_DEVICE", "auto").lower()
COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "auto").lower()

# --- Config DeepSeek ---
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")

# --- Reglas de cortes ---
CLIP_MIN_SECONDS = float(os.getenv("CLIP_MIN_SECONDS", "30"))
CLIP_MAX_SECONDS = float(os.getenv("CLIP_MAX_SECONDS", "60"))
# 1 corte por cada CUTS_PER_SECONDS segundos de vídeo.
CUTS_PER_SECONDS = float(os.getenv("CUTS_PER_SECONDS", "300"))
MIN_CUTS = int(os.getenv("MIN_CUTS", "1"))
# Tolerancia (s) para no rechazar cortes que se desvíen 1s del rango.
DURATION_TOLERANCE = float(os.getenv("DURATION_TOLERANCE", "0.5"))
# Intentos de corrección a DeepSeek manteniendo el contexto de la conversación.
MAX_ATTEMPTS = int(os.getenv("MAX_ATTEMPTS", "3"))

SENTENCE_END_CHARS = (".", "!", "?", "…")

_model = None
_model_lock = threading.Lock()
_transcribe_lock = threading.Lock()


# --- Modelos de petición ---
class TranscribeRequest(BaseModel):
    path: str
    language: str | None = None


class PlanCutsRequest(BaseModel):
    path: str
    language: str | None = None
    min_seconds: float | None = None
    max_seconds: float | None = None
    clip_min_seconds: float | None = None
    clip_max_seconds: float | None = None
    clips_per_minute: float | None = Field(default=None, gt=0)
    extra_rules: str | None = Field(default=None, max_length=4000)


# --- Utilidades de ficheros ---
def safe_video_path(path: str) -> str:
    resolved = os.path.realpath(path)
    if not resolved.startswith(os.path.realpath(VIDEO_DIR) + os.sep):
        raise HTTPException(status_code=400, detail="path fuera del directorio permitido.")
    if not os.path.isfile(resolved):
        raise HTTPException(status_code=404, detail="El archivo de entrada no existe.")
    return resolved


def _transcription_key(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0]


# --- Whisper ---
_CUDA_COMPUTE_TYPES = ("float16", "int8_float16", "int8", "float32")


def _candidates():
    if DEVICE == "cpu":
        return [("cpu", "int8")]

    if COMPUTE_TYPE != "auto":
        cuda = [("cuda", COMPUTE_TYPE)]
    else:
        cuda = [("cuda", ct) for ct in _CUDA_COMPUTE_TYPES]

    if DEVICE == "cuda":
        return cuda
    return cuda + [("cpu", "int8")]


def _load_model():
    global _model
    if _model is not None:
        return _model
    with _model_lock:
        if _model is not None:
            return _model
        for device, compute_type in _candidates():
            try:
                logger.info("Cargando Whisper '%s' en device=%s compute_type=%s", MODEL_SIZE, device, compute_type)
                _model = WhisperModel(MODEL_SIZE, device=device, compute_type=compute_type)
                logger.info("Modelo cargado en %s (%s)", device, compute_type)
                return _model
            except Exception as exc:
                logger.warning("No se pudo cargar en %s/%s: %s", device, compute_type, exc)
        raise RuntimeError("No se pudo cargar Whisper en ningún backend (CUDA ni CPU).")


def group_words_into_sentences(words, max_gap=0.8, max_duration=12.0):
    sentences = []
    current = []
    for w in words:
        text = (w.word or "").strip()
        if not text:
            continue
        if current:
            gap = w.start - current[-1].end
            if gap > max_gap:
                sentences.append(current)
                current = []
        current.append(w)
        duration = w.end - current[0].start
        if text.endswith(SENTENCE_END_CHARS) or duration >= max_duration:
            sentences.append(current)
            current = []
    if current:
        sentences.append(current)
    return sentences


def _transcribe(path: str, language: str | None) -> dict:
    model = _load_model()
    started = time.time()
    try:
        with _transcribe_lock:
            segments, info = model.transcribe(path, word_timestamps=True, language=language)
            words = []
            for segment in segments:
                for word in (segment.words or []):
                    if (word.word or "").strip():
                        words.append(word)
    except Exception as exc:
        logger.error("Error durante la transcripción: %s", exc)
        raise HTTPException(status_code=500, detail=f"Error durante la transcripción: {exc}")

    sentence_groups = group_words_into_sentences(words)
    sentences = [
        {
            "start": round(group[0].start, 3),
            "end": round(group[-1].end, 3),
            "text": " ".join((w.word or "").strip() for w in group).strip(),
        }
        for group in sentence_groups
    ]
    word_list = [
        {"word": (w.word or "").strip(), "start": round(w.start, 3), "end": round(w.end, 3)}
        for w in words
    ]

    logger.info(
        "Transcripción completada en %.1fs: idioma=%s, %s palabras, %s frases",
        time.time() - started, info.language, len(word_list), len(sentences),
    )
    return {
        "language": info.language,
        "duration": round(info.duration, 3) if getattr(info, "duration", None) else None,
        "text": " ".join(s["text"] for s in sentences),
        "sentences": sentences,
        "words": word_list,
    }


def get_transcription(path: str, language: str | None) -> dict:
    key = _transcription_key(path)
    json_path = os.path.join(TRANSCRIPTS_DIR, f"{key}.json")
    if os.path.isfile(json_path):
        with open(json_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if language is None or data.get("language") == language:
            logger.info("Transcripción cargada desde caché: %s", json_path)
            return data
    data = _transcribe(path, language)
    with open(json_path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    logger.info("Transcripción guardada en %s", json_path)
    return data


# --- DeepSeek ---
def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _normalize_cuts(cuts, duration, min_seconds, max_seconds):
    result = []
    for c in cuts:
        try:
            start = float(c.get("start"))
            end = float(c.get("end"))
        except (TypeError, ValueError):
            continue
        start = max(0.0, min(start, duration))
        end = max(0.0, min(end, duration))
        if end - start <= 0:
            continue
        cut = {"start": round(start, 3), "end": round(end, 3)}
        sign = (c.get("sign") or "").strip()
        if sign:
            cut["sign"] = sign
        title = str(c.get("title") or "").strip()
        if title:
            cut["title"] = title
        result.append(cut)
    result.sort(key=lambda c: c["start"])
    merged = []
    for c in result:
        if merged and c["start"] < merged[-1]["end"]:
            merged[-1]["end"] = max(merged[-1]["end"], c["end"])
            if "sign" not in merged[-1] and "sign" in c:
                merged[-1]["sign"] = c["sign"]
            if "title" not in merged[-1] and "title" in c:
                merged[-1]["title"] = c["title"]
        else:
            merged.append(c)
    return merged


def _resolve_clips_per_minute(clips_per_minute: float | None) -> float:
    if clips_per_minute is not None:
        # Valor explícito de la campaña/petición: nunca se sustituye por el env.
        return clips_per_minute
    # Fallback para ejecuciones manuales sin campaña.
    # Por defecto, 1 corte cada CUTS_PER_SECONDS segundos -> clips por minuto.
    return 60.0 / CUTS_PER_SECONDS


def _expected_cut_count(duration: float, clips_per_minute: float | None = None) -> int:
    cpm = _resolve_clips_per_minute(clips_per_minute)
    return max(MIN_CUTS, int(duration / 60.0 * cpm))


def validate_cuts(cuts, duration, min_seconds, max_seconds, expected_cuts, clips_per_minute=None):
    errors = []
    if not cuts:
        return ["No se devolvió ningún corte."]

    if len(cuts) != expected_cuts:
        cpm = _resolve_clips_per_minute(clips_per_minute)
        errors.append(
            f"Se esperaban {expected_cuts} corte(s) ({cpm:g} clips/min de vídeo) "
            f"pero se devolvieron {len(cuts)}."
        )

    for i, c in enumerate(cuts, 1):
        start = c.get("start")
        end = c.get("end")
        if start is None or end is None:
            errors.append(f"Corte {i}: falta 'start' o 'end'.")
            continue
        cut_duration = end - start
        if cut_duration < min_seconds - DURATION_TOLERANCE:
            errors.append(
                f"Corte {i} ({start}-{end}): dura {cut_duration:.1f}s, por debajo del mínimo de {min_seconds}s."
            )
        if cut_duration > max_seconds + DURATION_TOLERANCE:
            errors.append(
                f"Corte {i} ({start}-{end}): dura {cut_duration:.1f}s, por encima del máximo de {max_seconds}s."
            )
        if start < 0 or end > duration:
            errors.append(f"Corte {i} ({start}-{end}): fuera de la duración del vídeo (0-{duration:.1f}s).")

    sorted_cuts = sorted((c for c in cuts if c.get("start") is not None), key=lambda c: c["start"])
    for a, b in zip(sorted_cuts, sorted_cuts[1:]):
        if b["start"] < a["end"]:
            errors.append(f"Los cortes {a['start']}-{a['end']} y {b['start']}-{b['end']} se solapan.")

    return errors


def _correction_prompt(errors) -> str:
    lines = "\n".join(f"- {e}" for e in errors)
    return (
        "Tu respuesta anterior no cumple las reglas. Corrige únicamente lo siguiente y responde "
        'otra vez con JSON válido, con la misma estructura '
        '{"cuts": [{"start": <segundos>, "end": <segundos>, "sign": "<texto del cartel>", '
        '"title": "<título opcional de TikTok>"}, ...]}:\n'
        + lines
    )


def save_cuts(path: str, cuts: list, duration: float, min_seconds: float, max_seconds: float,
              clips_per_minute: float | None = None, extra_rules: str | None = None) -> str:
    key = _transcription_key(path)
    json_path = os.path.join(TRANSCRIPTS_DIR, f"{key}.cuts.json")
    payload = {
        "source": path,
        "duration": duration,
        "min_seconds": min_seconds,
        "max_seconds": max_seconds,
        "clips_per_minute": _resolve_clips_per_minute(clips_per_minute),
        "extra_rules": (extra_rules or "").strip() or None,
        "model": DEEPSEEK_MODEL,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "cuts": cuts,
    }
    with open(json_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    logger.info("Cortes de DeepSeek guardados en %s", json_path)
    return json_path


def _resolve_clip_limits(min_seconds, max_seconds, clip_min_seconds, clip_max_seconds):
    min_s = clip_min_seconds if clip_min_seconds is not None else min_seconds
    max_s = clip_max_seconds if clip_max_seconds is not None else max_seconds
    if min_s is None:
        min_s = CLIP_MIN_SECONDS
    if max_s is None:
        max_s = CLIP_MAX_SECONDS
    return min_s, max_s


def plan_cuts_with_llm(transcription: dict, duration: float, min_seconds: float, max_seconds: float,
                       path: str, clips_per_minute: float | None = None,
                       extra_rules: str | None = None) -> list:
    if not DEEPSEEK_API_KEY:
        raise HTTPException(status_code=500, detail="DEEPSEEK_API_KEY no configurada.")

    # Solo se envía a DeepSeek la transcripción por frases (`sentences`), nunca la
    # palabra a palabra (`words`), para minimizar el consumo de tokens. `words` solo
    # la consume el editor para quemar los subtítulos karaoke.
    sentences = transcription.get("sentences", [])
    lines = [f"{s['start']:.2f}-{s['end']:.2f}: {s['text']}" for s in sentences]
    context = "\n".join(lines)

    expected_cuts = _expected_cut_count(duration, clips_per_minute)
    cpm = _resolve_clips_per_minute(clips_per_minute)
    logger.info(
        "Planificando cortes: duración=%.1fs, objetivo=%d corte(s) [%.0f-%.0fs] (%.2f clips/min). "
        "Enviando a DeepSeek %d frases (%d caracteres, sin timestamps de palabra).",
        duration, expected_cuts, min_seconds, max_seconds, cpm, len(sentences), len(context),
    )

    system = (
        "Eres un experto editor de vídeo especializado en la creación de clips virales para TikTok, Shorts y Reels. "
        "Recibes la transcripción de un vídeo con marcas de tiempo "
        "por frase y debes seleccionar los mejores cortes para clips verticales de 9:16. "
        "Responde ÚNICAMENTE con JSON válido, sin texto adicional, con esta estructura exacta: "
        '{"cuts": [{"start": <segundos>, "end": <segundos>, "sign": "<texto del cartel>"}, ...]}. '
        f"Reglas: el número de cortes debe ser exactamente {expected_cuts}; "
        f"cada corte debe durar entre {min_seconds} y {max_seconds} segundos; "
        f"los cortes no se solapan y están dentro de la duración total ({duration}s); "
        "cada corte empieza y termina en una pausa o límite de frase (nunca cortes una palabra); "
        "el contenido debe de tener contexto y un cierre claro; "
        "prioriza momentos con contenido interesante, frases completas y enganche, centrándote única y "
        "exclusivamente en las partes potencialmente más virales. "
        "Para cada corte genera un 'sign': una frase gancho corta en una sola línea, sin saltos de línea, que se "
        "mostrará al inicio del clip para retener al espectador. Escribe frases impactantes, misteriosas o "
        "paradójicas inspiradas en la esencia del corte, por ejemplo: "
        "«Lo que nadie te cuenta de... pero que todos cometen» (error imperceptible); "
        "«El secreto que descubrí tras perder todo mi dinero» (revelación prohibida); "
        "«Por qué trabajar más duro te hace más pobre» (paradoja). "
        "Evita spoilers; el sign debe intrigar, no resolver el contenido del corte. "
        "Si las reglas adicionales piden un título distinto al sign, incluye también 'title' en cada corte: "
        "el título de TikTok, en una sola línea y sin menciones ni hashtags (se añaden automáticamente después). "
        "El 'title' no sustituye al cartel; solo cambia el texto que se publica en TikTok. "
        'Ejemplo con título: {"cuts": [{"start": 10, "end": 40, "sign": "...", "title": "..."}]}.'
    )
    extra_rules = (extra_rules or "").strip()
    if extra_rules:
        logger.info("Reglas adicionales para DeepSeek: %d caracteres.", len(extra_rules))
        system += (
            "\n\nReglas adicionales del usuario. Tienen prioridad sobre el estilo, el tono, "
            "la selección de momentos y el texto del título, pero NO pueden cambiar el número "
            "de cortes, las duraciones, la ausencia de solapamientos ni el formato JSON:\n"
            + extra_rules
        )
    user = (
        f"Duración total: {duration}s\n\n"
        "Transcripción (segundos - texto):\n" + context
    )

    client = OpenAI(api_key=DEEPSEEK_API_KEY, base_url=DEEPSEEK_BASE_URL)
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]

    last_error = None
    for attempt in range(MAX_ATTEMPTS):
        logger.info("Llamando a DeepSeek (intento %d/%d)...", attempt + 1, MAX_ATTEMPTS)
        started = time.time()
        try:
            resp = client.chat.completions.create(
                model=DEEPSEEK_MODEL,
                messages=messages,
                response_format={"type": "json_object"},
                extra_body={"thinking": {"type": "enabled"}},
                stream=False,
            )
        except Exception as exc:
            last_error = str(exc)
            logger.warning("Intento %d de DeepSeek falló: %s", attempt + 1, exc)
            continue

        content = resp.choices[0].message.content or ""
        logger.info("DeepSeek respondió en %.1fs (%d caracteres).", time.time() - started, len(content))

        try:
            data = json.loads(_strip_fences(content))
        except Exception as exc:
            last_error = f"JSON inválido: {exc}"
            logger.warning("Intento %d: la respuesta no es JSON válido: %s", attempt + 1, exc)
            messages.append({"role": "assistant", "content": content})
            messages.append({"role": "user", "content": _correction_prompt(["La respuesta no es JSON válido."])})
            continue

        cuts = _normalize_cuts(data.get("cuts", []), duration, min_seconds, max_seconds)
        errors = validate_cuts(cuts, duration, min_seconds, max_seconds, expected_cuts, clips_per_minute)
        if not errors:
            logger.info("Cortes válidos tras %d intento(s): %d cortes.", attempt + 1, len(cuts))
            save_cuts(path, cuts, duration, min_seconds, max_seconds, clips_per_minute, extra_rules)
            return cuts

        last_error = "; ".join(errors)
        logger.warning(
            "Intento %d: %d cortes no superan la validación: %s",
            attempt + 1, len(cuts), last_error,
        )
        messages.append({"role": "assistant", "content": content})
        messages.append({"role": "user", "content": _correction_prompt(errors)})

    raise HTTPException(status_code=500, detail=f"No se pudieron planificar cortes: {last_error}")


# --- Endpoints ---
@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/transcribe")
def transcribe_endpoint(req: TranscribeRequest):
    path = safe_video_path(req.path)
    logger.info("Solicitud /transcribe para %s", path)
    data = get_transcription(path, req.language)
    return {"status": "success", "path": path, **data}


@app.post("/plan-cuts")
def plan_cuts_endpoint(req: PlanCutsRequest):
    path = safe_video_path(req.path)
    transcription = get_transcription(path, req.language)
    duration = transcription.get("duration")
    if not duration:
        raise HTTPException(status_code=500, detail="No se pudo determinar la duración del vídeo.")

    min_s, max_s = _resolve_clip_limits(req.min_seconds, req.max_seconds, req.clip_min_seconds, req.clip_max_seconds)
    if duration < min_s:
        raise HTTPException(
            status_code=400,
            detail=f"El vídeo ({duration}s) es más corto que la duración mínima de corte ({min_s}s).",
        )

    logger.info(
        "Solicitud /plan-cuts para %s (duración %.1fs, rango %.0f-%.0fs, %.2f clips/min)",
        path, duration, min_s, max_s, _resolve_clips_per_minute(req.clips_per_minute),
    )
    cuts = plan_cuts_with_llm(
        transcription,
        duration,
        min_s,
        max_s,
        path,
        req.clips_per_minute,
        req.extra_rules,
    )
    return {
        "status": "success",
        "path": path,
        "duration": duration,
        "clips_per_minute": _resolve_clips_per_minute(req.clips_per_minute),
        "expected_cuts": _expected_cut_count(duration, req.clips_per_minute),
        "cuts": cuts,
    }
