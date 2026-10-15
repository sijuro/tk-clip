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

# La fuente redondeada (Quicksand) vive en /app/fonts (bind-mount, no requiere rebuild).
# El fontconfig del ffmpeg estático no trae config, así que generamos una que la incluya
# y añadimos un alias "Quicksand" -> "Quicksand Light" (nombre real del TTF de Fontsource).
def _configure_fontconfig():
    fc_cache = os.path.join(HF_HOME, "fc-cache")
    os.makedirs(fc_cache, exist_ok=True)
    conf_path = os.path.join(HF_HOME, "fonts.conf")
    conf = (
        '<?xml version="1.0"?>\n'
        '<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n'
        '<fontconfig>\n'
        '  <dir>/usr/share/fonts</dir>\n'
        '  <dir>/app/fonts</dir>\n'
        f'  <cachedir>{fc_cache}</cachedir>\n'
        '  <alias><family>Quicksand</family><prefer><family>Quicksand Light</family></prefer></alias>\n'
        '</fontconfig>\n'
    )
    with open(conf_path, "w", encoding="utf-8") as handle:
        handle.write(conf)
    os.environ["FONTCONFIG_FILE"] = conf_path


_configure_fontconfig()

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from faster_whisper import WhisperModel
from openai import OpenAI
from PIL import Image, ImageFont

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
SUBTITLE_FONT_SCALE = float(os.getenv("SUBTITLE_FONT_SCALE", "0.075"))
SUBTITLE_FONT = os.getenv("SUBTITLE_FONT", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf")
SUBTITLE_FONT_NAME = os.getenv("SUBTITLE_FONT_NAME", "Liberation Sans")
SUBTITLE_WIDTH_SAFETY = float(os.getenv("SUBTITLE_WIDTH_SAFETY", "0.95"))
SUBTITLE_BASE_COLOR = "&H00C8C8C8"
SUBTITLE_FILL_COLOR = "&H0000FFFF"
SUBTITLE_OUTLINE = 4
SUBTITLE_SHADOW = 2
SUBTITLE_FACE_GAP = float(os.getenv("SUBTITLE_FACE_GAP", "24"))
SUBTITLE_TOP_MARGIN = float(os.getenv("SUBTITLE_TOP_MARGIN", "40"))
SUBTITLE_MIN_BOTTOM_MARGIN = float(os.getenv("SUBTITLE_MIN_BOTTOM_MARGIN", "80"))
FACE_SAMPLE_FRAMES = int(os.getenv("FACE_SAMPLE_FRAMES", "12"))

SIGN_DURATION = float(os.getenv("SIGN_DURATION", "3"))
SIGN_FONT = os.getenv("SIGN_FONT", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf")
SIGN_FONT_NAME = os.getenv("SIGN_FONT_NAME", "Liberation Sans")
SIGN_FONT_SCALE = float(os.getenv("SIGN_FONT_SCALE", "0.06"))
SIGN_PAD = int(os.getenv("SIGN_PAD", "40"))
SIGN_CORNER_RADIUS = int(os.getenv("SIGN_CORNER_RADIUS", "20"))
SIGN_GAP = int(os.getenv("SIGN_GAP", "16"))
SIGN_BOTTOM_MARGIN = int(os.getenv("SIGN_BOTTOM_MARGIN", "80"))
SIGN_EDGE_MARGIN = int(os.getenv("SIGN_EDGE_MARGIN", "24"))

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
    clip_min_seconds: float | None = None
    clip_max_seconds: float | None = None


class MakeClipRequest(BaseModel):
    input_path: str
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    language: str | None = None
    sign: str | None = None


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


def _clips_dir_for_key(key: str) -> str:
    d = os.path.join(CLIPS_DIR, key)
    os.makedirs(d, exist_ok=True)
    return d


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
        cut = {"start": round(start, 3), "end": round(end, 3)}
        sign = (c.get("sign") or "").strip()
        if sign:
            cut["sign"] = sign
        result.append(cut)
    result.sort(key=lambda c: c["start"])
    merged = []
    for c in result:
        if merged and c["start"] < merged[-1]["end"]:
            merged[-1]["end"] = max(merged[-1]["end"], c["end"])
            if "sign" not in merged[-1] and "sign" in c:
                merged[-1]["sign"] = c["sign"]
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
        "Eres un experto editor de vídeo especializado en la creación de clips virales para TikTok, Shorts y Reels. "
        "Recibes la transcripción de un vídeo con marcas de tiempo "
        "por frase y debes seleccionar los mejores cortes para clips verticales de 9:16. "
        "Responde ÚNICAMENTE con JSON válido, sin texto adicional, con esta estructura exacta: "
        '{"cuts": [{"start": <segundos>, "end": <segundos>, "sign": "<texto del cartel>"}, ...]}. '
        f"Reglas: cada corte debe durar entre {min_seconds} y {max_seconds} segundos; "
        f"los cortes no se solapan y están dentro de la duración total ({duration}s); "
        "cada corte empieza y termina en una pausa o límite de frase (nunca cortes una palabra); "
        "el contenido debe de tener contexto y un cierre claro; "
        "prioriza momentos con contenido interesante, frases completas y enganche; "
        "el número de cortes deberá de ser 1 por cada 5 minutos de vídeo, centrándote única y exclusivamente en las "
        "partes potencialmente más virales. "
        "Para cada corte genera un 'sign': una frase gancho corta en una sola línea, sin saltos de línea, que se "
        "mostrará al inicio del clip para retener al espectador. Escribe frases impactantes, misteriosas o "
        "paradójicas inspiradas en la esencia del corte, por ejemplo: "
        "«Lo que nadie te cuenta de... pero que todos cometen» (error imperceptible); "
        "«El secreto que descubrí tras perder todo mi dinero» (revelación prohibida); "
        "«Por qué trabajar más duro te hace más pobre» (paradoja). "
        "Evita spoilers; el sign debe intrigar, no resolver el contenido del corte."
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


_font_cache: dict[int, ImageFont.FreeTypeFont] = {}
# libass (ffmpeg) renderiza la fuente a un tamaño distinto del que PIL mide.
# Calibramos ese factor una vez (ancho y alto) para que el cartel/box y el
# agrupado de subtítulos coincidan con lo que realmente se ve.
_FONT_WIDTH_FACTOR = 1.0
_FONT_HEIGHT_FACTOR = 1.0
_font_calibrated = False
_font_calib_lock = threading.Lock()


def _measure_font(fontsize: int):
    font = _font_cache.get(fontsize)
    if font is None:
        font = ImageFont.truetype(SUBTITLE_FONT, fontsize)
        _font_cache[fontsize] = font
    return font


def _font_probe_ass(fontname: str, fontsize: int, text: str) -> str:
    return (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {CLIP_WIDTH}\n"
        f"PlayResY: {CLIP_HEIGHT}\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Probe,{fontname},{fontsize},&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,"
        f"-1,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        f"Dialogue: 0,0:00:00.00,0:00:05.00,Probe,,0,0,0,,{text}\n"
    )


def _measure_white_bbox(png_path: str) -> tuple[float, float]:
    import numpy as np
    arr = np.asarray(Image.open(png_path).convert("RGB"))
    mask = (arr[:, :, 0] > 200) & (arr[:, :, 1] > 200) & (arr[:, :, 2] > 200)
    if not mask.any():
        return 0.0, 0.0
    ys, xs = np.where(mask)
    return float(xs.max() - xs.min() + 1), float(ys.max() - ys.min() + 1)


def _calibrate_font_render():
    global _FONT_WIDTH_FACTOR, _FONT_HEIGHT_FACTOR, _font_calibrated
    with _font_calib_lock:
        if _font_calibrated:
            return
        _font_calibrated = True
        ass_path = png_path = None
        try:
            fontsize = 100
            pil = _measure_font(fontsize)
            pil_w = pil.getlength("WWWWWWWWWW")
            asc, desc = pil.getmetrics()
            pil_h = asc + desc

            tmp = os.path.join(CLIPS_DIR, f"fontcal_{uuid.uuid4().hex}")
            ass_path = tmp + ".ass"
            png_path = tmp + ".png"

            with open(ass_path, "w", encoding="utf-8") as handle:
                handle.write(_font_probe_ass(SUBTITLE_FONT_NAME, fontsize, "WWWWWWWWWW"))
            _run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=black:s={CLIP_WIDTH}x{CLIP_HEIGHT}:d=1",
                  "-vf", f"ass={ass_path}", "-frames:v", "1", "-update", "1", png_path])
            actual_w, _ = _measure_white_bbox(png_path)

            with open(ass_path, "w", encoding="utf-8") as handle:
                handle.write(_font_probe_ass(SUBTITLE_FONT_NAME, fontsize, "ÁgyÁgyÁgyÁgy\\NÁgyÁgyÁgyÁgy"))
            _run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=black:s={CLIP_WIDTH}x{CLIP_HEIGHT}:d=1",
                  "-vf", f"ass={ass_path}", "-frames:v", "1", "-update", "1", png_path])
            _, actual_h2 = _measure_white_bbox(png_path)
            actual_h = actual_h2 / 2.0

            _FONT_WIDTH_FACTOR = actual_w / pil_w if pil_w else 1.0
            _FONT_HEIGHT_FACTOR = actual_h / pil_h if pil_h else 1.0
            logger.info("Calibración de fuente: width=%.3f height=%.3f", _FONT_WIDTH_FACTOR, _FONT_HEIGHT_FACTOR)
        except Exception as exc:
            logger.warning("Calibración de fuente falló: %s", exc)
            _FONT_WIDTH_FACTOR = 1.0
            _FONT_HEIGHT_FACTOR = 1.0
        finally:
            for p in (ass_path, png_path):
                if p and os.path.exists(p):
                    os.remove(p)


