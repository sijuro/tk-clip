"""Tests del ledger: ventana de borradores, pendientes y renders fallidos."""

import time


def test_ventana_borradores_solo_cuenta_inbox(ledger_tmp):
    assert ledger_tmp.inbox_drafts_last_24h() == 0
    ledger_tmp.record_publish("/a.mp4", "inbox")
    ledger_tmp.record_publish("/b.mp4", "direct")
    assert ledger_tmp.inbox_drafts_last_24h() == 1


def test_ventana_borradores_caduca(ledger_tmp):
    ledger_tmp.record_publish("/a.mp4", "inbox")
    futuro = time.time() + ledger_tmp.INBOX_WINDOW_SECONDS + 1
    assert ledger_tmp.inbox_drafts_last_24h(now=futuro) == 0


def test_pending_es_idempotente(ledger_tmp):
    ledger_tmp.add_pending("/a.mp4", "cap", "inbox")
    ledger_tmp.add_pending("/a.mp4", "cap", "inbox")
    assert [p["clip_path"] for p in ledger_tmp.list_pending()] == ["/a.mp4"]
    ledger_tmp.remove_pending("/a.mp4")
    assert ledger_tmp.list_pending() == []


def test_failed_renders_se_reemplazan_por_clave(ledger_tmp):
    ledger_tmp.add_failed_render("/v.mp4", 0.0, 40.0, "sign", "boom")
    ledger_tmp.add_failed_render("/v.mp4", 0.0, 40.0, "sign", "boom2")
    fallidos = ledger_tmp.list_failed_renders()
    assert len(fallidos) == 1
    assert fallidos[0]["error"] == "boom2"
    ledger_tmp.remove_failed_render("/v.mp4", 0.0, 40.0)
    assert ledger_tmp.list_failed_renders() == []
