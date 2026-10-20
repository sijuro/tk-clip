"""Manifiesto estructural de una ejecución, para comparar orquestadores.

Un manifiesto resume los artefactos en disco (transcripción, plan de cortes y
clips) de una ejecución concreta. Se genera igual para n8n y para Prefect, así
que sirve para comparar dos ejecuciones sin depender de sus APIs.

Uso:
    python -m parity.manifest build  --video videos/<id>.mp4 --out /tmp/n8n.json
    python -m parity.manifest build  --video videos/<id>.mp4 --out /tmp/prefect.json
    python -m parity.manifest compare /tmp/n8n.json /tmp/prefect.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

from parity.compare import compare_manifests


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def probe(path: Path) -> dict:
    """Metadatos multimedia con ffprobe (vacío si no está disponible)."""
    exe = shutil.which("ffprobe")
    if not exe:
        return {}
    cmd = [exe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return {}
    if result.returncode != 0:
        return {}
    try:
        data = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        return {}
    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = fmt.get("duration") or video.get("duration")
    size = fmt.get("size")
    return {
        "duration": round(float(duration), 3) if duration else None,
        "width": video.get("width"),
        "height": video.get("height"),
        "video_codec": video.get("codec_name"),
        "audio_codec": (audio or {}).get("codec_name"),
        "has_audio": audio is not None,
        "size": int(size) if size else path.stat().st_size,
    }


def build_manifest(video: Path, transcripts_dir: Path, clips_dir: Path) -> dict:
    key = video.stem

    transcription: dict = {}
    transcription_json = transcripts_dir / f"{key}.json"
    if transcription_json.is_file():
        data = json.loads(transcription_json.read_text(encoding="utf-8"))
        text = data.get("text") or " ".join(s.get("text", "") for s in data.get("sentences", []))
        transcription = {
            "language": data.get("language"),
            "sentences": len(data.get("sentences", [])),
            "words": len(data.get("words", [])),
            "text_sha256": _sha256(text.strip()),
        }

    plan: dict = {}
    cuts_json = transcripts_dir / f"{key}.cuts.json"
    if cuts_json.is_file():
        data = json.loads(cuts_json.read_text(encoding="utf-8"))
        cuts = data.get("cuts", [])
        plan = {
            "duration": data.get("duration"),
            "min_seconds": data.get("min_seconds"),
            "max_seconds": data.get("max_seconds"),
            "clips_per_minute": data.get("clips_per_minute"),
            "model": data.get("model"),
            "count": len(cuts),
            "cuts": [
                {"start": c.get("start"), "end": c.get("end"), "sign": c.get("sign")} for c in cuts
            ],
            "cuts_sha256": _sha256(
                json.dumps(
                    [{"start": c.get("start"), "end": c.get("end")} for c in cuts], sort_keys=True
                )
            ),
        }

    clips = []
    clip_dir = clips_dir / key
    if clip_dir.is_dir():
        for mp4 in sorted(clip_dir.glob("*.mp4")):
            meta = probe(mp4)
            clips.append({"name": mp4.name, **meta, "size": meta.get("size") or mp4.stat().st_size})

    return {
        "video": {"filename": video.name, "file_id": key, **probe(video)},
        "transcription": transcription,
        "plan": plan,
        "clips": clips,
    }


def _cmd_build(args: argparse.Namespace) -> int:
    manifest = build_manifest(
        Path(args.video), Path(args.transcripts_dir), Path(args.clips_dir)
    )
    Path(args.out).write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Manifiesto escrito en {args.out}")
    print(
        f"  video={manifest['video']['filename']} "
        f"cortes={manifest['plan'].get('count')} clips={len(manifest['clips'])}"
    )
    return 0


def _cmd_compare(args: argparse.Namespace) -> int:
    a = json.loads(Path(args.a).read_text(encoding="utf-8"))
    b = json.loads(Path(args.b).read_text(encoding="utf-8"))
    report = compare_manifests(
        a,
        b,
        duration_tol=args.duration_tol,
        size_tol_pct=args.size_tol_pct,
        allow_transcription_diff=args.allow_transcription_diff,
    )

    if args.json:
        print(
            json.dumps(
                {
                    "passed": report.passed,
                    "checks": [c.__dict__ for c in report.checks],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        for check in report.checks:
            icon = "OK  " if check.ok else ("FALLO" if check.required else "aviso")
            detail = f" — {check.detail}" if check.detail else ""
            print(f"[{icon}] {check.name}{detail}")
        print()
        if report.passed:
            print(f"PARIDAD OK ({len(report.warnings)} aviso(s))")
        else:
            print(f"PARIDAD FALLIDA ({len(report.failures)} comprobación(es) requeridas)")

    return 0 if report.passed else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="parity.manifest")
    sub = parser.add_subparsers(dest="cmd", required=True)

    build = sub.add_parser("build", help="Genera el manifiesto de una ejecución")
    build.add_argument("--video", required=True, help="Vídeo fuente (p. ej. videos/<id>.mp4)")
    build.add_argument("--transcripts-dir", default="videos/transcripts")
    build.add_argument("--clips-dir", default="videos/clips")
    build.add_argument("--out", required=True, help="Fichero JSON de salida")
    build.set_defaults(func=_cmd_build)

    compare = sub.add_parser("compare", help="Compara dos manifiestos")
    compare.add_argument("a")
    compare.add_argument("b")
    compare.add_argument("--duration-tol", type=float, default=1.0)
    compare.add_argument("--size-tol-pct", type=float, default=0.10)
    compare.add_argument("--allow-transcription-diff", action="store_true")
    compare.add_argument("--json", action="store_true")
    compare.set_defaults(func=_cmd_compare)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
