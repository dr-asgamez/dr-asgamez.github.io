"""Résumés par LLM (optionnels), strictement limités au texte source.

Activés uniquement si ANTHROPIC_API_KEY est défini. Chaque résumé passe un contrôle
automatique d'ancrage : tout nombre, sigle ou identifiant présent dans le résumé doit
figurer dans le texte source. Sinon le résumé est rejeté et seul l'abstract est affiché.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from .http import HttpClient

log = logging.getLogger(__name__)

API_URL = "https://api.anthropic.com/v1/messages"
REFUSAL = "RÉSUMÉ IMPOSSIBLE"

SYSTEM_PROMPT = (
    "Tu rédiges des résumés scientifiques en français pour un pneumologue spécialiste. "
    "Règles absolues : (1) utiliser EXCLUSIVEMENT les informations du titre et de l'abstract fournis ; "
    "(2) n'ajouter aucune connaissance externe, aucune interprétation, aucun contexte, aucune référence ; "
    "(3) reproduire les chiffres, intervalles de confiance, p, HR/OR/RR et noms d'essais exactement tels "
    "qu'écrits dans l'abstract ; (4) 3 à 5 phrases, style dense, sans vulgarisation ; "
    "(5) mentionner les limites seulement si l'abstract les énonce. "
    f"Si l'abstract est absent ou insuffisant, répondre exactement : {REFUSAL}"
)

# Sigles français admis même s'ils n'apparaissent pas tels quels dans un abstract en anglais.
FRENCH_ACRONYMS = {
    "BPCO", "PID", "FPI", "FPP", "HTAP", "HTP", "SAOS", "SAHOS", "VEMS", "CVF", "CPT", "PPC", "VNI",
    "EFR", "TVP", "EP", "ECR", "IC", "RR", "HR", "OR", "IMC", "ANCA", "TDM", "DLCO", "TLCO", "CO",
    "IRC", "DCP", "LAM", "PHS", "ATU", "AMM", "VIH", "VRS", "IAH", "IDR", "BAL", "LBA", "CSI", "BDCA",
    "BDLA", "LABA", "LAMA", "ICS", "ECG",
}

_NUM = re.compile(r"\d+(?:[.,]\d+)?")
_ACRO = re.compile(r"\b[A-Z][A-Z0-9\-]{2,}\b")
_IDS = re.compile(r"(?i)\b(?:pmid|doi)\b|10\.\d{4,9}/\S+")


def _numbers(text: str) -> set[str]:
    out = set()
    for n in _NUM.findall(text):
        n = n.replace(",", ".")
        out.add(n)
        out.add(n.rstrip("0").rstrip(".") if "." in n else n)
    return out


def check_grounded(summary: str, source: str) -> tuple[bool, list[str]]:
    """Vérifie que le résumé n'introduit aucun nombre, sigle ou identifiant absent de la source."""
    problems: list[str] = []
    src_nums = _numbers(source)
    # Variante sans séparateurs de milliers (« 1,234 » / « 1 234 » -> « 1234 »)
    src_compact = _numbers(re.sub(r"(?<=\d)[ ,  ](?=\d{3}\b)", "", source))
    for n in _numbers(summary):
        if n not in src_nums and n not in src_compact:
            problems.append(f"nombre absent de la source : {n}")
    for a in set(_ACRO.findall(summary)):
        if a not in source and a not in FRENCH_ACRONYMS:
            problems.append(f"sigle absent de la source : {a}")
    if _IDS.search(summary) and not _IDS.search(source):
        problems.append("identifiant bibliographique introduit")
    return (not problems), problems


def _call(http: HttpClient, api_key: str, model: str, max_tokens: int, user: str) -> str:
    resp = http.post(
        API_URL,
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": model, "max_tokens": max_tokens, "temperature": 0,
              "system": SYSTEM_PROMPT, "messages": [{"role": "user", "content": user}]},
    )
    if resp.status_code != 200:
        raise RuntimeError(f"API LLM HTTP {resp.status_code} : {resp.text[:200]}")
    blocks = resp.json().get("content", [])
    return "".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()


def summarize_items(items: list[dict[str, Any]], http: HttpClient, api_key: str, model: str,
                    max_items: int, max_tokens: int) -> list[dict[str, Any]]:
    """Ajoute item['summary'] quand le contrôle d'ancrage est satisfait. Renvoie les rejets."""
    rejected: list[dict[str, Any]] = []
    done = 0
    for it in items:
        if done >= max_items:
            break
        if it.get("summary") or not it.get("abstract"):
            continue
        source = f"{it.get('title', '')}\n{it['abstract']}"
        try:
            text = _call(http, api_key, model, max_tokens, f"Titre : {it.get('title')}\n\nAbstract :\n{it['abstract']}")
        except Exception as exc:
            log.warning("Résumé LLM impossible pour %s : %s", it.get("id"), exc)
            rejected.append({"id": it.get("id"), "reason": f"appel LLM en échec : {exc}"})
            continue
        done += 1
        if not text or REFUSAL in text:
            continue
        ok, problems = check_grounded(text, source)
        if not ok:
            rejected.append({"id": it.get("id"), "title": it.get("title"),
                             "reason": "résumé rejeté par le contrôle d'ancrage", "details": problems})
            continue
        it["summary"] = {
            "text": text, "model": model, "basis": "abstract",
            "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        }
    return rejected
