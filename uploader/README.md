# uploader

Sube los clips verticales a TikTok con la **Content Posting API**. Tiene dos modos:

| Modo             | Endpoint TikTok                    | Scope           | Qué hace                                                                 |
| ---------------- | ---------------------------------- | --------------- | ------------------------------------------------------------------------ |
| `inbox` (por defecto) | `/v2/post/publish/inbox/video/init/` | `video.upload`  | Sube el clip a tu **bandeja de entrada**; tú lo apruebas y publicas desde la app de TikTok. **Sin revisión.** |
| `direct`         | `/v2/post/publish/video/init/`     | `video.publish` | Publica **directamente** en tu perfil. Requiere auditoría de TikTok para salir de `SELF_ONLY`. |

> Consejo: para uso personal, **`inbox`** es lo práctico. TikTok no exige la
> auditoría ni la UX del Direct Post, y tú decides qué se publica desde la app.

## Puesta en marcha

1. Crea una app en <https://developers.tiktok.com/> y añade los productos
   **Login Kit** y **Content Posting API**.
2. Añade el scope que corresponda al modo: **`video.upload`** (inbox) o
   **`video.publish`** (direct). Para publicar también pide `user.info.basic`.
3. Registra el redirect URI (idéntico al `TIKTOK_REDIRECT_URI`):
   `http://localhost:8002/auth/callback`. Si el portal de TikTok te obliga a
   **https** (habitual en apps web), expón el servicio con un túnel
   (p. ej. `cloudflared tunnel --url http://localhost:8002`), registra la URL
   `https://<algo>.trycloudflare.com/auth/callback` y usa esa misma en el `.env`.
   Solo hace falta para autorizar: luego el túnel ya no se necesita.
4. Rellena el `.env`:
   ```
   TIKTOK_CLIENT_KEY=...
   TIKTOK_CLIENT_SECRET=...
   TIKTOK_REDIRECT_URI=http://localhost:8002/auth/callback
   TIKTOK_POST_MODE=inbox
   TIKTOK_SCOPES=user.info.basic,video.upload
   ```
5. Levanta el servicio y autoriza la cuenta (una sola vez):
   ```
   docker compose up -d uploader
   xdg-open http://localhost:8002/auth/login
   ```
   El token se guarda en `uploader/.tiktok_token.json` y se **renueva solo**
   (access_token 24 h; refresh_token 365 días).

> Si cambias de modo (`inbox` ↔ `direct`), cambia también `TIKTOK_SCOPES` y
> vuelve a autorizar (`/auth/login`) para conceder el nuevo scope.

## Uso con el modo `inbox`

1. Sube el clip:
   ```bash
   curl -X POST http://localhost:8002/upload \
     -H 'Content-Type: application/json' \
     -d '{"clip_path": "/data/videos/clips/<video>/<clip>.mp4"}'
   ```
2. Abre la **app de TikTok** → recibirás una notificación en la **bandeja de
   entrada**. Ábrela, edítalo y publícalo.

Límite: máximo **5 clips pendientes** en 24 h (`spam_risk_too_many_pending_share`).

## Endpoints

| Método | Ruta             | Descripción                                            |
| ------ | ---------------- | ------------------------------------------------------ |
| GET    | `/health`        | Estado del servicio, autorización y modo actual.       |
| GET    | `/auth/login`    | Redirige a TikTok para autorizar la cuenta.            |
| GET    | `/auth/url`      | Devuelve la URL de autorización en JSON.               |
| GET    | `/auth/callback` | Callback de TikTok (guarda el token).                  |
| GET    | `/auth/status`   | Estado del token (open_id, scope, caducidad).          |
| POST   | `/auth/refresh`  | Fuerza la renovación del access_token.                 |
| POST   | `/auth/revoke`   | Revoca el acceso y borra el token.                     |
| GET    | `/creator-info`  | Info del creador y niveles de privacidad (solo direct).|
| GET    | `/publish-status`| Consulta el estado de un `publish_id` (`?publish_id=...`).|
| POST   | `/upload`        | Sube/publica un clip.                                  |
| POST   | `/upload-batch`  | Sube/publica varios clips en serie.                    |

### `POST /upload`

```json
{
  "clip_path": "/data/videos/clips/<video>/<clip>.mp4",
  "mode": "inbox"
}
```

Con `"mode": "direct"` (o `TIKTOK_POST_MODE=direct`) además puedes enviar
`caption`, `privacy_level`, `disable_comment`, `disable_duet`, `disable_stitch`
e `is_aigc`.

### `POST /upload-batch`

```json
{
  "clips": [
    { "clip_path": "/data/videos/clips/a/1.mp4" },
    { "clip_path": "/data/videos/clips/a/2.mp4" }
  ],
  "stop_on_error": false
}
```

## Notas

- Los ficheros se suben por **chunks** (`FILE_UPLOAD`): subida entera si el clip
  ocupa menos de 64 MB y en trozos de 5–64 MB a partir de ahí. Cada chunk se
  **reintenta** ante errores transitorios de TikTok (5xx/red), porque su endpoint
  de subida devuelve 503 con cierta frecuencia.
- Hay un candado interno para no superar el límite de la API (6 peticiones/min).
- Variables de ajuste: `TIKTOK_POST_MODE`, `TIKTOK_SCOPES`, `TIKTOK_CHUNK_SIZE`,
  `TIKTOK_POLL_INTERVAL`, `TIKTOK_POLL_TIMEOUT`, `TIKTOK_UPLOAD_RETRIES`,
  `TIKTOK_UPLOAD_RETRY_BACKOFF`, `TIKTOK_PRIVACY_LEVEL`,
  `TIKTOK_DISABLE_COMMENT`, `TIKTOK_DISABLE_DUET`, `TIKTOK_DISABLE_STITCH`,
  `TIKTOK_IS_AIGC`.

## Problemas conocidos

- **`spam_risk_too_many_pending_share` (HTTP 429)**: hay **5 borradores sin
  publicar** en las últimas 24 h. Abre la app de TikTok y **publica o elimina**
  los pendientes de la bandeja para liberar huecos.
- **`/upload` expira en `PROCESSING_UPLOAD`** (el clip se subió pero TikTok no
  confirmó): es una degradación temporal de TikTok. No reenvíes en bucle; con el
  `publish_id` que devuelve la respuesta, comprueba el estado más tarde con
  `GET /publish-status?publish_id=...`. Si acaba en `SEND_TO_USER_INBOX`, el
  borrador llegará igualmente a la app.
- **El sandbox no permite publicar en público** por API (`direct` solo admite
  `SELF_ONLY`). El modo `inbox` sí funciona en sandbox: tú publicas desde la app.
