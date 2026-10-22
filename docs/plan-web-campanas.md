# Plan: web de campañas y bot solo como notificador

Estado: **backend `control` y web conectadas al pipeline (Fases 1–6). Pendiente
de tu prueba real.**

## Decisiones

| Tema | Decisión |
| --- | --- |
| Frontend | React + Vite + TypeScript + Tailwind |
| Backend | Nuevo servicio `control` (FastAPI) en el puerto 8005 |
| Estado | SQLite en el volumen `control_state` |
| Programación | Global para toda la cuenta: intervalo + ventana horaria + máximo móvil de 24 h |
| Acceso | Login con contraseña y cookie firmada |
| Bot | Notificaciones **y aprobación de clips**. Sin estado propio: todo pasa por `control` |
| Canales de aprobación | Web y Telegram, siempre sobre el mismo estado |
| Hora al aprobar en Telegram | Automática según las reglas de la campaña |
| Lanzamiento | Solo desde la web; `/nuevo` desaparece de Telegram |

## Arquitectura objetivo

```
Móvil / PC ──────────────┐
                         ▼
                    control (8005) ── lanza flow runs ──▶ prefect-server (4200)
                     │        ▲                              │
       envía clips   │        │ decisión aprobar/rechazar    ▼
       y notifica    ▼        │                         worker + flows
                    bot (8004) ◀── reporta estado ──────────┘
                         ▲
                         │
                     Telegram
```

- `control` es la única fuente de verdad: campañas, reglas, vídeos, clips y agenda.
- Prefect sigue orquestando el cómputo.
- El bot **no guarda estado ni programa subidas**: recibe clips de `control`, los manda a Telegram y, cuando pulsas un botón, llama a `control`.
- Aprobar desde la web o desde Telegram produce exactamente el mismo resultado. `control` actualiza el mensaje de Telegram aunque la aprobación venga de la web.

## Modelo de datos

- `Campaign`: `id`, `name`, `status`, `rules` (JSON), timestamps.
- `Video`: `id`, `campaign_id`, `url`, `title`, `caption`, `status`, `flow_run_id`, `path`, `error`.
- `Clip`: `id`, `video_id`, `path`, `start`, `end`, `duration`, `sign`, `status`, `scheduled_at`, `upload_flow_run_id`, `error`, `decided_via` (`web` / `telegram`), `telegram_message_id`.

### Estados

- **Vídeo:** `queued → downloading → transcribing → planning → rendering → rendered` o `failed`.
- **Clip:** `rendered → approved → scheduled → uploading → uploaded`; también `rejected`, `blocked`, `render_failed`, `upload_failed`.
- **Campaña:** `draft`, `active`, `paused`, `archived`.

### Reglas de campaña

- Duración mínima/máxima del clip.
- Minutos de vídeo por corte (`minutes_per_cut`; 5 = 1 corte cada 5 min).
- Reglas adicionales para DeepSeek (`extra_rules`).
- Menciones y hashtags del título (`mentions`, `hashtags`).
- Idioma (opcional).
- Modo de subida: `inbox` o `direct`.
- Intervalo entre subidas (horas).
- Ventana horaria (inicio/fin).
- Máximo de subidas en 24 h (por defecto 5).
- Primera subida (opcional).
- Zona horaria.
- Notificaciones de Telegram.

El título de TikTok se compone como `sign + menciones + hashtags`. DeepSeek
puede sustituir el cuerpo del título desde las reglas adicionales, pero las
menciones y hashtags se añaden siempre de forma determinista. En modo `inbox`
TikTok no acepta título por API; se muestra en la web y Telegram para copiarlo.

### Cola de vídeos y generación secuencial

- Solo se lanza el primer vídeo de la campaña; el resto queda `queued`.
- El siguiente se lanza cuando al vídeo actual le queda 1 clip pendiente o menos.
- Si un vídeo falla, se permite pasar al siguiente.
- Globalmente solo hay una generación activa (transcripción, cortes y render).
- El dispatcher de `control` se ejecuta tras eventos y cada
  `PIPELINE_DISPATCH_SECONDS` como red de seguridad.

## Aprobación desde Telegram

1. El worker reporta los clips a `control`.
2. `control` guarda los clips y llama al bot con `POST /telegram/send-clips`.
3. El bot manda cada clip con botones `approve:<clip_id>` / `reject:<clip_id>` y devuelve los `message_id` a `control`.
4. Al pulsar, el bot llama a `POST /internal/clips/<id>/decision` en `control`.
5. `control` valida el estado, programa o cancela la subida y responde con el estado final.
6. El bot edita el pie del vídeo con el resultado. Si la decisión vino de la web, `control` pide al bot que edite el mensaje.

