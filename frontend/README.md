# Frontend · web de campañas

Interfaz de la web de campañas de tk-clip (React + Vite + TypeScript + Tailwind).
Habla con el servicio `control` (FastAPI + SQLite), que es la fuente de verdad de
campañas, vídeos, clips y agenda.

## Qué incluye

- Resumen con métricas, campañas y próximas subidas.
- Lista de campañas con búsqueda y filtros.
- Detalle de campaña:
  - reglas y edición de reglas,
  - vídeos con el estado real del pipeline (descarga → transcripción → cortes → render),
  - cola secuencial: un vídeo a la vez y el siguiente cuando se acaban los clips,
  - clips con estados, aprobación/rechazo y reprogramación,
  - agenda de la campaña.
- Formulario de nueva campaña con reglas y URLs iniciales; al crear se lanzan los
  flow runs de Prefect. Incluye minutos por corte, reglas adicionales para
  DeepSeek y menciones/hashtags del título de TikTok.
- Agenda global por días.
- Cola de generación manual: «Procesar cola» en resumen/detalle y «Procesar
  ahora» en cada vídeo pendiente.
- Al rechazar o subir un clip se elimina su fichero; cuando el vídeo no tiene
  clips pendientes se borran también el original y la transcripción.
- Aprobación también desde Telegram: los mensajes muestran el mismo estado y las
  decisiones quedan sincronizadas vía `control`.

## Ejecutar

Desde la raíz del repo:

```bash
docker compose up -d --build
```

El código de `frontend/` se monta dentro del contenedor y `node_modules` vive en
el volumen `frontend_node_modules`. Por eso, para cambios de código o de
configuración de Vite basta con reiniciar el servicio, sin reconstruir la imagen:

```bash
docker compose restart frontend
```

Si cambian `package.json` o `package-lock.json`, actualiza las dependencias dentro
del volumen sin reconstruir la imagen:

```bash
docker compose exec frontend npm ci
docker compose restart frontend
```

La imagen solo hay que reconstruirla si cambia el propio `Dockerfile`.

Servicios implicados:

- `frontend` (5173): la web. Proxya `/api` hacia `control`.
- `control` (8005): API + SQLite (volumen `control_state`).

Abre `http://localhost:5173` en el PC o `http://IP_DEL_SERVIDOR:5173` en el móvil.

Para desarrollo local con Node 20+:

```bash
cd frontend
npm ci
npm run dev -- --host 0.0.0.0
```

(Por defecto proxya `/api` a `http://127.0.0.1:8005`; se puede cambiar con
`VITE_PROXY_TARGET`.)

## Comprobaciones

1. En el resumen, cambia entre 390 px y 1440 px: sin scroll horizontal.
2. Crea una campaña (nombre, reglas y una URL): se crean los vídeos y Prefect
   lanza `process-video` (verás los flow runs en la UI de Prefect, puerto 4200).
3. El estado del vídeo avanza: `downloading → transcribing → planning →
   rendering → rendered`.
4. Al terminar, aparecen los clips con su estado. Los fallidos se ven en rojo.
5. Te llega el aviso de Telegram con cada clip y sus botones.
6. Pulsa **Aprobar**: el clip queda `scheduled` con una hora dentro de la ventana
   de la campaña, respetando el intervalo y el límite global de TikTok.
   **Subir ahora** lo sube de inmediato, sin esperar la agenda.
7. El mensaje de Telegram se actualiza solo (aprobación cruzada web/bot).
8. **Cambiar hora** reprograma el flow run de subida.
9. **Rechazar** cancela la subida programada.
10. La agenda muestra las horas reservadas de todas las campañas.

## Problemas típicos

- **La web no carga datos**: revisa `docker compose logs control frontend`. El
  banner rojo muestra el error de la API.
- **Un vídeo se queda en `queued`**: mira los logs de `prefect-worker`; si
  `control` no pudo lanzar el flow, el vídeo aparece en `failed` con el error.
- **No hay vista previa de los clips**: la web no reproduce los mp4, solo
  muestra sus datos y estado; la revisión se hace desde Telegram o tras la
  subida.
- **Reiniciar el estado de verdad**: borra el volumen `control_state`.

## Build

```bash
npm run build
```

Genera `dist/`. En desarrollo Vite sirve la app con proxy a `control`; en una
futura fase, `control` puede servir `dist/` directamente en un solo puerto.
