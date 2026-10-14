import glob
import json
import logging
import os
import re
import subprocess
import sys
import threading
import uuid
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

logger = logging.getLogger("editor")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
    logger.propagate = False

app = FastAPI(title="editor")

# --- Directorios ---
VIDEO_DIR = "/data/videos"
TRANSCRIPTS_DIR = os.path.join(VIDEO_DIR, "transcripts")
CLIPS_DIR = os.path.join(VIDEO_DIR, "clips")
os.makedirs(TRANSCRIPTS_DIR, exist_ok=True)
os.makedirs(CLIPS_DIR, exist_ok=True)

# --- Config Whisper ---
MODEL_SIZE = os.getenv("WHISPER_MODEL", "base")
DEVICE = os.getenv("WHISPER_DEVICE", "auto").lower()
COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "auto").lower()

# --- Config DeepSeek ---
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")

# --- Config de cortes ---
CLIP_MIN_SECONDS = float(os.getenv("CLIP_MIN_SECONDS", "30"))
CLIP_MAX_SECONDS = float(os.getenv("CLIP_MAX_SECONDS", "60"))

# --- Config Autocrop (embebido en la imagen) ---
AUTOCROP_SCRIPT = os.getenv("AUTOCROP_SCRIPT", "/opt/autocrop-vertical/main.py")
AUTOCROP_QUALITY = os.getenv("AUTOCROP_QUALITY", "balanced")
AUTOCROP_ENCODER = os.getenv("AUTOCROP_ENCODER", "auto")
AUTOCROP_RATIO = os.getenv("AUTOCROP_RATIO", "9:16")

# --- Config salida final ---
CLIP_WIDTH = int(os.getenv("CLIP_WIDTH", "1080"))
CLIP_HEIGHT = int(os.getenv("CLIP_HEIGHT", "1920"))
KEEP_INTERMEDIATES = os.getenv("KEEP_INTERMEDIATES", "false").lower() in ("1", "true", "yes")

SENTENCE_END_CHARS = (".", "!", "?", "…")
WORDS_PER_GROUP = int(os.getenv("WORDS_PER_GROUP", "3"))
SUBTITLE_BASE_COLOR = "&H00C8C8C8"
SUBTITLE_FILL_COLOR = "&H0000FFFF"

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


class ClipRequest(BaseModel):
    input_path: str
    start: float = Field(ge=0)
    end: float = Field(gt=0)


class SubtitleRequest(BaseModel):
    clip_path: str
    words: list[dict]
    start: float = Field(default=0, ge=0)


class ProcessRequest(BaseModel):
    path: str
    language: str | None = None
    min_seconds: float | None = None
    max_seconds: float | None = None


class MakeClipRequest(BaseModel):
    input_path: str
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    language: str | None = None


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


def probe(path: str) -> dict:
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height:format=duration", "-of", "json", path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return {}
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return {}
    stream = (data.get("streams") or [{}])[0]
    fmt = data.get("format") or {}
    duration = fmt.get("duration")
    return {
        "width": stream.get("width"),
        "height": stream.get("height"),
        "duration": float(duration) if duration is not None else None,
    }