Reglas de concurrencia:

- Aprobar dos veces es idempotente: devuelve “ya estaba aprobado”.
- Si ya se subió, no se puede rechazar.
- Si se rechaza un clip programado, `control` cancela el flow run y libera la hora.
- Si el bot está caído, la web sigue funcionando; el mensaje de Telegram se actualiza al volver (outbox).

## Fases

### Fase 0 — Baseline

- [x] Rama `feature/web-campanas`.
- [x] Plan escrito.
- [ ] Tests y compose actuales verificados. **No ejecutado en el entorno del
      agente** (Docker sin permisos); hay que lanzarlo en tu máquina antes de
      tocar el pipeline.

```bash
./prefect/scripts/run_tests.sh
docker compose up -d
curl -s localhost:8004/health | jq
curl -s localhost:4200/api/health | jq
```

### Fase 1 — Prototipo visual con datos mock

Validado visualmente; después sustituido por la versión conectada (ver Fases 2+).

### Fase 2 — Backend `control`

- [x] Servicio `control` en el `compose.yml` (FastAPI + SQLite, puerto 8005).
- [x] Modelos Campaign/Video/Clip y validación de reglas.
- [x] CRUD de campañas, alta de vídeos, reintento de vídeos.
- [x] Endpoints internos para worker y bot (token `CONTROL_TOKEN`).
- [x] Scheduler global (intervalo + ventana + límite móvil 24 h, TZ de campaña).
- [x] Cliente de Prefect y del bot.

### Fase 3 — Conectar frontend y API

- [x] Sin mocks ni `localStorage`: la web lee y escribe en `/api`.
- [x] Polling cada 4 s + refresco al enfocar la pestaña.
- [x] Crear campaña añade vídeos y lanza el pipeline.
- [x] Indicador de conexión y banner de errores.

### Fase 4 — Lanzar pipeline y seguir estado

- [x] `process-video` reporta `downloading/transcribing/planning/rendering/rendered`.
- [x] Reporte de clips y de renders fallidos (task `report-render` con reintentos).
- [x] Estado `failed` con error visible y reintento de vídeo desde la web.

### Fase 5 — Clips, revisión y agenda

- [x] Clips en base de datos; reproductor mp4 con soporte de rango.
- [x] Aprobar reserva hora global y crea el flow run SCHEDULED de `upload-scheduled`.
- [x] Rechazar cancela el flow run; reprogramar cambia la hora.
- [x] `Subir ahora` (solo web) lanza la subida sin esperar hueco en la agenda.
- [x] `Procesar cola` manual solo desde web (sin saltarse la concurrencia global).
- [x] Cada clip se envía a Telegram en cuanto termina su render.
- [x] Limpieza de mp4 rechazados/subidos y del original/transcripción cuando todos los clips están decididos.
- [x] Renders fallidos visibles como clips `render_failed`.

### Fase 6 — Subida, notificaciones y aprobación desde Telegram

- [x] `upload-scheduled` por `clip_id`: consulta el estado y reporta a control.
- [x] Estados `uploading/uploaded/blocked/upload_failed`.
- [x] `control → bot`: `send-clips`, `update-clip`, `notify` (token interno).
- [x] `bot → control`: decisión aprobar/rechazar con `via=telegram`.
- [x] Botones con `clip_id`; edición del mensaje al decidir desde la web.
- [x] Avisos por Telegram de clips subidos (no de bloqueos ni fallos).
- [x] `publish-pending` reporta a control cuando sube un clip bloqueado.

### Fase 7 — Bot sin estado

- [x] Sin `/nuevo` ni `/programar`; las campañas se lanzan desde la web.
- [x] El bot no programa subidas: cada decisión va a `control`.
- [x] Endpoints `/telegram/*` con token interno.
- [ ] Limpieza final del código legacy del bot (store, conversación antigua).

### Fase 8 — Limpieza y seguridad

- Retirar `ledger.json` o migrarlo a `control`.
- Importador opcional de `approvals.json`.
- Login, token interno, protección de rutas de vídeo.
- README y compose definitivos.

## Criterios globales

- Se puede aprobar y rechazar desde la web **y** desde Telegram.
- Ambas vías escriben en `control`; no hay estados duplicados.
- La web cubre el uso diario sin abrir Prefect.
- Aprobar reserva hora y rechazar la libera.
- El límite de TikTok se respeta globalmente.
- Si control o el bot caen, los renders no se pierden.
- Responsive real en móvil y escritorio.

## Resuelto

- Telegram aprueba/rechaza; la hora se asigna automáticamente y hay un botón “Cambiar hora”.
- `/nuevo` y `/programar` se retiran; las campañas se lanzan solo desde la web.
