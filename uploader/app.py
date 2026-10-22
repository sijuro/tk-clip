"""Uploader: publica los clips verticales en TikTok.

Implementa el flujo completo de la Content Posting API (Direct Post):

  1. OAuth 2.0 de TikTok (Login Kit) para obtener y renovar el access_token.
  2. Consulta de la información del creador (niveles de privacidad disponibles).
  3. Inicialización de la publicación y subida del MP4 por chunks (FILE_UPLOAD).
  4. Sondeo del estado hasta que TikTok confirma la publicación.

Config (variables de entorno):
  TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET, TIKTOK_REDIRECT_URI
  TIKTOK_PRIVACY_LEVEL (SELF_ONLY por defecto; obligatorio mientras la app
  no esté auditada por TikTok), TIKTOK_SCOPES, TIKTOK_TOKEN_FILE.
"""

import json
import logging
import os
import secrets
import threading
import time
from datetime import datetime, timezone

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

logger = logging.getLogger("uploader")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
    logger.propagate = False

app = FastAPI(title="uploader")

VIDEO_DIR = "/data/videos"

# --- Config TikTok ---
API_BASE = os.getenv("TIKTOK_API_BASE", "https://open.tiktokapis.com").rstrip("/")
CLIENT_KEY = os.getenv("TIKTOK_CLIENT_KEY", "")
CLIENT_SECRET = os.getenv("TIKTOK_CLIENT_SECRET", "")
REDIRECT_URI = os.getenv("TIKTOK_REDIRECT_URI", "http://localhost:8002/auth/callback")
SCOPES = os.getenv("TIKTOK_SCOPES", "user.info.basic,video.upload")
# El fichero de token vive en /app (volumen ./uploader) para que sobreviva a
# reconstrucciones del contenedor.
TOKEN_FILE = os.getenv("TIKTOK_TOKEN_FILE", "/app/.tiktok_token.json")
AUTHORIZE_URL = "https://www.tiktok.com/v2/auth/authorize/"

# --- Config de publicación ---
# "inbox": sube el clip a la bandeja de entrada de TikTok y tú lo apruebas y
#          publicas desde la app (scope video.upload, sin revisión).
# "direct": publica directamente en tu perfil (scope video.publish, requiere
#           auditoría de TikTok para salir de SELF_ONLY).
DEFAULT_POST_MODE = os.getenv("TIKTOK_POST_MODE", "inbox").strip().lower()
DEFAULT_PRIVACY_LEVEL = os.getenv("TIKTOK_PRIVACY_LEVEL", "SELF_ONLY")
DEFAULT_DISABLE_COMMENT = os.getenv("TIKTOK_DISABLE_COMMENT", "false").lower() in ("1", "true", "yes")
DEFAULT_DISABLE_DUET = os.getenv("TIKTOK_DISABLE_DUET", "false").lower() in ("1", "true", "yes")
DEFAULT_DISABLE_STITCH = os.getenv("TIKTOK_DISABLE_STITCH", "false").lower() in ("1", "true", "yes")
DEFAULT_IS_AIGC = os.getenv("TIKTOK_IS_AIGC", "false").lower() in ("1", "true", "yes")

# --- Config de subida ---
MB = 1024 * 1024
MIN_CHUNK = 5 * MB
MAX_CHUNK = 64 * MB
MAX_LAST_CHUNK = 128 * MB
CHUNK_SIZE = int(os.getenv("TIKTOK_CHUNK_SIZE", str(10 * MB)))
POLL_INTERVAL = float(os.getenv("TIKTOK_POLL_INTERVAL", "5"))
POLL_TIMEOUT = float(os.getenv("TIKTOK_POLL_TIMEOUT", "300"))
REQUEST_TIMEOUT = float(os.getenv("TIKTOK_REQUEST_TIMEOUT", "60"))
UPLOAD_TIMEOUT = float(os.getenv("TIKTOK_UPLOAD_TIMEOUT", "600"))
# La API de subida de TikTok devuelve 5xx con cierta frecuencia (sobre todo 503);
# reintentar el mismo chunk con el mismo Content-Range suele bastar.
UPLOAD_RETRIES = int(os.getenv("TIKTOK_UPLOAD_RETRIES", "4"))
UPLOAD_RETRY_BACKOFF = float(os.getenv("TIKTOK_UPLOAD_RETRY_BACKOFF", "3"))
# Renueva el access_token un poco antes de que caduque (vive 24 h).
TOKEN_REFRESH_MARGIN = float(os.getenv("TIKTOK_TOKEN_REFRESH_MARGIN", "300"))

