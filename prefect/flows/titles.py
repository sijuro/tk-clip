"""Composición determinista del título de TikTok de cada clip.

DeepSeek solo puede proponer el cuerpo del título (`title`). Las menciones y
los hashtags de la campaña se añaden siempre aquí, sin depender del modelo, para
que el resultado sea estable y no se dupliquen.
"""

from __future__ import annotations

import re

MAX_TITLE_LENGTH = 2200
_WHITESPACE = re.compile(r"\s+")


def _clean(value: str | None) -> str:
    return _WHITESPACE.sub(" ", str(value or "").replace("\n", " ")).strip()


def compose_title(
    body: str | None,
    mentions: str | None = "",
    hashtags: str | None = "",
) -> str:
    """Devuelve `body + menciones + hashtags`, sin duplicar tokens.

    El cuerpo lo puede haber cambiado DeepSeek; el sufijo siempre sale de las
    reglas de la campaña. Se respeta el límite de 2200 caracteres de TikTok
    recortando primero el cuerpo para no perder menciones/hashtags.
    """
    body = _clean(body)
    suffix = " ".join(
        part for part in (_clean(mentions), _clean(hashtags)) if part
    )
    if not suffix:
        return body[:MAX_TITLE_LENGTH]

    existing = {word.lower() for word in body.split()}
    suffix_words = []
    for word in suffix.split():
        key = word.lower()
        if key not in existing:
            existing.add(key)
            suffix_words.append(word)
    suffix = " ".join(suffix_words)
    if not suffix:
        return body[:MAX_TITLE_LENGTH]

    room = MAX_TITLE_LENGTH - len(suffix) - 1
    if room <= 0:
        return suffix[:MAX_TITLE_LENGTH]
    body = body[:room].rstrip()
    return f"{body} {suffix}".strip() if body else suffix


def title_for_cut(
    cut: dict,
    mentions: str | None = "",
    hashtags: str | None = "",
    extra_rules: str | None = "",
) -> str:
    """Título final de un corte: `title` de DeepSeek o, por defecto, `sign`.

    Solo se acepta el `title` del modelo cuando hay reglas adicionales: sin
    ellas el título debe ser siempre `sign + menciones + hashtags`.
    """
    body = cut.get("title") if str(extra_rules or "").strip() else None
    body = body or cut.get("sign") or ""
    return compose_title(str(body), mentions, hashtags)
