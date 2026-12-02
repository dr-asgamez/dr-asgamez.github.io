"""Surveillance de pages officielles (recommandations, congrès) et contrôle des liens.

Une empreinte SHA-256 du texte visible est conservée ; toute modification produit une
alerte « page officielle modifiée — à revoir ». La page n'est ni interprétée ni résumée.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from .http import HttpClient, HttpError
from .textutil import html_to_text


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def fingerprint(html: str) -> str:
    return hashlib.sha256(html_to_text(html).encode("utf-8")).hexdigest()


def watch(http: HttpClient, targets: list[dict[str, Any]], state: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """targets: [{id, name, url}]. Renvoie (nouvel_état, alertes)."""
    alerts: list[dict[str, Any]] = []
    new_state = dict(state)
    for t in targets:
        prev = state.get(t["id"], {})
        entry = dict(prev)
        entry.update({"name": t["name"], "url": t["url"], "last_checked": _now()})
        try:
            resp = http.get(t["url"])
        except HttpError as exc:
            entry.update({"status": "erreur", "message": str(exc)})
            new_state[t["id"]] = entry
            continue
        if resp.status_code != 200:
            entry.update({"status": "erreur", "message": f"HTTP {resp.status_code}"})
            new_state[t["id"]] = entry
            continue
        h = fingerprint(resp.text)
        entry["status"] = "ok"
        entry.pop("message", None)
        if prev.get("hash") and prev["hash"] != h:
            entry["last_changed"] = _now()
            alerts.append({
                "type": "page_modifiee", "id": t["id"], "title": f"Page officielle modifiée : {t['name']}",
                "url": t["url"], "date": _now(),
                "message": "Le contenu de la page a changé depuis la dernière vérification — à revoir manuellement.",
            })
        entry.setdefault("first_seen", _now())
        entry["hash"] = h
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