_token_lock = threading.Lock()
_oauth_states: dict[str, float] = {}
_publish_lock = threading.Lock()


# --- Modelos de petición ---
class UploadRequest(BaseModel):
    clip_path: str
    # `caption` es el título que se envía a TikTok. Se mantiene el nombre por
    # compatibilidad con los flow runs ya programados; `title` es un alias nuevo.
    caption: str = ""
    title: str | None = None
    mode: str | None = None  # "inbox" (borrador) o "direct"; si no, el default
    privacy_level: str | None = None
    disable_comment: bool | None = None
    disable_duet: bool | None = None
    disable_stitch: bool | None = None
    is_aigc: bool | None = None


class BatchUploadRequest(BaseModel):
    clips: list[UploadRequest] = Field(min_length=1)
    stop_on_error: bool = False


class TikTokError(Exception):
    def __init__(self, code: str, message: str, status: int | None = None, log_id: str | None = None):
        self.code = code
        self.status = status
        self.log_id = log_id
        super().__init__(f"[{code}] {message}")


# --- Utilidades de ficheros ---
def safe_video_path(path: str) -> str:
    resolved = os.path.realpath(path)
    if not resolved.startswith(os.path.realpath(VIDEO_DIR) + os.sep):
        raise HTTPException(status_code=400, detail="clip_path fuera del directorio permitido.")
    if not os.path.isfile(resolved):
        raise HTTPException(status_code=404, detail="El clip no existe.")
    return resolved


def _require_client_credentials():
    if not CLIENT_KEY or not CLIENT_SECRET:
        raise HTTPException(
            status_code=500,
            detail="Faltan TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET en el entorno.",
        )


