"""Outils de normalisation et de comparaison de textes."""
from __future__ import annotations

import html
import re
import unicodedata
from difflib import SequenceMatcher

_TAG = re.compile(r"<[^>]+>")
_NON_ALNUM = re.compile(r"[^0-9a-z]+")
_WS = re.compile(r"\s+")


def strip_tags(text: str | None) -> str:
    if not text:
        return ""
    return _WS.sub(" ", html.unescape(_TAG.sub(" ", text))).strip()


def deaccent(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def norm(text: str | None) -> str:
    """Minuscules, sans accents, sans balises ni ponctuation, espaces compactés."""
    if not text:
        return ""
    t = deaccent(strip_tags(text)).lower()
    return _WS.sub(" ", _NON_ALNUM.sub(" ", t)).strip()


def similarity(a: str | None, b: str | None) -> float:
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def token_coverage(needle: str, haystack: str) -> float:
    """Proportion des mots (≥3 lettres) de `needle` présents dans `haystack`."""
    words = [w for w in norm(needle).split() if len(w) >= 3]
    if not words:
        return 0.0
    hay = set(norm(haystack).split())
    return sum(1 for w in words if w in hay) / len(words)


def html_to_text(page: str) -> str:
    page = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", page)
    return strip_tags(page)


def contains_keyword(text: str, keywords: list[str]) -> list[str]:
    """Renvoie les mots-clés (normalisés) trouvés dans le texte."""
    t = " " + norm(text) + " "
    found = []
    for kw in keywords:
        k = norm(kw)
        if k and (" " + k) in t:
            found.append(kw)
    return found
