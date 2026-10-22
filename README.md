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
| `bot` | 8004 | Bot de Telegram: avisos y aprobación de clips (sin estado propio) |
| `control` | 8005 | API + SQLite: campañas, vídeos, clips y agenda (fuente de verdad) |
| `frontend` | 5173 | Web de campañas (React + Vite; proxya `/api` a `control`) |
| `prefect-server` | 4200 | API + UI de Prefect |
| `prefect-worker` | — | Ejecuta los flows |

Todos comparten el volumen `./videos` (`/data/videos`) para las transcripciones
(`videos/transcripts/`) y los clips (`videos/clips/<id>/`).

## Bot de Telegram (avisos y aprobación)

El servicio `bot` ya no guarda estado ni programa subidas: `control` es la
fuente de verdad y el bot es el canal de Telegram.

1. `process-video` avisa a `control` **en cuanto termina cada clip** y `control`
   manda ese clip al bot.
2. El bot envía **cada clip con sus botones** `Aprobar`/`Rechazar`; al pulsar,
   llama a `control`, que programa la subida según las reglas de la campaña.
3. Si apruebas desde la web, `control` edita el mensaje de Telegram para que
   quede alineado.
4. A su hora, el deployment `upload-scheduled` sube el clip a la **bandeja de
   TikTok** (`inbox`) y `control` te avisa por Telegram.
5. Si la ventana de TikTok se llena, el clip queda `blocked` y se reintenta con
   `publish-pending`.

Telegram queda limitado a **aprobar/rechazar clips** y a **avisar de clips
subidos**. La subida inmediata y el procesado manual de la cola se hacen desde la
web.

Comandos: `/start`, `/id`, `/cancelar`. Las campañas se lanzan solo desde la web.

Variables: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `UPLOAD_INTERVAL_HOURS`,
`CONTROL_URL`, `CONTROL_TOKEN`.

## Frontend de campañas

La web de campañas (React + Vite) lee y escribe en `control`: campañas con sus
reglas, vídeos con el estado del pipeline, clips con aprobación/rechazo y
reprogramación, subida inmediata (`Subir ahora`) y agenda global de subidas.

```bash
docker compose up -d --build
```

El frontend monta `./frontend` como volumen, así que para cambios de código basta
con `docker compose restart frontend` (sin `--build`).

Abre <http://localhost:5173> (o `http://IP_DEL_SERVIDOR:5173` desde el móvil).
La API de `control` queda en <http://localhost:8005> y su estado en el volumen
`control_state` (`/app/state/control.db`).

Cada campaña define **minutos por corte**, reglas adicionales para DeepSeek y
el sufijo del título de TikTok (menciones y hashtags). El título final de cada
clip es `sign + menciones + hashtags`; DeepSeek puede cambiar el cuerpo del
título desde las reglas adicionales, pero nunca el número ni la duración de los
cortes. En modo `inbox`, la API de TikTok ignora el título: se muestra en la web
y en Telegram para copiarlo al publicar el borrador en la app.

Detalles y comprobaciones: [`frontend/README.md`](frontend/README.md). El plan
completo (campañas, reglas, agenda y conexión con Prefect) está en
[`docs/plan-web-campanas.md`](docs/plan-web-campanas.md).

## Cola de vídeos y generación secuencial

- Al crear una campaña con varios vídeos, solo se lanza el primero. Los demás
  quedan en estado `queued` esperando su turno.
- El siguiente vídeo de la campaña se lanza cuando al vídeo actual le queda
  **1 clip pendiente o menos** (por ejemplo, al subir el penúltimo).
- Si un vídeo falla, se deja pasar al siguiente para no bloquear la campaña.
- Globalmente solo puede haber **una generación a la vez** (descarga,
  transcripción, cortes y render). Los vídeos de otras campañas esperan turno.
  Esto se controla en `control` y se refuerza con los límites de Prefect
  (`whisper=1`, `deepseek=1`, `editor-9x16=1`).
- El dispatcher se ejecuta al crear/añadir vídeos, al terminar un render, al
  subir/rechazar clips y cada `PIPELINE_DISPATCH_SECONDS` (15 s por defecto).
- Además del arranque automático, puedes lanzar la cola a mano desde la web:
  - botón «Procesar cola» en el resumen y en el detalle de campaña,
  - «Procesar ahora» en cada vídeo que espera turno.
  El lanzamiento manual se salta el orden de la campaña, pero nunca el límite
  global de una generación simultánea.

## Limpieza de almacenamiento

- Al **rechazar** un clip se borra su mp4.
- Al **subir** un clip correctamente también se borra su mp4 local.
- Cuando todos los clips de un vídeo están **aprobados o rechazados**, se borra
  el vídeo original descargado y su transcripción (`.json` y `.cuts.json`).
  No hay que esperar a que se suban: el fuente ya no se necesita para renderizar.
- Los clips `blocked`, `upload_failed`, `rendered` o programados conservan sus
  ficheros para poder reintentar la subida o revisarlos.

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
distintos de `clip_min`/`clip_max`/`minutes_per_cut`: las variables de entorno
del worker son globales al contenedor y no lo permiten.

| Parámetro | Por defecto | Qué es |
| --- | --- | --- |
| `url` | — (o en el fichero) | URL del vídeo |
| `publish` | `false` | Publicar cada clip en TikTok |
| `caption` | `""` | Título de TikTok (en campañas se compone con sign + menciones + hashtags) |
| `language` | autodetecta | Idioma para Whisper |
| `clip_min_seconds` / `clip_max_seconds` | los del downloader | Duración mín./máx. de cada corte |
| `minutes_per_cut` | `5` | Minutos de vídeo por corte (5 = 1 corte cada 5 min) |
| `extra_rules` | `""` | Reglas adicionales para DeepSeek |
| `mentions` / `hashtags` | `""` | Sufijo del título de TikTok |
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
minutes_per_cut: 5
extra_rules: "prioriza momentos polémicos y títulos directos"
mentions: "@cuenta1"
hashtags: "#politica #entrevista"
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
| `deepseek` | 1 | Llamadas a `plan-cuts` |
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
