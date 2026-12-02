"""Étape de contrôle : chaque référence est re-interrogée auprès d'une source faisant autorité.

Trois issues possibles pour chaque item :
  - "verified"  : existence et métadonnées confirmées -> publiable
  - "rejected"  : incohérence ou référence inexistante -> non publié, journalisé
  - "unchecked" : service de vérification indisponible -> non publié cette semaine
                  (nouvel item mis en attente ; item déjà publié conservé avec sa date de
                  dernière vérification inchangée)
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from .classify import is_retracted
from .http import HttpClient, HttpError
from .sources import clinicaltrials, crossref
from .sources.pubmed import PubMed, PubMedError
from .textutil import html_to_text, norm, similarity, token_coverage

log = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _surname(name: str | None) -> str:
    """'Martin-Dupont JP' -> 'martin dupont' (on retire les initiales finales)."""
    if not name:
        return ""
    parts = name.split()
    if len(parts) > 1 and parts[-1].isupper() and len(parts[-1]) <= 3:
        parts = parts[:-1]
    return norm(" ".join(parts))


def _year_of(s: str | None) -> int | None:
    if s and s[:4].isdigit():
        return int(s[:4])
    return None


class Outcome:
    def __init__(self) -> None:
        self.verified: list[dict[str, Any]] = []
        self.rejected: list[dict[str, Any]] = []
        self.unchecked: list[dict[str, Any]] = []
        self.warnings: list[dict[str, Any]] = []

    def reject(self, item: dict[str, Any], reason: str, details: dict[str, Any] | None = None) -> None:
        self.rejected.append({
            "id": item.get("id"), "title": item.get("title"), "source": item.get("source"),
            "url": item.get("url"), "reason": reason, "details": details or {}, "date": _now(),
        })


# --------------------------------------------------------------------------- #
# PubMed (+ Crossref pour le DOI)                                              #
# --------------------------------------------------------------------------- #
def compare_pubmed(item: dict[str, Any], summ: dict[str, Any], title_min: float) -> tuple[bool, dict[str, Any]]:
    checks: dict[str, Any] = {}
    sim = similarity(item.get("title"), summ.get("title"))
    checks["titre"] = {"ok": sim >= title_min, "similarite": round(sim, 3)}

    a1, s1 = _surname(item.get("first_author")), _surname((summ.get("authors") or [None])[0])
    if not a1 and not s1:
        checks["premier_auteur"] = {"ok": True, "note": "aucun auteur des deux côtés"}
    else:
        checks["premier_auteur"] = {"ok": bool(a1) and a1 == s1, "collecte": a1, "controle": s1}

    j_item = {norm(item.get("journal_ta")), norm(item.get("journal_iso")), norm(item.get("journal"))} - {""}
    j_summ = {norm(summ.get("source")), norm(summ.get("fulljournalname"))} - {""}
    checks["revue"] = {"ok": bool(j_item & j_summ), "collecte": sorted(j_item), "controle": sorted(j_summ)}

    years_summ = {y for y in (_year_of(summ.get("pubdate")), _year_of(summ.get("epubdate"))) if y}
    years_item = {y for y in (item.get("year"), _year_of(item.get("epub_date")), _year_of(item.get("print_date"))) if y}
    checks["annee"] = {"ok": bool(years_item & years_summ), "collecte": sorted(years_item), "controle": sorted(years_summ)}

    if item.get("doi") and summ.get("doi"):
        checks["doi_pubmed"] = {"ok": item["doi"].lower() == summ["doi"].lower()}
    ok = all(c["ok"] for c in checks.values())
    return ok, checks


def verify_pubmed(items: list[dict[str, Any]], pubmed: PubMed, http: HttpClient, mailto: str,
                  title_min: float, crossref_min: float, use_crossref: bool = True) -> Outcome:
    out = Outcome()
    if not items:
        return out
    try:
        summaries = pubmed.summary([it["pmid"] for it in items])
    except Exception as exc:  # service indisponible ou réponse illisible : rien n'est rejeté
        log.warning("Vérification PubMed impossible : %s", exc)
        out.unchecked.extend(items)
        return out

    crossref_down = False
    for it in items:
        summ = summaries.get(it["pmid"])
        if summ is None:
            out.reject(it, "PMID introuvable lors de la vérification (esummary)")
            continue
        ok, checks = compare_pubmed(it, summ, title_min)
        if not ok:
            out.reject(it, "Métadonnées incohérentes entre collecte et vérification", checks)
            continue

        # DOI : affiché uniquement s'il est confirmé par Crossref.
        # En re-vérification hebdomadaire (use_crossref=False), on conserve le résultat Crossref
        # antérieur, à condition que le DOI soit toujours celui indiqué par PubMed.
        if not use_crossref:
            it["doi_verified"] = bool(it.get("doi_verified")) and checks.get("doi_pubmed", {}).get("ok", False)
        else:
            it["doi_verified"] = False
        if it.get("doi") and use_crossref and not crossref_down:
            try:
                cr = crossref.lookup(http, it["doi"], mailto)
            except Exception as exc:  # service indisponible : DOI non affiché, PMID suffit
                crossref_down = True
                checks["doi_crossref"] = {"ok": None, "note": f"Crossref indisponible ({exc})"}
            else:
                if cr is None:
                    checks["doi_crossref"] = {"ok": False, "note": "DOI inconnu de Crossref — lien DOI masqué"}
                    out.warnings.append({"id": it["id"], "warning": "DOI non trouvé chez Crossref", "doi": it["doi"]})
                else:
                    csim = similarity(it.get("title"), cr.get("title"))
                    good = csim >= crossref_min
                    checks["doi_crossref"] = {"ok": good, "similarite": round(csim, 3)}
                    it["doi_verified"] = good
                    if not good:
                        out.warnings.append({"id": it["id"], "warning": "Titre Crossref discordant — lien DOI masqué",
                                             "doi": it["doi"], "similarite": round(csim, 3)})

        it["retracted"] = is_retracted(summ.get("pubtype") or []) or is_retracted(it.get("publication_types") or [])
        it["last_verified"] = _now()
        it["verification"] = {"status": "verified", "method": "NCBI esummary" + (" + Crossref" if it["doi_verified"] else ""),
                              "checks": checks}
        out.verified.append(it)
    return out


# --------------------------------------------------------------------------- #
# ClinicalTrials.gov                                                           #
# --------------------------------------------------------------------------- #
def verify_trials(items: list[dict[str, Any]], http: HttpClient, title_min: float) -> Outcome:
    out = Outcome()
    for it in items:
        try:
            study = clinicaltrials.get_study(http, it["nct_id"])
        except Exception as exc:
            log.warning("Vérification %s impossible : %s", it["nct_id"], exc)
            out.unchecked.append(it)
            continue
        if study is None:
            out.reject(it, "Identifiant NCT introuvable lors de la vérification")
            continue
        sim = similarity(it.get("title"), study.get("title"))
        if sim < title_min:
            out.reject(it, "Titre discordant entre collecte et vérification", {"similarite": round(sim, 3)})
            continue
        it["status"] = study.get("status")  # statut le plus récent
        it["last_verified"] = _now()
        it["verification"] = {"status": "verified", "method": "ClinicalTrials.gov API v2 (/studies/{nct})",
                              "checks": {"titre": {"ok": True, "similarite": round(sim, 3)}}}
        out.verified.append(it)
    return out


# --------------------------------------------------------------------------- #
# Flux institutionnels                                                         #
# --------------------------------------------------------------------------- #
def verify_feed_items(items: list[dict[str, Any]], http: HttpClient, coverage_min: float = 0.8) -> Outcome:
    out = Outcome()
    for it in items:
        try:
            resp = http.get(it["url"])
        except Exception as exc:
            out.unchecked.append(it)
            log.warning("Vérification URL impossible %s : %s", it["url"], exc)
            continue
        if resp.status_code in (404, 410):
            out.reject(it, f"Page source inexistante (HTTP {resp.status_code})")
            continue
        if resp.status_code != 200:
            out.unchecked.append(it)
            continue
        cov = token_coverage(it.get("title", ""), html_to_text(resp.text))
        if cov < coverage_min:
            out.reject(it, "Titre non retrouvé sur la page source", {"couverture_mots": round(cov, 2)})
            continue
        it["last_verified"] = _now()
        it["verification"] = {"status": "verified", "method": "Lecture de la page officielle",
                              "checks": {"titre_sur_page": {"ok": True, "couverture_mots": round(cov, 2)}}}
        out.verified.append(it)
    return out
