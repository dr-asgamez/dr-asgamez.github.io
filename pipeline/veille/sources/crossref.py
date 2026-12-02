"""Crossref REST API — vérification indépendante des DOI."""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

from ..http import HttpClient

BASE = "https://api.crossref.org/works/"


class CrossrefError(Exception):
    pass


def lookup(http: HttpClient, doi: str, mailto: str) -> dict[str, Any] | None:
    """Renvoie les métadonnées Crossref, None si le DOI n'existe pas chez Crossref.

    Lève HttpError/CrossrefError si le service est indisponible.
    """
    resp = http.get(BASE + quote(doi, safe="/"), params={"mailto": mailto} if mailto else None)
    if resp.status_code == 404:
        return None
    if resp.status_code != 200:
        raise CrossrefError(f"Crossref HTTP {resp.status_code}")
    msg = resp.json().get("message", {})
    issued = (msg.get("issued") or {}).get("date-parts") or [[None]]
    authors = msg.get("author") or []
    return {
        "doi": msg.get("DOI"),
        "title": (msg.get("title") or [""])[0],
        "first_author_family": authors[0].get("family") if authors else None,
        "container": (msg.get("container-title") or [""])[0],
        "year": issued[0][0] if issued and issued[0] else None,
    }
