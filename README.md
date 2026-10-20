# tk-clip

Pipeline de generación de clips verticales para TikTok: descarga un vídeo,
lo transcribe, elige los mejores cortes con un LLM, los renderiza en 9:16 con
subtítulos y cartel, y opcionalmente los publica en TikTok.

La orquestación la hace **Prefect** (antes n8n).

## Servicios

| Servicio | Puerto | Qué hace |
| --- | --- | --- |
| `downloader` | 8000 | `POST /download` — descarga con yt-dlp a `/data/videos` |
| `transcriber` | 8003 | `POST /transcribe` (Whisper) y `POST /plan-cuts` (DeepSeek elige los cortes) |
| `editor` | 8001 | `POST /make-clip` — autocrop 9:16 + subtítulos karaoke + cartel |
| `uploader` | 8002 | `POST /upload` — publica en TikTok (inbox/direct) |
| `bot` | 8004 | Bot de Telegram: lanza el pipeline, aprueba clips y programa subidas |
| `prefect-server` | 4200 | API + UI de Prefect |
| `prefect-worker` | — | Ejecuta los flows |

Todos comparten el volumen `./videos` (`/data/videos`) para las transcripciones
(`videos/transcripts/`) y los clips (`videos/clips/<id>/`).

## Bot de Telegram (flujo completo)

El servicio `bot` (puerto 8004, estado en el volumen `bot_state`) permite hacer
todo desde Telegram:

1. `/nuevo` pide **URL**, **duración min-max** (p. ej. `30-60`) y **título**, y
   lanza `process-video` con `send_to_telegram=true`.
2. Al terminar el render, manda **cada clip con sus botones** `Aprobar`/`Rechazar`.
3. Los aprobados entran en una **cola**: si está vacía te pregunta la hora del
   primero; los siguientes se programan cada `UPLOAD_INTERVAL_HOURS` (8 h por
   defecto).
4. A su hora, el deployment `upload-scheduled` sube el clip a la **bandeja de
   TikTok** (`inbox`) y el bot te avisa para que lo publiques a mano.
5. Cuando la cola queda vacía, el bot te propone **generar otro vídeo**.

Comandos: `/nuevo`, `/programar`, `/start`, `/cancelar`.

Variables: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `UPLOAD_INTERVAL_HOURS`.

## Arranque

```bash
docker compose up -d --build
```

- UI de Prefect: <http://localhost:4200> (el server tarda ~1 min en el primer arranque).
- El worker registra solo los deployments al arrancar (`prefect/entrypoint.sh`).
- La UI llama a la API con la ruta **relativa** `/api`, así que funciona entres por
  `localhost`, por la IP del servidor o por un dominio/túnel, sin configurar nada.
  Si algún día UI y API viven en dominios distintos, define `PREFECT_UI_API_URL`
  (absoluta) en `.env`.
- **Nada está programado**: los cuatro deployments se lanzan a mano.

## Deployments

| Deployment | Cuándo | Qué hace |
| --- | --- | --- |
| `process-video` | manual | Pipeline completo de un vídeo |
| `process-queue` | manual | Procesa `prefect/queue/pending.txt` |
| `publish-pending` | manual | Publica clips bloqueados por la ventana de TikTok |
| `retry-failed` | manual | Reconcilia clips cuyo render falló |
| `upload-scheduled` | el bot lo programa | Sube un clip aprobado a su hora (SCHEDULED) |

```bash
# Un vídeo concreto (y publicar el resultado)
docker compose exec prefect-worker \
  prefect deployment run 'process-video/process-video' \
  --param url='https://www.youtube.com/watch?v=...' \
  --param publish=true --param caption='mi clip'

# Cola de URLs: edita el fichero (una URL por línea) y lanza el flow
$EDITOR prefect/queue/pending.txt
docker compose exec prefect-worker prefect deployment run 'process-queue/process-queue'

# Publicar lo que quedó pendiente por la ventana de TikTok
docker compose exec prefect-worker prefect deployment run 'publish-pending/publish-pending'

# Reconciliar renders fallidos
docker compose exec prefect-worker prefect deployment run 'retry-failed/retry-failed'
```

### Configuración por ejecución (fichero)

Los ajustes de `process-video` se pueden pasar sueltos **o en un fichero**
YAML/JSON. Esto es lo que permite que dos ejecuciones en paralelo usen valores
distintos de `clip_min`/`clip_max`: las variables de entorno del worker son
globales al contenedor y no lo permiten.

| Parámetro | Por defecto | Qué es |
| --- | --- | --- |
| `url` | — (o en el fichero) | URL del vídeo |
| `publish` | `false` | Publicar cada clip en TikTok |
| `caption` | `""` | Texto al publicar |
| `language` | autodetecta | Idioma para Whisper |
| `clip_min_seconds` / `clip_max_seconds` | los del downloader | Duración mín./máx. de cada corte |
| `mode` | `inbox` | `inbox` (borrador) o `direct` |
| `config_path` | — | Fichero YAML/JSON con estos ajustes |

