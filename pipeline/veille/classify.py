"""Classification déterministe (sans LLM) du type de preuve.

Source : champ « Publication Type » de PubMed (attribué par la NLM), et termes MeSH
(Humans / Animals) pour repérer les travaux précliniques. Aucun type n'est deviné :
en l'absence de signal, l'item est étiqueté « non précisé ».
"""
from __future__ import annotations

from typing import Any

# Étiquettes affichées (ordre = priorité décroissante)
EVIDENCE_LABELS: dict[str, str] = {
    "guideline": "Recommandation officielle",
    "meta": "Méta-analyse / revue systématique",
    "rct": "RCT",
    "trial": "Essai clinique (non randomisé ou randomisation non précisée)",
    "observational": "Observationnel",
    "preclinical": "Hypothèse physiopathologique / préclinique",
    "expert": "Éditorial / lettre / revue narrative (avis d'expert)",
    "communique": "Communiqué / AMM",
    "registry": "Essai enregistré (ClinicalTrials.gov)",
    "unspecified": "Type non précisé",
}

_GUIDELINE = {"Practice Guideline", "Guideline", "Consensus Development Conference",
              "Consensus Development Conference, NIH"}
_META = {"Meta-Analysis", "Systematic Review", "Network Meta-Analysis"}
_RCT = {"Randomized Controlled Trial", "Equivalence Trial", "Pragmatic Clinical Trial"}
_TRIAL = {"Clinical Trial", "Clinical Trial, Phase I", "Clinical Trial, Phase II",
          "Clinical Trial, Phase III", "Clinical Trial, Phase IV", "Controlled Clinical Trial",
          "Adaptive Clinical Trial"}
_OBS = {"Observational Study", "Case Reports", "Twin Study", "Validation Study"}
_EXPERT = {"Editorial", "Comment", "Letter", "Review", "Expert Opinion"}  # "Review" seul = revue narrative
_RETRACTED = {"Retracted Publication", "Retraction of Publication"}


def classify_pubmed(item: dict[str, Any]) -> str:
    pts = set(item.get("publication_types") or [])
    mesh = set(item.get("mesh") or [])
    if pts & _GUIDELINE:
        return "guideline"
    if pts & _META:
        return "meta"
    if pts & _RCT:
        return "rct"
    if pts & _TRIAL:
        return "trial"
    if pts & _OBS:
        return "observational"
    if "Animals" in mesh and "Humans" not in mesh:
        return "preclinical"
    if pts & _EXPERT:
        return "expert"
    return "unspecified"


def is_retracted(publication_types: list[str]) -> bool:
    return bool(set(publication_types or []) & _RETRACTED)


def evidence_label(code: str) -> str:
    return EVIDENCE_LABELS.get(code, EVIDENCE_LABELS["unspecified"])
