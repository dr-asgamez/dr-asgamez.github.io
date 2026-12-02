"""Identifiants stables et dédoublonnage (PMID > DOI > NCT > URL > titre normalisé)."""
from __future__ import annotations

import hashlib
from typing import Any, Iterable

from .textutil import norm


def make_id(item: dict[str, Any]) -> str:
    if item.get("pmid"):
        return f"pmid:{item['pmid']}"
    if item.get("doi"):
        return f"doi:{item['doi'].lower()}"
    if item.get("nct_id"):
        return f"nct:{item['nct_id']}"
    if item.get("url"):
        return "url:" + hashlib.sha1(item["url"].encode()).hexdigest()[:16]
    return "title:" + hashlib.sha1(norm(item.get("title")).encode()).hexdigest()[:16]


def _keys(item: dict[str, Any]) -> list[str]:
    keys = [item["id"]]
    if item.get("doi"):
        keys.append("doi:" + item["doi"].lower())
    t = norm(item.get("title"))
    if len(t) > 30:  # titres courts trop ambigus pour servir de clé
        keys.append("t:" + t)
    return keys


_UNION_FIELDS = ("pathologies", "query_ids", "sources")


def merge(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Fusionne b dans a (a = item existant, prioritaire pour les champs déjà renseignés)."""
    for f in _UNION_FIELDS:
        merged = list(a.get(f) or [])
        for v in b.get(f) or []:
            if v not in merged:
                merged.append(v)
        a[f] = merged
    for k, v in b.items():
        if k not in a or a[k] in (None, "", []):
            a[k] = v
    return a


def dedupe(existing: Iterable[dict[str, Any]], new: Iterable[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Renvoie (tous_les_items, nouveaux_items_réels)."""
    index: dict[str, dict[str, Any]] = {}
    ordered: list[dict[str, Any]] = []
    for it in existing:
        ordered.append(it)
        for k in _keys(it):
            index.setdefault(k, it)
    fresh: list[dict[str, Any]] = []
    for it in new:
        it.setdefault("id", make_id(it))
        hit = next((index[k] for k in _keys(it) if k in index), None)
        if hit is not None:
            merge(hit, it)
            continue
        ordered.append(it)
        fresh.append(it)
        for k in _keys(it):
            index.setdefault(k, it)
    return ordered, fresh