Los ficheros viven en `prefect/configs/` (montado en `/app/configs`); hay un
`example.yml`. La ruta puede ser absoluta o relativa a ese directorio, y **lo que
pases con `--param` tiene prioridad sobre el fichero**.

Fichero `prefect/configs/mi-trabajo.yml`:

```yaml
url: https://www.youtube.com/watch?v=XXXXXXXXXXX
clip_min_seconds: 45
clip_max_seconds: 90
publish: true
caption: "mi clip"
```

Y se lanza así:

```bash
# Todo sale del fichero
docker compose exec prefect-worker \
  prefect deployment run 'process-video/process-video' \
  --param config_path=mi-trabajo.yml

# El fichero fija los valores; --param los sobreescribe puntualmente
docker compose exec prefect-worker \
  prefect deployment run 'process-video/process-video' \
  --param config_path=mi-trabajo.yml --param clip_max_seconds=120
```

#### Lanzar desde la web

El deployment `process-video` trae `config_path: default.yml` como **parámetro por
defecto**, así que en la UI basta *Deployments → process-video → Run* (sin tocar
nada) para ejecutar `prefect/configs/default.yml`.

- Para otro trabajo: pestaña **Custom** → `{ "config_path": "mi-trabajo.yml" }`.
- El fichero se lee **al ejecutar**, no al desplegar: edítalo y vuelve a pulsar
  Run, sin reconstruir nada.
- Cualquier valor que pongas en la web tiene prioridad sobre el fichero.

### Ejecución manual (sin `deployment run`)

Si prefieres lanzarlo "a mano" (por ejemplo mientras iteras), hay un runner que
usa el mismo fichero de configuración y no depende del deployment:

```bash
# Todo desde el fichero
./prefect/scripts/run.sh mi-trabajo.yml

# Con overrides puntuales
./prefect/scripts/run.sh mi-trabajo.yml --clip-max 120

# Sin fichero, todo por flags
./prefect/scripts/run.sh --url 'https://...' --clip-min 45 --clip-max 90 --publish
```

Por dentro es `python -m flows.run ...` dentro del contenedor del worker, así que
crea igualmente un *flow run* (lo ves en la UI) y respeta los límites de
concurrencia. Ejecuta `./prefect/scripts/run.sh --help` para ver todas las opciones.

### Volver a automatizar (opcional)

En `prefect/prefect.yaml` cada deployment tiene su bloque `schedules` comentado
con su cron; descoméntalo y re-despliega:

```bash
docker compose exec prefect-worker prefect deploy --all --prefect-file /app/prefect.yaml
```

> Ojo: quitar `schedules` del YAML y re-desplegar **no** borra una programación ya
> existente en el server. Para eso: `prefect deployment schedule clear <flow>/<deployment> --accept-yes`.

## Concurrencia

Se gobierna con límites globales de Prefect (creados por el entrypoint del worker):

| Límite | Valor | Recurso |
| --- | --- | --- |
| `editor-9x16` | 1 | Render de clips (1 editor, sin GPU) |
| `whisper` | 1 | Modelo Whisper en memoria |
| `deepseek` | 2 | Llamadas a `plan-cuts` |
| `downloader` | 2 | Descargas simultáneas |
| `tiktok-publish` | 1 | Publicaciones en TikTok |

Un GIF animado de clips se renderiza en serie, pero **aislado por clip**: si uno
falla, el resto continúa y el fallido se registra para `retry-failed`.

## Estado y límites de TikTok

El worker guarda un ledger (`prefect_worker_state:/app/state/ledger.json`) con:

- publicaciones hechas (para la ventana de 24 h),
- clips pendientes de publicar,
- renders fallidos.

TikTok solo admite **5 borradores en 24 h**. Si el ledger cuenta 5 envíos
`inbox` recientes, `publish_clip` lanza `PublishBlocked` en vez de fallar: el clip
queda pendiente para que lo subas con `publish-pending` cuando la ventana se libere.
Lo mismo si es TikTok quien responde `spam_risk_too_many_pending_share` o
`spam_risk_too_many_posts`; otros `spam_risk` (p. ej. baneo) sí fallan.
Es una cuenta **conservadora** (no sabe si ya publicaste el borrador en la app);
ajustable con `MAX_INBOX_DRAFTS` e `INBOX_WINDOW_SECONDS`.

## n8n (opcional, solo para paridad)

n8n ya no arranca por defecto. Para comparar su salida con la de Prefect:

```bash
docker compose --profile n8n up -d
```

Procedimiento de paridad completo en [`prefect/tests/README.md`](prefect/tests/README.md).
El volumen `n8n_data` se conserva intacto; para retirarlo definitivamente hay que
borrar el servicio `n8n` de `compose.yml` y el volumen `n8n_data` **tras** haber
verificado la paridad.

## Tests

```bash
./prefect/scripts/run_tests.sh          # unitarios offline (imagen de Prefect)
./prefect/scripts/parity.sh compare a.json b.json
```

Plan de migración y decisiones: [`docs/plan-migracion-prefect.md`](docs/plan-migracion-prefect.md).