def _text_width(fontsize: int, text: str, path: str | None = None) -> float:
    try:
        font = ImageFont.truetype(path or SUBTITLE_FONT, fontsize)
    except Exception:
        font = ImageFont.load_default()
    return font.getlength(text) * _FONT_WIDTH_FACTOR


def _group_words_by_width(words: list, fontsize: int, max_width: float) -> list:
    try:
        font = _measure_font(fontsize)

        def measure(text: str) -> float:
            return font.getlength(text) * _FONT_WIDTH_FACTOR
    except Exception:
        logger.warning("No se pudo cargar la fuente %s; usando estimación por caracteres.", SUBTITLE_FONT)

        def measure(text: str) -> float:
            return 0.55 * fontsize * len(text)

    groups = []
    current = []
    for w in words:
        candidate = current + [w]
        text = " ".join(item["word"] for item in candidate)
        if not current or measure(text) <= max_width:
            current = candidate
        else:
            groups.append(current)
            current = [w]
    if current:
        groups.append(current)
    return groups


def _subtitle_fontsize(width: int) -> int:
    _calibrate_font_render()
    return max(36, int(round(width * SUBTITLE_FONT_SCALE / _FONT_WIDTH_FACTOR)))


def _subtitle_line_height(fontsize: int) -> float:
    try:
        font = _measure_font(fontsize)
        ascent, descent = font.getmetrics()
    except Exception:
        ascent, descent = int(fontsize), int(fontsize * 0.25)
    return (ascent + descent) * _FONT_HEIGHT_FACTOR + SUBTITLE_OUTLINE * 2 + SUBTITLE_SHADOW