# --- Gestión del token (persistencia + refresh) ---
def _load_token() -> dict | None:
    if not os.path.isfile(TOKEN_FILE):
        return None
    try:
        with open(TOKEN_FILE, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("No se pudo leer el token (%s): %s", TOKEN_FILE, exc)
        return None


def _save_token(token: dict) -> dict:
    directory = os.path.dirname(TOKEN_FILE) or "."
    os.makedirs(directory, exist_ok=True)
    tmp = f"{TOKEN_FILE}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(token, handle, ensure_ascii=False, indent=2)
    os.replace(tmp, TOKEN_FILE)
    return token


def _store_token_response(data: dict, previous: dict | None = None) -> dict:
    now = time.time()
    refresh_token = data.get("refresh_token") or (previous or {}).get("refresh_token")
    token = {
        "open_id": data.get("open_id") or (previous or {}).get("open_id"),
        "scope": data.get("scope") or (previous or {}).get("scope"),
        "token_type": data.get("token_type", "Bearer"),
        "access_token": data["access_token"],
        "refresh_token": refresh_token,
        "expires_at": now + int(data.get("expires_in", 86400)),
        "refresh_expires_at": now + int(data.get("refresh_expires_in", 0))
        if data.get("refresh_expires_in")
        else (previous or {}).get("refresh_expires_at"),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    _save_token(token)
    logger.info(
        "Token guardado en %s (open_id=%s, scope=%s, caduca en %ss)",
        TOKEN_FILE, token.get("open_id"), token.get("scope"), data.get("expires_in"),
    )
    return token


def _is_expiring(token: dict, margin: float = TOKEN_REFRESH_MARGIN) -> bool:
    expires_at = token.get("expires_at")
    if not expires_at:
        return True
    return time.time() >= float(expires_at) - margin


def refresh_access_token(previous: dict | None = None) -> dict:
    """Renueva el access_token usando el refresh_token (sin intervención del usuario)."""
    with _token_lock:
        _require_client_credentials()
        token = previous or _load_token() or {}
        refresh_token = token.get("refresh_token") or os.getenv("TIKTOK_REFRESH_TOKEN")
        if not refresh_token:
            raise HTTPException(
                status_code=401,
                detail="No hay refresh_token. Autoriza la app con GET /auth/login.",
            )
        logger.info("Renovando access_token de TikTok...")
        try:
            response = httpx.post(
                f"{API_BASE}/v2/oauth/token/",
                data={
                    "client_key": CLIENT_KEY,
                    "client_secret": CLIENT_SECRET,
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=REQUEST_TIMEOUT,
            )
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"Error de red renovando el token: {exc}")
        data = _oauth_json(response)
        return _store_token_response(data, previous=token)


def get_access_token() -> str:
    """Devuelve un access_token válido, renovándolo si está a punto de caducar."""
    token = _load_token()
    if token and token.get("access_token"):
        if not _is_expiring(token):
            return token["access_token"]
        if token.get("refresh_token"):
            return refresh_access_token(previous=token)["access_token"]
        logger.warning("El access_token podría estar expirado y no hay refresh_token; se usará tal cual.")
        return token["access_token"]
    env_token = os.getenv("TIKTOK_ACCESS_TOKEN")
    if env_token:
        return env_token
    raise HTTPException(
        status_code=401,
        detail="Sin autorización de TikTok. Abre GET /auth/login para conectar la cuenta.",
    )


# --- Cliente HTTP de la API de TikTok ---
def _oauth_json(response: httpx.Response) -> dict:
    """Parsea la respuesta de los endpoints OAuth (token/revoke), que es plana.

    A diferencia de las APIs de contenido, aquí el token viene en la raíz del
    JSON y los errores usan la clave "error" (string), no error.code.
    """
    try:
        data = response.json()
    except ValueError:
        raise HTTPException(
            status_code=502,
            detail=f"Respuesta OAuth no válida (HTTP {response.status_code}): {response.text[:200]}",
        )
    if response.status_code >= 400 or "error" in data:
        detail = data.get("error_description") or data.get("message") or ""
        raise HTTPException(
            status_code=401,
            detail=f"TikTok OAuth {data.get('error')}: {detail}".strip(),
        )
    if not data.get("access_token"):
        raise HTTPException(status_code=502, detail="TikTok OAuth no devolvió access_token.")
    return data


def _json_or_error(response: httpx.Response) -> dict:
    try:
        data = response.json()
    except ValueError:
        raise TikTokError(
            code="http_error",
            message=response.text[:500] or f"HTTP {response.status_code}",
            status=response.status_code,
        )
    error = data.get("error") or {}
    code = error.get("code") or ("ok" if response.status_code < 400 else "http_error")
    if response.status_code >= 400 or code != "ok":
        raise TikTokError(
            code=code,
            message=error.get("message") or response.text[:500],
            status=response.status_code,
            log_id=error.get("log_id") or error.get("logid"),
        )
    return data.get("data") or {}


# Límites anti-spam de TikTok: son bloqueos temporales o definitivos que el
# usuario debe resolver en la app, no errores de integración.
_SPAM_MESSAGES = {
    "spam_risk_too_many_pending_share": (
        "TikTok rechaza nuevas subidas: tienes demasiados borradores pendientes "
        "(máximo 5 en 24 h). Abre la app de TikTok y publica o elimina los "
        "borradores de la bandeja, y vuelve a intentarlo."
    ),
    "spam_risk_too_many_posts": (
        "TikTok rechaza nuevas publicaciones: has publicado demasiadas veces en "
        "24 h. Inténtalo más tarde."
    ),
    "spam_risk_user_banned_from_posting": (
        "TikTok ha vetado a esta cuenta para publicar. No reintentes."
    ),
    "spam_risk_text": "TikTok marca el texto como spam. Cambia el título/descripción.",
    "spam_risk": "TikTok marca la petición como riesgosa. No reintentes.",
}


def _spam_error(code: str) -> HTTPException:
    message = _SPAM_MESSAGES.get(code) or f"TikTok bloquea la operación por riesgo de spam ({code})."
    return HTTPException(status_code=429, detail=message)


def api_post(path: str, body: dict | None = None, *, retry_auth: bool = True) -> dict:
    """POST autenticado contra la API. Renueva el token una vez si ha caducado."""
    url = f"{API_BASE}{path}"
    access_token = get_access_token()
    for attempt in range(2):
        try:
            response = httpx.post(
                url,
                headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json; charset=UTF-8"},
                json=body if body is not None else {},
                timeout=REQUEST_TIMEOUT,
            )
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"Error de red llamando a {path}: {exc}")

        try:
            return _json_or_error(response)
        except TikTokError as exc:
            if exc.code == "access_token_invalid" and retry_auth and attempt == 0:
                logger.warning("access_token inválido/expirado; renovando y reintentando %s", path)
                access_token = refresh_access_token()["access_token"]
                continue
            if exc.code and exc.code.startswith("spam_risk"):
                raise _spam_error(exc.code) from exc
            raise HTTPException(status_code=502, detail=f"TikTok: {exc}") from exc
    raise HTTPException(status_code=502, detail=f"TikTok: no se pudo completar la llamada a {path}.")


# --- Subida por chunks ---
def _mime_for(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    return {
        ".mp4": "video/mp4",
        ".mov": "video/quicktime",
        ".webm": "video/webm",
    }.get(ext, "video/mp4")


def plan_chunks(size: int, chunk_size: int | None = None) -> tuple[int, int]:
    """Devuelve (chunk_size, total_chunk_count) cumpliendo las restricciones de TikTok.

    - < 64 MB: subida entera (una sola petición).
    - >= 64 MB: chunks de 5-64 MB; si el último quedaría por debajo de 5 MB,
      los bytes sobrantes se fusionan en el chunk anterior (hasta 128 MB).
    """
    if size <= MAX_CHUNK:
        return size, 1

    chunk = max(MIN_CHUNK, min(int(chunk_size or CHUNK_SIZE), MAX_CHUNK))
    total = (size + chunk - 1) // chunk
    last = size - (total - 1) * chunk
    if last < MIN_CHUNK:
        total -= 1
        last = size - (total - 1) * chunk
        if total == 1:
            return size, 1
    if last > MAX_LAST_CHUNK:
        raise HTTPException(status_code=500, detail="Segmentación de chunks inválida.")
    return chunk, total


def _put_chunk(upload_url: str, data: bytes, mime: str, start: int, end: int, size: int) -> None:
    """Sube un chunk con reintentos ante errores transitorios de TikTok (5xx/red).

    La API de subida de TikTok devuelve 503 con cierta frecuencia. Si un reintento
    responde 416 es que TikTok ya había recibido esos bytes pese al 5xx anterior,
    así que se da por subido; un 416 en el primer intento sí es un fallo real.
    """
    headers = {
        "Content-Type": mime,
        "Content-Range": f"bytes {start}-{end}/{size}",
    }
    last_error = "sin detalle"
    for attempt in range(1, UPLOAD_RETRIES + 1):
        try:
            response = httpx.put(upload_url, headers=headers, content=data, timeout=UPLOAD_TIMEOUT)
        except httpx.HTTPError as exc:
            last_error = f"error de red: {exc}"
        else:
            status = response.status_code
            if status in (200, 201, 206):
                return
            if status == 416 and attempt > 1:
                logger.warning(
                    "Chunk bytes %d-%d: TikTok respondió 416 tras un reintento; "
                    "se asume que ya lo había recibido.",
                    start, end,
                )
                return
            last_error = f"HTTP {status}: {response.text[:200]}"
            if status < 500:
                raise HTTPException(
                    status_code=502,
                    detail=f"TikTok rechazó el chunk (bytes {start}-{end}): {last_error}",
                )
        if attempt < UPLOAD_RETRIES:
            logger.warning(
                "Chunk bytes %d-%d: %s; reintento %d/%d",
                start, end, last_error, attempt, UPLOAD_RETRIES,
            )
            time.sleep(UPLOAD_RETRY_BACKOFF * attempt)
    raise HTTPException(
        status_code=502,
        detail=f"No se pudo subir el chunk (bytes {start}-{end}) tras {UPLOAD_RETRIES} intentos: {last_error}",
    )


def upload_file(upload_url: str, path: str, chunk_size: int, total_chunks: int, size: int) -> int:
    mime = _mime_for(path)
    uploaded = 0
    with open(path, "rb") as handle:
        for index in range(total_chunks):
            start = index * chunk_size
            length = chunk_size if index < total_chunks - 1 else size - start
            handle.seek(start)
            data = handle.read(length)
            end = start + len(data) - 1
            logger.info(
                "Subiendo chunk %d/%d (bytes %d-%d de %d, %d KB)",
                index + 1, total_chunks, start, end, size, len(data) // 1024,
            )
            _put_chunk(upload_url, data, mime, start, end, size)
            uploaded += len(data)
    return uploaded


def wait_for_publish(publish_id: str, terminal: tuple[str, ...] = ("PUBLISH_COMPLETE", "FAILED")) -> dict:
    deadline = time.time() + POLL_TIMEOUT
    last: dict = {}
    while True:
        last = api_post("/v2/post/publish/status/fetch/", {"publish_id": publish_id})
        status = last.get("status")
        logger.info(
            "Estado de %s: %s (subidos %s bytes)",
            publish_id, status, last.get("uploaded_bytes"),
        )
        if status in terminal:
            return last
        if time.time() >= deadline:
            logger.warning("Timeout esperando el estado de %s (último: %s)", publish_id, status)
            return {**last, "timed_out": True}
        time.sleep(POLL_INTERVAL)


# --- Publicación ---
def _resolve_privacy(requested: str | None, options: list[str] | None) -> str:
    options = options or []
    candidate = (requested or DEFAULT_PRIVACY_LEVEL or "").strip()
    if options:
        if candidate in options:
            return candidate
        if DEFAULT_PRIVACY_LEVEL in options:
            logger.warning(
                "El nivel '%s' no está disponible (%s); se usa '%s'.",
                candidate, ", ".join(options), DEFAULT_PRIVACY_LEVEL,
            )
            return DEFAULT_PRIVACY_LEVEL
        if "SELF_ONLY" in options:
            logger.warning(
                "El nivel '%s' no está disponible (%s); se usa SELF_ONLY.",
                candidate, ", ".join(options),
            )
            return "SELF_ONLY"
        raise HTTPException(
            status_code=400,
            detail=f"Ningún nivel de privacidad válido. Opciones permitidas: {', '.join(options)}.",
        )
    return candidate


def publish_clip(req: UploadRequest) -> dict:
    mode = (req.mode or DEFAULT_POST_MODE or "inbox").strip().lower()
    if mode not in ("inbox", "direct"):
        raise HTTPException(status_code=400, detail="'mode' debe ser 'inbox' o 'direct'.")

    # `title` es el nombre nuevo; `caption` se mantiene para flow runs antiguos.
    title = (req.title or req.caption or "").strip()[:2200]

    path = safe_video_path(req.clip_path)
    size = os.path.getsize(path)
    if size <= 0:
        raise HTTPException(status_code=400, detail="El clip está vacío.")

    logger.info("Iniciando subida a TikTok (%s): %s (%d MB)", mode, path, size // MB)
    if title:
        if mode == "inbox":
            logger.info(
                "Título para TikTok: %r (el modo inbox no admite título vía API; "
                "se muestra en la web/Telegram para copiarlo).",
                title,
            )
        else:
            logger.info("Título para TikTok: %r", title)

    # Serializa las publicaciones para no superar el límite de la API (6/min).
    with _publish_lock:
        privacy = None
        if mode == "direct":
            creator = api_post("/v2/post/publish/creator_info/query/", {})
            privacy = _resolve_privacy(req.privacy_level, creator.get("privacy_level_options"))
            logger.info(
                "Creador: @%s (%s). Privacidad: %s. Opciones: %s",
                creator.get("creator_username"), creator.get("creator_nickname"),
                privacy, ", ".join(creator.get("privacy_level_options") or []),
            )

        chunk_size, total_chunks = plan_chunks(size)
        source_info = {
            "source": "FILE_UPLOAD",
            "video_size": size,
            "chunk_size": chunk_size,
            "total_chunk_count": total_chunks,
        }

        if mode == "direct":
            # Publicación directa: el título y la privacidad se envían aquí.
            body = {
                "post_info": {
                    "title": title,
                    "privacy_level": privacy,
                    "disable_comment": req.disable_comment if req.disable_comment is not None else DEFAULT_DISABLE_COMMENT,
                    "disable_duet": req.disable_duet if req.disable_duet is not None else DEFAULT_DISABLE_DUET,
                    "disable_stitch": req.disable_stitch if req.disable_stitch is not None else DEFAULT_DISABLE_STITCH,
                    "is_aigc": req.is_aigc if req.is_aigc is not None else DEFAULT_IS_AIGC,
                },
                "source_info": source_info,
            }
            init = api_post("/v2/post/publish/video/init/", body)
            terminal = ("PUBLISH_COMPLETE", "FAILED")
        else:
            # Borrador: solo el vídeo; título y privacidad se eligen en la app de TikTok.
            init = api_post("/v2/post/publish/inbox/video/init/", {"source_info": source_info})
            terminal = ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE", "FAILED")

        publish_id = init.get("publish_id")
        upload_url = init.get("upload_url")
        if not publish_id or not upload_url:
            raise HTTPException(status_code=502, detail="TikTok no devolvió publish_id/upload_url.")
        logger.info("Subida iniciada (%s): publish_id=%s, %d chunk(s)", mode, publish_id, total_chunks)

        uploaded = upload_file(upload_url, path, chunk_size, total_chunks, size)
        result = wait_for_publish(publish_id, terminal=terminal)

    status = result.get("status")
    if status == "FAILED":
        reason = result.get("fail_reason") or "motivo desconocido"
        if isinstance(reason, str) and reason.startswith("spam_risk"):
            raise _spam_error(reason)
        raise HTTPException(
            status_code=502,
            detail=f"La subida falló en TikTok: {reason}.",
        )

    if mode == "inbox" and status == "SEND_TO_USER_INBOX":
        message = "Clip en tu bandeja de entrada de TikTok. Ábrelo en la app para editarlo y publicarlo."
    else:
        message = "Publicado en TikTok."

    return {
        "status": "success",
        "mode": mode,
        "publish_id": publish_id,
        "publish_status": status,
        "timed_out": bool(result.get("timed_out")),
        "post_ids": result.get("publicaly_available_post_id") or [],
        "privacy_level": privacy,
        "caption": title,
        "title": title,
        "path": path,
        "bytes_uploaded": uploaded,
        "chunks": total_chunks,
        "message": message,
    }


# --- OAuth ---
@app.get("/health")
def health():
    token = _load_token()
    return {
        "status": "ok",
        "configured": bool(CLIENT_KEY and CLIENT_SECRET),
        "authorized": bool(token and token.get("access_token")),
        "post_mode": DEFAULT_POST_MODE,
    }


@app.get("/auth/url")
def auth_url():
    _require_client_credentials()
    state = secrets.token_urlsafe(24)
    _oauth_states[state] = time.time()
    url = (
        f"{AUTHORIZE_URL}?client_key={CLIENT_KEY}"
        f"&response_type=code&scope={SCOPES}"
        f"&redirect_uri={REDIRECT_URI}&state={state}"
    )
    return {"authorize_url": url, "redirect_uri": REDIRECT_URI, "scopes": SCOPES}


@app.get("/auth/login")
def auth_login():
    return RedirectResponse(auth_url()["authorize_url"])


@app.get("/auth/callback", response_class=HTMLResponse)
def auth_callback(code: str | None = Query(default=None), state: str | None = Query(default=None),
                  error: str | None = Query(default=None), error_description: str | None = Query(default=None)):
    if error:
        raise HTTPException(status_code=400, detail=f"TikTok devolvió un error: {error} {error_description or ''}")
    if not code:
        raise HTTPException(status_code=400, detail="Falta el parámetro 'code'.")
    if state and state in _oauth_states:
        _oauth_states.pop(state, None)
    elif state:
        raise HTTPException(status_code=400, detail="'state' inválido o caducado.")

    _require_client_credentials()
    try:
        response = httpx.post(
            f"{API_BASE}/v2/oauth/token/",
            data={
                "client_key": CLIENT_KEY,
                "client_secret": CLIENT_SECRET,
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": REDIRECT_URI,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=REQUEST_TIMEOUT,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Error de red canjeando el código: {exc}")
    data = _oauth_json(response)
    token = _store_token_response(data)

    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><title>TikTok conectado</title></head>
<body style="font-family:sans-serif;max-width:640px;margin:4rem auto">
<h1>✅ Cuenta de TikTok conectada</h1>
<p>open_id: <code>{token.get('open_id')}</code></p>
<p>Permisos: <code>{token.get('scope')}</code></p>
<p>Ya puedes publicar clips con <code>POST /upload</code>.</p>
</body></html>"""


@app.get("/auth/status")
def auth_status():
    token = _load_token()
    if not token:
        return {"authorized": False}
    return {
        "authorized": bool(token.get("access_token")),
        "open_id": token.get("open_id"),
        "scope": token.get("scope"),
        "expires_at": token.get("expires_at"),
        "expires_in": round(float(token["expires_at"]) - time.time()) if token.get("expires_at") else None,
        "has_refresh_token": bool(token.get("refresh_token")),
        "updated_at": token.get("updated_at"),
    }


@app.post("/auth/refresh")
def auth_refresh():
    token = refresh_access_token()
    return {"status": "success", "open_id": token.get("open_id"), "expires_in": token.get("expires_at")}


@app.post("/auth/revoke")
def auth_revoke():
    _require_client_credentials()
    token = _load_token()
    access_token = (token or {}).get("access_token") or os.getenv("TIKTOK_ACCESS_TOKEN")
    if not access_token:
        raise HTTPException(status_code=400, detail="No hay token que revocar.")
    try:
        httpx.post(
            f"{API_BASE}/v2/oauth/revoke/",
            data={"client_key": CLIENT_KEY, "client_secret": CLIENT_SECRET, "token": access_token},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=REQUEST_TIMEOUT,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Error de red revocando el token: {exc}")
    if os.path.isfile(TOKEN_FILE):
        os.remove(TOKEN_FILE)
    return {"status": "success", "revoked": True}


# --- Endpoints de publicación ---
@app.get("/creator-info")
def creator_info():
    data = api_post("/v2/post/publish/creator_info/query/", {})
    return {"status": "success", **data}


@app.get("/publish-status")
def publish_status(publish_id: str = Query(...)):
    """Consulta el estado de una publicación concreta (útil si /upload expiró)."""
    data = api_post("/v2/post/publish/status/fetch/", {"publish_id": publish_id})
    return {"status": "success", "publish_id": publish_id, **data}


@app.post("/upload")
def upload_video(req: UploadRequest):
    return publish_clip(req)


@app.post("/upload-batch")
def upload_batch(req: BatchUploadRequest):
    results = []
    for item in req.clips:
        try:
            results.append({"clip_path": item.clip_path, **publish_clip(item)})
        except HTTPException as exc:
            logger.error("Falló la publicación de %s: %s", item.clip_path, exc.detail)
            results.append({"clip_path": item.clip_path, "status": "error", "detail": exc.detail})
            if req.stop_on_error:
                break
    failed = sum(1 for r in results if r.get("status") != "success")
    return {
        "status": "success" if failed == 0 else "partial",
        "total": len(req.clips),
        "published": len(results) - failed,
        "failed": failed,
        "results": results,
    }
