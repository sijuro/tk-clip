import pathlib

p = pathlib.Path("/opt/autocrop-vertical/main.py")
s = p.read_text(encoding="utf-8")

# El ffmpeg interno de Autocrop escribe la barra de progreso en stderr, que solo se
# lee al terminar. En proceso lento el buffer del pipe (64 KB) se llena, ffmpeg se
# bloquea y el bucle de frames se queda colgado. Con -nostats -loglevel error se
# silencia ese progreso y solo se conservan los errores (que sí se reportan al fallar).
old = "        'ffmpeg', '-y', '-f', 'rawvideo', '-vcodec', 'rawvideo',\n"
new = "        'ffmpeg', '-y', '-nostats', '-loglevel', 'error', '-f', 'rawvideo', '-vcodec', 'rawvideo',\n"

if old not in s:
    raise SystemExit("patch_ffmpeg_stats: no se encontró el comando ffmpeg de procesado")

s = s.replace(old, new, 1)
p.write_text(s, encoding="utf-8")
print("autocrop patched: ffmpeg -nostats -loglevel error (evita el bloqueo por stderr lleno)")