_face_cascade = None


def _get_face_cascade():
    global _face_cascade
    if _face_cascade is None:
        import cv2
        _face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    return _face_cascade


def detect_face_region(clip_path: str, target_width: int, target_height: int) -> dict | None:
    import cv2
    cascade = _get_face_cascade()
    if cascade.empty():
        logger.warning("Face cascade no disponible; subtítulos centrados.")
        return None
    cap = cv2.VideoCapture(clip_path)
    if not cap.isOpened():
        return None
    try:
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
        if frame_count <= 0 or fps <= 0:
            return None
        duration = frame_count / fps
        top = bottom = None
        for i in range(max(1, FACE_SAMPLE_FRAMES)):
            t = duration * (i + 0.5) / FACE_SAMPLE_FRAMES
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            ok, frame = cap.read()
            if not ok:
                continue
            fh, fw = frame.shape[:2]
            if fw <= 0 or fh <= 0:
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(60, 60))
            for (_x, y, _w, h) in faces:
                y_top = float(y * target_height / fh)
                y_bottom = float((y + h) * target_height / fh)
                if top is None:
                    top, bottom = y_top, y_bottom
                else:
                    top = min(top, y_top)
                    bottom = max(bottom, y_bottom)
        if top is None:
            return None
        return {"top": round(top, 1), "bottom": round(bottom, 1)}
    finally:
        cap.release()


