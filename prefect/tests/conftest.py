"""Añade la raíz de `prefect/` al sys.path y fixtures comunes."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]  # .../prefect
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def ledger_tmp(tmp_path, monkeypatch):
    """Redirige el ledger a un fichero temporal para no tocar /app/state."""
    from flows import ledger

    monkeypatch.setattr(ledger, "LEDGER_PATH", tmp_path / "ledger.json")
    return ledger