def _run(cmd: list, cwd=None) -> str:
    logger.info("Ejecutando: %s", " ".join(cmd))
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        bufsize=1,
        cwd=cwd,
    )
    output = []
    chunk = []
    while True:
        ch = process.stdout.read(1)
        if ch == "":
            break
        if ch in ("\r", "\n"):
            part = "".join(chunk)
            chunk = []
            if part:
                output.append(part)
                sys.stdout.write(part + "\n")
                sys.stdout.flush()
        else:
            chunk.append(ch)
    if chunk:
        part = "".join(chunk)
        output.append(part)
        sys.stdout.write(part + "\n")
        sys.stdout.flush()
    process.wait()
    if process.returncode != 0:
        detail = "\n".join(output)[-2000:]
        raise HTTPException(status_code=500, detail=detail)
    return "\n".join(output)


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

    logger.info("Transcripción: idioma=%s, %s palabras, %s frases", info.language, len(word_list), len(sentences))
    return {
        "language": info.language,
        "duration": getattr(info, "duration", None),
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
        result.append({"start": round(start, 3), "end": round(end, 3)})
    result.sort(key=lambda c: c["start"])
    merged = []
    for c in result:
        if merged and c["start"] < merged[-1]["end"]:
            merged[-1]["end"] = max(merged[-1]["end"], c["end"])
        else:
            merged.append(c)
    return merged


def save_cuts(path: str, cuts: list, duration: float, min_seconds: float, max_seconds: float) -> str:
    key = _transcription_key(path)
    json_path = os.path.join(TRANSCRIPTS_DIR, f"{key}.cuts.json")
    payload = {
        "source": path,
        "duration": duration,
        "min_seconds": min_seconds,
        "max_seconds": max_seconds,
        "model": DEEPSEEK_MODEL,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "cuts": cuts,
    }
    with open(json_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    logger.info("Cortes de DeepSeek guardados en %s", json_path)
    return json_path


def plan_cuts_with_llm(transcription: dict, duration: float, min_seconds: float, max_seconds: float, path: str) -> list:
    if not DEEPSEEK_API_KEY:
        raise HTTPException(status_code=500, detail="DEEPSEEK_API_KEY no configurada.")

    sentences = transcription.get("sentences", [])
    lines = [f"{s['start']:.2f}-{s['end']:.2f}: {s['text']}" for s in sentences]
    context = "\n".join(lines)

    system = (
        "Eres un editor de vídeo para TikTok. Recibes la transcripción de un vídeo con marcas de tiempo "
        "por frase y debes seleccionar los mejores cortes para clips verticales de 9:16. "
        "Responde ÚNICAMENTE con JSON válido, sin texto adicional, con esta estructura exacta: "
        '{"cuts": [{"start": <segundos>, "end": <segundos>}, ...]}. '
        f"Reglas: cada corte debe durar entre {min_seconds} y {max_seconds} segundos; "
        f"los cortes no se solapan y están dentro de la duración total ({duration}s); "
        "cada corte empieza y termina en una pausa o límite de frase (nunca cortes una palabra); "
        "prioriza momentos con contenido interesante, frases completas y enganche; "
        "cubre el vídeo con el mayor número razonable de cortes."
    )
    user = (
        f"Duración total: {duration}s\n\n"
        "Transcripción (segundos - texto):\n" + context
    )

    client = OpenAI(api_key=DEEPSEEK_API_KEY, base_url=DEEPSEEK_BASE_URL)

    last_error = None
    for attempt in range(2):
        try:
            resp = client.chat.completions.create(
                model=DEEPSEEK_MODEL,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                response_format={"type": "json_object"},
                extra_body={"thinking": {"type": "disabled"}},
                stream=False,
            )
            content = resp.choices[0].message.content
            data = json.loads(_strip_fences(content))
            cuts = _normalize_cuts(data.get("cuts", []), duration, min_seconds, max_seconds)
            if cuts:
                save_cuts(path, cuts, duration, min_seconds, max_seconds)
                return cuts
            last_error = "La respuesta no contenía cortes válidos."
        except Exception as exc:
            last_error = str(exc)
            logger.warning("Intento %d de DeepSeek falló: %s", attempt + 1, exc)

    raise HTTPException(status_code=500, detail=f"No se pudieron planificar cortes: {last_error}")


# --- Autocrop + ffmpeg ---
def extract_segment(input_path: str, start: float, end: float, segment_path: str):
    duration = end - start
    _run([
        "ffmpeg", "-y",
        "-ss", str(start),
        "-i", input_path,
        "-t", str(duration),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
        "-c:a", "aac", "-b:a", "192k",
        "-avoid_negative_ts", "make_zero",
        segment_path,
    ])


def autocrop(segment_path: str, out_path: str):
    _run([
        sys.executable, AUTOCROP_SCRIPT,
        "-i", segment_path,
        "-o", out_path,
        "--ratio", AUTOCROP_RATIO,
        "--quality", AUTOCROP_QUALITY,
        "--encoder", AUTOCROP_ENCODER,
    ])


def _ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    cs = int(round(seconds * 100))
    h = cs // 360000
    m = (cs // 6000) % 60
    s = (cs // 100) % 60
    c = cs % 100
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def build_karaoke_ass(words: list, offset: float, width: int, height: int) -> str:
    groups = []
    current = []
    for w in words:
        current.append(w)
        if len(current) >= WORDS_PER_GROUP:
            groups.append(current)
            current = []
    if current:
        groups.append(current)

    fontsize = max(32, int(round(width * 0.075)))
    margin_lr = int(round(width * 0.06))
    margin_v = int(round(height * 0.08))

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\n"
        f"PlayResY: {height}\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,Arial,{fontsize},{SUBTITLE_BASE_COLOR},{SUBTITLE_FILL_COLOR},&H00000000,&H96000000,"
        f"-1,0,0,0,100,100,0,0,1,4,2,2,{margin_lr},{margin_lr},{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    events = []
    for group in groups:
        start = group[0]["start"] - offset
        end = group[-1]["end"] - offset
        parts = []
        for w in group:
            t_start = max(0, int(round((w["start"] - offset - start) * 1000)))
            t_end = max(t_start + 1, int(round((w["end"] - offset - start) * 1000)))
            parts.append(f"{{\\1c{SUBTITLE_BASE_COLOR}&\\t({t_start},{t_end},\\1c{SUBTITLE_FILL_COLOR}&)}}{w['word']}")
        text = " ".join(parts)
        events.append(f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Default,,0,0,0,,{text}")

    return header + "\n".join(events) + "\n"


def burn_subtitles(clip_path: str, ass_path: str, out_path: str):
    vf = f"scale={CLIP_WIDTH}:{CLIP_HEIGHT},subtitles={ass_path}"
    _run([
        "ffmpeg", "-y",
        "-i", clip_path,
        "-vf", vf,
        "-c:v", "libx264", "-preset", "fast", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart",
        out_path,
    ])


# --- Endpoints ---
@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/transcribe")
def transcribe_endpoint(req: TranscribeRequest):
    path = safe_video_path(req.path)
    data = get_transcription(path, req.language)
    return {"status": "success", "path": path, **data}


@app.post("/plan-cuts")
def plan_cuts_endpoint(req: PlanCutsRequest):
    path = safe_video_path(req.path)
    transcription = get_transcription(path, req.language)
    duration = probe(path).get("duration") or transcription.get("duration")
    if not duration:
        raise HTTPException(status_code=500, detail="No se pudo determinar la duración del vídeo.")
    min_s = req.min_seconds if req.min_seconds is not None else CLIP_MIN_SECONDS
    max_s = req.max_seconds if req.max_seconds is not None else CLIP_MAX_SECONDS
    cuts = plan_cuts_with_llm(transcription, duration, min_s, max_s, path)
    return {"status": "success", "path": path, "duration": duration, "cuts": cuts}


@app.post("/clip")
def clip_endpoint(req: ClipRequest):
    if req.end <= req.start:
        raise HTTPException(status_code=400, detail="'end' debe ser mayor que 'start'.")
    input_path = safe_video_path(req.input_path)
    key = _transcription_key(input_path)
    clip_id = str(uuid.uuid4())
    segment_path = os.path.join(CLIPS_DIR, f"{clip_id}_seg.mp4")
    out_path = os.path.join(CLIPS_DIR, f"{clip_id}.mp4")

    extract_segment(input_path, req.start, req.end, segment_path)
    try:
        autocrop(segment_path, out_path)
    finally:
        if not KEEP_INTERMEDIATES and os.path.exists(segment_path):
            os.remove(segment_path)

    metadata = probe(out_path)
    return {
        "status": "success",
        "clip_id": clip_id,
        "source_key": key,
        "path": out_path,
        "start": req.start,
        "end": req.end,
        "duration": req.end - req.start,
        **metadata,
    }


@app.post("/make-clip")
def make_clip_endpoint(req: MakeClipRequest):
    if req.end <= req.start:
        raise HTTPException(status_code=400, detail="'end' debe ser mayor que 'start'.")
    path = safe_video_path(req.input_path)
    key = _transcription_key(path)
    transcription = get_transcription(path, req.language)

    clip_id = str(uuid.uuid4())
    segment_path = os.path.join(CLIPS_DIR, f"{clip_id}_seg.mp4")
    vertical_path = os.path.join(CLIPS_DIR, f"{clip_id}_v.mp4")
    final_path = os.path.join(CLIPS_DIR, f"{clip_id}.mp4")

    words = [
        w for w in transcription["words"]
        if w["end"] > req.start and w["start"] < req.end
    ]

    extract_segment(path, req.start, req.end, segment_path)
    try:
        autocrop(segment_path, vertical_path)
    finally:
        if not KEEP_INTERMEDIATES and os.path.exists(segment_path):
            os.remove(segment_path)

    if words:
        ass_path = os.path.join(CLIPS_DIR, f"{clip_id}.ass")
        with open(ass_path, "w", encoding="utf-8") as handle:
            handle.write(build_karaoke_ass(words, req.start, CLIP_WIDTH, CLIP_HEIGHT))
        try:
            burn_subtitles(vertical_path, ass_path, final_path)
        finally:
            if not KEEP_INTERMEDIATES and os.path.exists(ass_path):
                os.remove(ass_path)
        if not KEEP_INTERMEDIATES and os.path.exists(vertical_path):
            os.remove(vertical_path)
    else:
        os.replace(vertical_path, final_path)

    metadata = probe(final_path)
    return {
        "status": "success",
        "clip_id": clip_id,
        "source_key": key,
        "path": final_path,
        "start": req.start,
        "end": req.end,
        "duration": req.end - req.start,
        **metadata,
    }


@app.post("/subtitle")
def subtitle_endpoint(req: SubtitleRequest):
    clip_path = safe_video_path(req.clip_path)
    words = req.words
    if not words:
        raise HTTPException(status_code=400, detail="No se proporcionaron palabras.")

    key = _transcription_key(clip_path)
    out_path = os.path.join(CLIPS_DIR, f"{key}_sub.mp4")
    ass_path = os.path.join(CLIPS_DIR, f"{key}_sub.ass")

    ass_content = build_karaoke_ass(words, req.start, CLIP_WIDTH, CLIP_HEIGHT)
    with open(ass_path, "w", encoding="utf-8") as handle:
        handle.write(ass_content)

    try:
        burn_subtitles(clip_path, ass_path, out_path)
    finally:
        if not KEEP_INTERMEDIATES and os.path.exists(ass_path):
            os.remove(ass_path)

    return {"status": "success", "path": out_path}


@app.post("/process")
def process_endpoint(req: ProcessRequest):
    path = safe_video_path(req.path)
    key = _transcription_key(path)
    transcription = get_transcription(path, req.language)
    duration = probe(path).get("duration") or transcription.get("duration")
    if not duration:
        raise HTTPException(status_code=500, detail="No se pudo determinar la duración del vídeo.")

    min_s = req.min_seconds if req.min_seconds is not None else CLIP_MIN_SECONDS
    max_s = req.max_seconds if req.max_seconds is not None else CLIP_MAX_SECONDS
    cuts = plan_cuts_with_llm(transcription, duration, min_s, max_s, path)

    clips = []
    for i, cut in enumerate(cuts):
        segment_path = os.path.join(CLIPS_DIR, f"{key}_seg{i}.mp4")
        vertical_path = os.path.join(CLIPS_DIR, f"{key}_clip{i}.mp4")
        final_path = os.path.join(CLIPS_DIR, f"{key}_final{i}.mp4")

        words = [
            w for w in transcription["words"]
            if w["end"] > cut["start"] and w["start"] < cut["end"]
        ]

        extract_segment(path, cut["start"], cut["end"], segment_path)
        try:
            autocrop(segment_path, vertical_path)
        finally:
            if not KEEP_INTERMEDIATES and os.path.exists(segment_path):
                os.remove(segment_path)

        if words:
            ass_path = os.path.join(CLIPS_DIR, f"{key}_sub{i}.ass")
            with open(ass_path, "w", encoding="utf-8") as handle:
                handle.write(build_karaoke_ass(words, cut["start"], CLIP_WIDTH, CLIP_HEIGHT))
            try:
                burn_subtitles(vertical_path, ass_path, final_path)
            finally:
                if not KEEP_INTERMEDIATES and os.path.exists(ass_path):
                    os.remove(ass_path)
        else:
            final_path = vertical_path

        if not KEEP_INTERMEDIATES and os.path.exists(vertical_path) and vertical_path != final_path:
            os.remove(vertical_path)

        metadata = probe(final_path)
        clips.append({
            "index": i,
            "start": cut["start"],
            "end": cut["end"],
            "path": final_path,
            **metadata,
        })

    return {"status": "success", "file_id": key, "duration": duration, "clips": clips}