def compute_subtitle_margin_v(face_region: dict | None, height: int, line_height: float) -> int:
    subtitle_top = (height - line_height) / 2.0
    if face_region:
        face_bottom = face_region["bottom"]
        if subtitle_top < face_bottom + SUBTITLE_FACE_GAP:
            subtitle_top = face_bottom + SUBTITLE_FACE_GAP
    max_top = height - SUBTITLE_MIN_BOTTOM_MARGIN - line_height
    subtitle_top = min(subtitle_top, max_top)
    subtitle_top = max(subtitle_top, SUBTITLE_TOP_MARGIN)
    return int(round(height - subtitle_top - line_height))


def _subtitle_margin_v_for_clip(clip_path: str, width: int, height: int) -> int:
    fontsize = _subtitle_fontsize(width)
    line_height = _subtitle_line_height(fontsize)
    face_region = detect_face_region(clip_path, width, height)
    return compute_subtitle_margin_v(face_region, height, line_height)


def build_karaoke_ass(words: list, offset: float, width: int, height: int, margin_v: int | None = None) -> str:
    fontsize = _subtitle_fontsize(width)
    margin_lr = int(round(width * 0.06))
    if margin_v is None:
        margin_v = compute_subtitle_margin_v(None, height, _subtitle_line_height(fontsize))
    max_text_width = max(1.0, (width - 2 * margin_lr) * SUBTITLE_WIDTH_SAFETY)
    groups = _group_words_by_width(words, fontsize, max_text_width)

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\n"
        f"PlayResY: {height}\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{SUBTITLE_FONT_NAME},{fontsize},{SUBTITLE_BASE_COLOR},{SUBTITLE_FILL_COLOR},&H00000000,&H96000000,"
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


def _rounded_rect_path(w: float, h: float, r: float) -> str:
    return (
        f"m {r:g} 0 l {w - r:g} 0 b {w:g} 0 {w:g} {r:g} {w:g} {r:g} "
        f"l {w:g} {h - r:g} b {w:g} {h:g} {w - r:g} {h:g} {w - r:g} {h:g} "
        f"l {r:g} {h:g} b 0 {h:g} 0 {h - r:g} 0 {h - r:g} "
        f"l 0 {r:g} b 0 0 {r:g} 0 {r:g} 0"
    )


def _wrap_two_lines(words: list, measure, max_w: float) -> list:
    if not words:
        return []
    if measure(" ".join(words)) <= max_w:
        return [words]
    best = None
    for k in range(1, len(words)):
        left = words[:k]
        right = words[k:]
        w1 = measure(" ".join(left))
        w2 = measure(" ".join(right))
        if w1 <= max_w and w2 <= max_w:
            diff = abs(w1 - w2)
            if best is None or diff < best[0]:
                best = (diff, left, right)
    if best:
        return [best[1], best[2]]
    return [words]


