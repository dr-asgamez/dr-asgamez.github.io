"""Surveillance de pages officielles (recommandations, congrès) et contrôle des liens.

Méthode (v2) : la page est lue deux fois à quelques secondes d'intervalle. Seules les lignes
de texte identiques dans les deux lectures sont conservées : les éléments dynamiques
(horodatages, jetons, compteurs, carrousels) disparaissent ainsi de l'empreinte. Les lignes
ressemblant à des heures ou à des identifiants techniques sont également ignorées.
Une alerte « page officielle modifiée — à revoir » n'est émise que si cette empreinte stable
change d'une semaine à l'autre. La page n'est ni interprétée ni résumée.
"""
from __future__ import annotations

import hashlib
import re
import time
from datetime import datetime, timezone
from typing import Any

from .http import HttpClient, HttpError
from .textutil import strip_tags

METHOD = "v2-lignes-stables"

_BLOCK = re.compile(r"(?i)<\s*(br|/p|/div|/li|/h[1-6]|/tr|/td|/th|/section|/article|/header|/footer|/a)\b[^>]*>")
_DROP = re.compile(r"(?is)<(script|style|noscript|svg|template)[^>]*>.*?</\1>")
_VOLATILE = re.compile(r"\b\d{1,2}[:h]\d{2}\b|\b[0-9a-f]{16,}\b|\b[A-Za-z0-9_-]{24,}\b")


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def text_lines(html: str) -> set[str]:
    html = _DROP.sub(" ", html)
    html = _BLOCK.sub("\n", html)
    out = set()
    for raw in html.split("\n"):
        line = strip_tags(raw)
        if len(line) < 3 or _VOLATILE.search(line):
            continue
        out.add(line)
    return out


def stable_fingerprint(first_html: str, second_html: str) -> tuple[str, int]:
    common = sorted(text_lines(first_html) & text_lines(second_html))
    return hashlib.sha256("\n".join(common).encode("utf-8")).hexdigest(), len(common)


def watch(http: HttpClient, targets: list[dict[str, Any]], state: dict[str, Any],
          pause: float = 3.0) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """targets: [{id, name, url}]. Renvoie (nouvel_état, alertes)."""
    alerts: list[dict[str, Any]] = []
    new_state = dict(state)
    for t in targets:
        prev = state.get(t["id"], {})
        entry = dict(prev)
        entry.update({"name": t["name"], "url": t["url"], "last_checked": _now()})
        try:
            r1 = http.get(t["url"])
            time.sleep(pause)
            r2 = http.get(t["url"])
        except HttpError as exc:
            entry.update({"status": "erreur", "message": str(exc)})
            new_state[t["id"]] = entry
            continue
        if r1.status_code != 200 or r2.status_code != 200:
            entry.update({"status": "erreur", "message": f"HTTP {r1.status_code}/{r2.status_code}"})
            new_state[t["id"]] = entry
            continue
        h, n_lines = stable_fingerprint(r1.text, r2.text)
        entry.update({"status": "ok", "stable_lines": n_lines})
        entry.pop("message", None)
        comparable = prev.get("method") == METHOD and prev.get("hash")
        if comparable and prev["hash"] != h:
            entry["last_changed"] = _now()
            alerts.append({
                "type": "page_modifiee", "id": t["id"], "title": f"Page officielle modifiée : {t['name']}",
                "url": t["url"], "date": _now(),
                "message": "Le contenu stable de la page a changé depuis la semaine précédente — à revoir.",
            })
        entry.setdefault("first_seen", _now())
        entry["hash"] = h
        entry["method"] = METHOD
        new_state[t["id"]] = entry
    return new_state, alerts


def check_links(http: HttpClient, links: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Contrôle simple d'accessibilité des liens d'annuaire. Renvoie {id: {status, code, checked}}."""
    out: dict[str, dict[str, Any]] = {}
    for link in links:
        try:
            resp = http.get(link["url"])
            out[link["id"]] = {"status": "ok" if resp.status_code < 400 else "erreur",
                               "code": resp.status_code, "checked": _now()}
        except HttpError as exc:
            out[link["id"]] = {"status": "erreur", "code": None, "message": str(exc), "checked": _now()}
    return out
