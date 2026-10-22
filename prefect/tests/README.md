# Tests y paridad

## 1. Tests offline (rápidos, sin servicios)

Cubren la orquestación sin arrancar nada:

- `test_clients.py` — endpoint y payload correctos de cada cliente (mock de httpx con `respx`).
- `test_tasks.py` — políticas declaradas (reintentos, timeouts, caché, `retry_condition_fn`), cuerpo de las tasks y guard de borradores.
- `test_process_video.py` — orden download → transcribe → plan → render(por corte) → publish, tolerancia a un clip fallido y registro en el ledger.
- `test_titles.py` — composición del título de TikTok (sign + menciones + hashtags).
- `test_ledger.py` — ventana de borradores, pendientes y renders fallidos.
- `test_compare.py` — reglas del comparador de manifiestos.

```bash
./prefect/scripts/run_tests.sh          # usa la imagen oficial de Prefect (requiere docker)
```

Sin Docker, con Prefect instalado en local:

```bash
cd prefect && pip install -r requirements-dev.txt && python -m pytest
```

## 2. Test end-to-end contra el stack real

```bash
export PREFECT_API_URL=http://localhost:4200/api
export TKCLIP_E2E_URL='https://www.youtube.com/watch?v=...'
cd prefect && python -m pytest tests/test_parity_e2e.py
```

Comprueba que Prefect produce un clip por corte, en 1080x1920 y con la duración del corte.

## 3. Paridad n8n vs Prefect

**Punto clave:** los cortes los genera DeepSeek (LLM), así que **no** son reproducibles.
La paridad se evalúa en tres niveles:

| Nivel | ¿Debe coincidir? |
| --- | --- |
| Transcripción (hash del texto) | **Sí** (mismo modelo/idioma de Whisper) |
| Nº de cortes y nº de clips | **Sí** |
| Resolución, códecs y duración de cada clip | **Sí** |
| Fronteras exactas de los cortes (`start`/`end`/`sign`) | No (solo se avisa con un IoU) |

Procedimiento (cada orquestador descarga el vídeo con un `file_id` nuevo, así que no colisionan):

```bash
# 1) Ejecuta el vídeo con n8n
docker compose --profile n8n up -d
# ...lanzas el workflow de n8n y esperas a que genere transcripción y clips...

# 2) Manifiesto del lado n8n
./prefect/scripts/parity.sh build --video videos/<id_n8n>.mp4 --out /tmp/n8n.json

# 3) Ejecuta el MISMO vídeo con Prefect (n8n ya no hace falta)
docker compose --profile n8n down
docker compose up -d --build
docker compose exec prefect-worker \
  prefect deployment run 'process-video/process-video' --param url='<misma url>'
# ...esperas a que termine...

# 4) Manifiesto del lado Prefect y comparación
./prefect/scripts/parity.sh build --video videos/<id_prefect>.mp4 --out /tmp/prefect.json
./prefect/scripts/parity.sh compare /tmp/n8n.json /tmp/prefect.json
```

`compare` devuelve exit code 0 si la paridad es correcta (con avisos) y 1 si falla una
comprobación requerida. Flags útiles:

- `--allow-transcription-diff` — baja la diferencia de transcripción a aviso (si cambiaste de modelo).
- `--duration-tol 1.0` — tolerancia de duración de clip vs corte.
- `--json` — salida legible por máquina.

> Nota: `ffprobe` es necesario para comparar resolución/códecs. Si no está en la máquina
> donde corres `parity.sh`, solo se compararán recuentos y transcripción (con un aviso).