def _sign_ass(sign_text: str, subtitle_margin_v: int | None) -> tuple[str, str]:
    phrase = sign_text.replace("\r\n", " ").replace("\n", " ").replace("\\N", " ").strip()
    phrase = phrase.replace("{", "").replace("}", "")
    words = phrase.split()

    max_box_w = CLIP_WIDTH - 2 * SIGN_EDGE_MARGIN
    max_text_w = max_box_w - 2 * SIGN_PAD

    _calibrate_font_render()
    fontsize = max(28, int(round(CLIP_WIDTH * SIGN_FONT_SCALE / _FONT_WIDTH_FACTOR)))
    lines = [words]
    while True:
        def measure(s: str) -> float:
            return _text_width(fontsize, s, SIGN_FONT)

        lines = _wrap_two_lines(words, measure, max_text_w)
        if all(measure(" ".join(ln)) <= max_text_w for ln in lines) or fontsize <= 28:
            break
        fontsize = max(28, fontsize - 2)

    ascent, descent = _measure_font(fontsize).getmetrics()
    line_h = (ascent + descent) * _FONT_HEIGHT_FACTOR
    text_h = line_h * len(lines)
    max_w = max((measure(" ".join(ln)) for ln in lines), default=0)
    safe = "\\N".join(" ".join(ln) for ln in lines)

    box_w = min(int(round(max_w + 2 * SIGN_PAD)), max_box_w)
    box_h = int(round(text_h + 2 * SIGN_PAD))
    box_x = int(round((CLIP_WIDTH - box_w) / 2))
    radius = min(SIGN_CORNER_RADIUS, box_w // 2, box_h // 2)

    subtitle_line_height = _subtitle_line_height(_subtitle_fontsize(CLIP_WIDTH))
    subtitle_bottom = (CLIP_HEIGHT - subtitle_line_height) / 2.0 + subtitle_line_height if subtitle_margin_v is None else CLIP_HEIGHT - subtitle_margin_v

    center_y = (subtitle_bottom + CLIP_HEIGHT) / 2.0
    box_top = center_y - box_h / 2.0
    box_top = max(subtitle_bottom + SIGN_GAP, box_top)
    if box_top + box_h > CLIP_HEIGHT - SIGN_BOTTOM_MARGIN:
        box_top = CLIP_HEIGHT - SIGN_BOTTOM_MARGIN - box_h

    box_y = int(round(box_top))
    text_y = int(round(box_top + SIGN_PAD))

    path = _rounded_rect_path(box_w, box_h, radius)
    end = _ass_time(SIGN_DURATION)

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {CLIP_WIDTH}\n"
        f"PlayResY: {CLIP_HEIGHT}\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Box,{SIGN_FONT_NAME},{fontsize},&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,"
        f"-1,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1\n"
        f"Style: Sign,{SIGN_FONT_NAME},{fontsize},&H00000000,&H00000000,&H00000000,&H00000000,"
        f"-1,0,0,0,100,100,0,0,1,0,0,8,0,0,0,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    box_ass = header + f"Dialogue: 0,0:00:00.00,{end},Box,,{box_x},0,{box_y},,{{\\p1}}{path}{{\\p0}}\n"
    text_ass = header + f"Dialogue: 0,0:00:00.00,{end},Sign,,0,0,{text_y},,{safe}\n"
    return box_ass, text_ass


def burn_subtitles(clip_path: str, ass_path: str | None, out_path: str, sign: str | None = None, subtitle_margin_v: int | None = None):
    filters = [f"scale={CLIP_WIDTH}:{CLIP_HEIGHT}"]
    if ass_path:
        filters.append(f"subtitles={ass_path}")

    sign_paths = []
    if sign and sign.strip():
        box_ass, text_ass = _sign_ass(sign.strip(), subtitle_margin_v)
        out_dir = os.path.dirname(out_path)
        box_path = os.path.join(out_dir, f"sign_{uuid.uuid4().hex}_box.ass")
        text_path = os.path.join(out_dir, f"sign_{uuid.uuid4().hex}_text.ass")
        with open(box_path, "w", encoding="utf-8") as handle:
            handle.write(box_ass)
        with open(text_path, "w", encoding="utf-8") as handle:
            handle.write(text_ass)
        sign_paths = [box_path, text_path]
        filters.append(f"ass={box_path}")
        filters.append(f"ass={text_path}")

    vf = ",".join(filters)
    try:
        _run([
            "ffmpeg", "-y",
            "-i", clip_path,
            "-vf", vf,
            "-c:v", "libx264", "-preset", "fast", "-crf", "23",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart",
            out_path,
        ])
    finally:
        if not KEEP_INTERMEDIATES:
            for p in sign_paths:
                if os.path.exists(p):
                    os.remove(p)


def _resolve_clip_limits(min_seconds, max_seconds, clip_min_seconds, clip_max_seconds):
    min_s = clip_min_seconds if clip_min_seconds is not None else min_seconds
    max_s = clip_max_seconds if clip_max_seconds is not None else max_seconds
    if min_s is None:
        min_s = CLIP_MIN_SECONDS
    if max_s is None:
        max_s = CLIP_MAX_SECONDS
    return min_s, max_s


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
    min_s, max_s = _resolve_clip_limits(req.min_seconds, req.max_seconds, req.clip_min_seconds, req.clip_max_seconds)
    cuts = plan_cuts_with_llm(transcription, duration, min_s, max_s, path)
    return {"status": "success", "path": path, "duration": duration, "cuts": cuts}


@app.post("/clip")
def clip_endpoint(req: ClipRequest):
    if req.end <= req.start:
        raise HTTPException(status_code=400, detail="'end' debe ser mayor que 'start'.")
    input_path = safe_video_path(req.input_path)
    key = _transcription_key(input_path)
    clips_dir = _clips_dir_for_key(key)
    clip_id = str(uuid.uuid4())
    segment_path = os.path.join(clips_dir, f"{clip_id}_seg.mp4")
    out_path = os.path.join(clips_dir, f"{clip_id}.mp4")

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

    clips_dir = _clips_dir_for_key(key)
    clip_id = str(uuid.uuid4())
    segment_path = os.path.join(clips_dir, f"{clip_id}_seg.mp4")
    vertical_path = os.path.join(clips_dir, f"{clip_id}_v.mp4")
    final_path = os.path.join(clips_dir, f"{clip_id}.mp4")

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

    sign_text = (req.sign or "").strip() or None

    if words or sign_text:
        ass_path = os.path.join(clips_dir, f"{clip_id}.ass") if words else None
        margin_v = _subtitle_margin_v_for_clip(vertical_path, CLIP_WIDTH, CLIP_HEIGHT)
        if words:
            with open(ass_path, "w", encoding="utf-8") as handle:
                handle.write(build_karaoke_ass(words, req.start, CLIP_WIDTH, CLIP_HEIGHT, margin_v))
        try:
            burn_subtitles(vertical_path, ass_path, final_path, sign=sign_text, subtitle_margin_v=margin_v)
        finally:
            if ass_path and not KEEP_INTERMEDIATES and os.path.exists(ass_path):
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
        "sign": sign_text,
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
    out_dir = os.path.dirname(clip_path)
    out_path = os.path.join(out_dir, f"{key}_sub.mp4")
    ass_path = os.path.join(out_dir, f"{key}_sub.ass")

    ass_content = build_karaoke_ass(words, req.start, CLIP_WIDTH, CLIP_HEIGHT,
                                    _subtitle_margin_v_for_clip(clip_path, CLIP_WIDTH, CLIP_HEIGHT))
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

    min_s, max_s = _resolve_clip_limits(req.min_seconds, req.max_seconds, req.clip_min_seconds, req.clip_max_seconds)
    cuts = plan_cuts_with_llm(transcription, duration, min_s, max_s, path)

    clips_dir = _clips_dir_for_key(key)
    clips = []
    for i, cut in enumerate(cuts):
        segment_path = os.path.join(clips_dir, f"{key}_seg{i}.mp4")
        vertical_path = os.path.join(clips_dir, f"{key}_clip{i}.mp4")
        final_path = os.path.join(clips_dir, f"{key}_final{i}.mp4")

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

        sign_text = (cut.get("sign") or "").strip() or None

        if words or sign_text:
            ass_path = os.path.join(clips_dir, f"{key}_sub{i}.ass") if words else None
            margin_v = _subtitle_margin_v_for_clip(vertical_path, CLIP_WIDTH, CLIP_HEIGHT)
            if words:
                with open(ass_path, "w", encoding="utf-8") as handle:
                    handle.write(build_karaoke_ass(words, cut["start"], CLIP_WIDTH, CLIP_HEIGHT, margin_v))
            try:
                burn_subtitles(vertical_path, ass_path, final_path, sign=sign_text, subtitle_margin_v=margin_v)
            finally:
                if ass_path and not KEEP_INTERMEDIATES and os.path.exists(ass_path):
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
            "sign": sign_text,
            "path": final_path,
            **metadata,
        })

    return {"status": "success", "file_id": key, "duration": duration, "clips": clips}
