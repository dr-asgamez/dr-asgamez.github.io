"""« Résumé de la semaine » : 10 à 15 lignes, construites uniquement à partir d'items vérifiés.

Mode structuré (par défaut, sans LLM) : sélection déterministe et phrases gabarits.
Mode rédigé (si clé LLM) : chaque ligne doit citer [id] d'items vérifiés et passer le
contrôle d'ancrage ; à défaut, retour automatique au mode structuré.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .classify import evidence_label
from .http import HttpClient
from .summarize import API_URL, check_grounded

log = logging.getLogger(__name__)

PRIORITY = {"guideline": 0, "meta": 1, "rct": 2, "trial": 3, "observational": 4}


def _line(text: str, ids: list[str], kind: str) -> dict[str, Any]:
    return {"text": text, "item_ids": ids, "kind": kind}


def build_structured(new_items: list[dict[str, Any]], alerts: list[dict[str, Any]],
                     congresses: list[dict[str, Any]], major_journals: list[str],
                     max_lines: int, today: date, pathology_label) -> list[dict[str, Any]]:
    pubs = [i for i in new_items if i.get("source") == "pubmed"]
    trials = [i for i in new_items if i.get("source") == "clinicaltrials"]
    inst = [i for i in new_items if i.get("source") == "feed"]
    counts = {k: sum(1 for i in pubs if i.get("evidence") == k) for k in ("guideline", "meta", "rct")}
    lines = [_line(
        f"{len(pubs)} nouvelle(s) publication(s) vérifiée(s) — dont {counts['rct']} RCT, "
        f"{counts['meta']} méta-analyse(s)/revue(s) systématique(s), {counts['guideline']} recommandation(s) ; "
        f"{len(trials)} essai(s) enregistré(s) nouveau(x) ou mis à jour ; {len(inst)} actualité(s) institutionnelle(s).",
        [], "stats")]

    for a in alerts[:3]:
        lines.append(_line(a["title"], [a["id"]] if a.get("id") else [], "alerte"))

    inst_reco = [i for i in inst if i.get("category") in ("recommandation", "autorisation")]
    for i in inst_reco[:3]:
        lines.append(_line(f"{i.get('org', '')} — {i['title']}", [i["id"]], i.get("category", "actualite")))

    major = {j.lower() for j in major_journals}
    def eligible(i: dict[str, Any]) -> bool:
        # Fait marquant = haut niveau de preuve, ou étude observationnelle d'une revue majeure ;
        # les cas cliniques isolés sont exclus du résumé (ils restent dans les listes).
        ev = i.get("evidence")
        if ev not in PRIORITY or "Case Reports" in (i.get("publication_types") or []):
            return False
        if ev == "observational":
            return (i.get("journal_ta") or "").lower() in major
        return True

    ranked = sorted(
        (i for i in pubs if eligible(i)),
        key=lambda i: (PRIORITY[i["evidence"]],
                       0 if (i.get("journal_ta") or "").lower() in major else 1,
                       i.get("pub_date") or ""),
    )
    # Complément : articles des revues majeures pas encore typés par la NLM (indexation récente),
    # hors cas cliniques et travaux précliniques — leur étiquette de preuve reste celle de la source.
    chosen = {i["id"] for i in ranked}
    fallback = sorted(
        (i for i in pubs if i["id"] not in chosen
         and (i.get("journal_ta") or "").lower() in major
         and i.get("evidence") not in ("preclinical",)
         and "Case Reports" not in (i.get("publication_types") or [])),
        key=lambda i: i.get("pub_date") or "", reverse=True,
    )
    budget = max_lines - len(lines) - 2
    for i in (ranked + fallback)[:max(budget, 0)]:
        themes = ", ".join(pathology_label(p) for p in i.get("pathologies", [])[:2])
        lines.append(_line(
            f"[{evidence_label(i['evidence'])}] {i.get('journal_ta') or i.get('journal')} — {i['title']}"
            + (f" ({themes})" if themes else ""),
            [i["id"]], "publication"))

    horizon = today + timedelta(days=60)
    for c in congresses:
        try:
            start = date.fromisoformat(c["start"])
        except (TypeError, ValueError, KeyError):
            continue
        if today <= start <= horizon and len(lines) < max_lines:
            when = c["start"] + (f" → {c['end']}" if c.get("end") else "")
            flag = "" if c.get("confirmed") else " (dates à confirmer)"
            lines.append(_line(f"Congrès à venir : {c['name']}, {c.get('city', '')}, {when}{flag}", [], "congres"))
    return lines[:max_lines]


def build_llm(new_items: list[dict[str, Any]], structured: list[dict[str, Any]], http: HttpClient,
              api_key: str, model: str, max_lines: int) -> list[dict[str, Any]] | None:
    by_id = {i["id"]: i for i in new_items}
    candidate_ids = [iid for l in structured for iid in l["item_ids"] if iid in by_id]
    if len(candidate_ids) < 3:
        return None
    corpus = []
    for iid in candidate_ids:
        i = by_id[iid]
        corpus.append(f"[{iid}] {i['title']}\n{(i.get('abstract') or i.get('summary_text') or '')[:1500]}")
    prompt = (
        "Rédige en français une synthèse de 8 à 13 lignes pour un pneumologue, une ligne par fait marquant. "
        "Chaque ligne DOIT se terminer par l'identifiant entre crochets de l'item qu'elle résume, ex. [pmid:123]. "
        "N'utilise QUE les informations des items fournis ; aucun chiffre, sigle ou fait extérieur.\n\n"
        + "\n\n".join(corpus)
    )
    try:
        resp = http.post(API_URL, headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
                         json={"model": model, "max_tokens": 1200, "temperature": 0,
                               "messages": [{"role": "user", "content": prompt}]})
        text = "".join(b.get("text", "") for b in resp.json().get("content", []) if b.get("type") == "text")
    except Exception as exc:
        log.warning("Synthèse LLM impossible : %s", exc)
        return None
    lines = []
    for raw in text.splitlines():
        raw = raw.strip(" -•\t")
        ids = re.findall(r"\[((?:pmid|doi|nct|url|title):[^\]]+)\]", raw)
        if not raw or not ids or any(i not in by_id for i in ids):
            continue
        body = re.sub(r"\s*\[[^\]]+\]", "", raw).strip()
        source = "\n".join(f"{by_id[i]['title']}\n{by_id[i].get('abstract') or by_id[i].get('summary_text') or ''}" for i in ids)
        ok, _ = check_grounded(body, source)
        if ok:
            lines.append(_line(body, ids, "synthese"))
    if len(lines) < 3:
        return None
    return ([l for l in structured if l["kind"] == "stats"] + lines)[:max_lines]


def build_digest(week: str, new_items, alerts, congresses, cfg, today: date, http: HttpClient | None,
                 pathology_label) -> dict[str, Any]:
    dcfg = cfg.settings["digest"]
    structured = build_structured(new_items, alerts, congresses, dcfg["major_journals"],
                                  dcfg["max_lines"], today, pathology_label)
    mode, lines = "structure", structured
    key = cfg.secrets.get("ANTHROPIC_API_KEY")
    if key and http is not None:
        llm_lines = build_llm(new_items, structured, http, key, cfg.settings["llm"]["model"], dcfg["max_lines"])
        if llm_lines:
            mode, lines = "redige", llm_lines
    return {
        "week": week,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "mode": mode,
        "lines": lines,
    }
