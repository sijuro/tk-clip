"""Ejecución manual del pipeline desde la línea de comandos.

Carga un fichero de configuración (el mismo `config_path` que acepta el flow) y
ejecuta `process_video` directamente, **sin** pasar por `prefect deployment run`.
Útil para lanzarlo "a mano" mientras iteras.

Uso (dentro del contenedor del worker, que ya tiene `PREFECT_API_URL`):

    python -m flows.run mi-trabajo.yml
    python -m flows.run --config mi-trabajo.yml --clip-max 120
    python -m flows.run --url https://... --clip-min 45 --clip-max 90 --publish

Los flags tienen prioridad sobre el fichero, igual que los `--param` del deployment.
"""

from __future__ import annotations

import argparse

from flows.process_video import process_video


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="flows.run",
        description="Ejecuta el pipeline tk-clip manualmente (con fichero de config opcional).",
    )
    parser.add_argument(
        "config_path",
        nargs="?",
        help="Fichero YAML/JSON de configuración (relativo a CONFIG_DIR o ruta absoluta).",
    )
    parser.add_argument("--config", dest="config_flag", help="Igual que el posicional.")
    parser.add_argument("--url", help="URL del vídeo.")
    parser.add_argument("--caption", help="Texto a usar al publicar.")
    parser.add_argument("--language", help="Idioma para Whisper (por defecto, autodetecta).")
    parser.add_argument(
        "--clip-min", type=float, dest="clip_min_seconds", help="Duración mínima de cada corte."
    )
    parser.add_argument(
        "--clip-max", type=float, dest="clip_max_seconds", help="Duración máxima de cada corte."
    )
    parser.add_argument(
        "--minutes-per-cut",
        type=float,
        dest="minutes_per_cut",
        help="Minutos de vídeo por corte (5 = 1 corte cada 5 minutos).",
    )
    parser.add_argument(
        "--extra-rules",
        dest="extra_rules",
        help="Reglas adicionales para DeepSeek.",
    )
    parser.add_argument("--mentions", help="Menciones para el título de TikTok.")
    parser.add_argument("--hashtags", help="Hashtags para el título de TikTok.")
    parser.add_argument("--mode", choices=["inbox", "direct"], help="Modo de publicación en TikTok.")
    publicar = parser.add_mutually_exclusive_group()
    publicar.add_argument(
        "--publish", dest="publish", action="store_true", help="Publicar en TikTok al terminar."
    )
    publicar.add_argument(
        "--no-publish", dest="publish", action="store_false", help="No publicar (anula el fichero)."
    )
    telegram = parser.add_mutually_exclusive_group()
    telegram.add_argument(
        "--to-telegram",
        dest="send_to_telegram",
        action="store_true",
        help="Enviar los clips al bot de Telegram para aprobarlos (no publica).",
    )
    telegram.add_argument(
        "--no-to-telegram",
        dest="send_to_telegram",
        action="store_false",
        help="No enviar a Telegram (anula el fichero).",
    )
    parser.set_defaults(publish=None, send_to_telegram=None)  # sin flag, decide el fichero/flow
    return parser


def main(argv: list[str] | None = None) -> dict:
    """Parsea los argumentos y lanza el flow. Devuelve su resultado."""
    args = build_parser().parse_args(argv)
    return process_video(
        url=args.url,
        publish=args.publish,
        send_to_telegram=args.send_to_telegram,
        caption=args.caption,
        language=args.language,
        clip_min_seconds=args.clip_min_seconds,
        clip_max_seconds=args.clip_max_seconds,
        minutes_per_cut=args.minutes_per_cut,
        extra_rules=args.extra_rules,
        mentions=args.mentions,
        hashtags=args.hashtags,
        mode=args.mode,
        config_path=args.config_flag or args.config_path,
    )


if __name__ == "__main__":
    main()
