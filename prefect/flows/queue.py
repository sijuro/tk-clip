"""Flow de cola: procesa URLs pendientes de un fichero.

Formato de `pending.txt`: una URL por línea; las líneas vacías y las que
empiezan por `#` se ignoran. Si una URL falla, se detiene el ciclo para
reintentarla en la siguiente ejecución programada (no se descarta).
"""

import os
from pathlib import Path

from prefect import flow

from flows.process_video import process_video

QUEUE_DIR = Path(os.getenv("QUEUE_DIR", "/app/queue"))
PENDING_FILE = QUEUE_DIR / "pending.txt"


def _read_urls() -> list[str]:
    if not PENDING_FILE.is_file():
        return []
    return [
        line.strip()
        for line in PENDING_FILE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


@flow(name="process-queue", log_prints=True)
def process_queue(publish: bool = False, caption: str = "") -> dict:
    """Procesa en serie la cola de URLs pendientes."""
    urls = _read_urls()
    if not urls:
        print(f"[queue] Sin URLs pendientes en {PENDING_FILE}.")
        return {"processed": [], "remaining": 0}

    processed: list[str] = []
    for url in urls:
        try:
            process_video(url=url, publish=publish, caption=caption)
        except Exception as exc:  # noqa: BLE001 - queremos aislar el fallo por URL
            print(f"[queue] Falló {url}: {exc}. Se reintentará en el próximo ciclo.")
            break
        processed.append(url)

    remaining = [url for url in urls if url not in processed]
    PENDING_FILE.write_text(
        "\n".join(remaining) + ("\n" if remaining else ""),
        encoding="utf-8",
    )
    print(f"[queue] Procesadas {len(processed)}; quedan {len(remaining)}.")
    return {"processed": processed, "remaining": len(remaining)}
