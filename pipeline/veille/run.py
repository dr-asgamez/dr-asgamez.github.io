"""Orchestrateur du pipeline hebdomadaire.

    python -m veille.run              # exécution complète (manuelle)
    python -m veille.run --scheduled  # exécution planifiée (écrit le fichier témoin du jour)
    python -m veille.run --offline    # sans réseau : exporte seulement la configuration pour le site

Étapes : collecte -> dédoublonnage -> classification -> vérification -> (résumés LLM)
-> surveillance des pages officielles -> résumé de la semaine -> écriture des données.
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from . import __version__
from .classify import classify_pubmed, evidence_label
from .config import DATA_DIR, LOGS_DIR, Config, load_config
from .dedupe import dedupe, make_id
from .digest import build_digest
from .guard import marker_path
from .http import HttpClient
from .pagewatch import check_links, watch
from .sources import clinicaltrials
from .sources.feeds import fetch_feed
from .sources.pubmed import PubMed, build_query
from .store import append_jsonl, read_json, tail_jsonl, write_json
from .summarize import summarize_items
from .textutil import contains_keyword
from .verify import Outcome, verify_feed_items, verify_pubmed, verify_trials

log = logging.getLogger("veille")

STATE_DIR = DATA_DIR / "state"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso_week(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


class SourceStatus:
    """Statut de chaque source, avec conservation de la dernière réussite."""

    def __init__(self, previous: dict[str, Any]):
        self.data = {k: dict(v) for k, v in (previous or {}).items()}
        self.touched: set[str] = set()

    def ok(self, sid: str, name: str, count: int, note: str = "") -> None:
        e = self.data.setdefault(sid, {})
        e.update({"name": name, "status": "ok", "count": count, "last_success": _utcnow().isoformat(),
                  "last_attempt": _utcnow().isoformat(), "message": note})
        self.touched.add(sid)

    def error(self, sid: str, name: str, message: str, count: int = 0) -> None:
        e = self.data.setdefault(sid, {})
        e.update({"name": name, "status": "erreur", "count": count, "last_attempt": _utcnow().isoformat(),
                  "message": message[:500]})
        self.touched.add(sid)

    def partial(self, sid: str, name: str, count: int, message: str) -> None:
        e = self.data.setdefault(sid, {})
        e.update({"name": name, "status": "partiel", "count": count, "last_attempt": _utcnow().isoformat(),
                  "last_success": _utcnow().isoformat(), "message": message[:500]})
        self.touched.add(sid)

    def disabled(self, sid: str, name: str, message: str) -> None:
        self.data[sid] = {"name": name, "status": "desactive", "message": message}
        self.touched.add(sid)


# --------------------------------------------------------------------------- #
# Exports de configuration pour le site                                        #
# --------------------------------------------------------------------------- #
def export_config(cfg: Config, link_status: dict[str, Any], watch_state: dict[str, Any]) -> list[dict[str, Any]]:
    langs = cfg.settings["collection"]["languages"]
    patho = {}
    queries = []
    for slug, p in cfg.pathologies.items():
        effective = build_query(p["pubmed"], cfg.journals_for(p.get("journal_sets", [])), langs)
        patho[slug] = {"label": p["label"], "group": p["group"], "journal_sets": p.get("journal_sets", []),
                       "trials": p.get("trials", []), "pubmed": p["pubmed"]}
        queries.append({"pathology": slug, "label": p["label"], "query": effective})
    write_json(DATA_DIR / "pathologies.json", patho)
    write_json(DATA_DIR / "queries.json", {"window_days": cfg.settings["collection"]["window_days"],
                                           "date_field": "Entrez date [edat]", "queries": queries})

    g = cfg.guidelines
    guidelines = []
    for e in g.get("guidelines", []) or []:
        e = dict(e)
        e["pathology_label"] = cfg.pathology_label(e.get("pathology", ""))
        e["link"] = link_status.get(f"guideline:{e['id']}")
        if e.get("watch_url"):
            e["watch"] = watch_state.get(f"guideline:{e['id']}")
        guidelines.append(e)
    write_json(DATA_DIR / "guidelines.json", {
        "guidelines": guidelines,
        "divergences": g.get("divergences") or [],
        "to_complete": [dict(t, pathology_label=cfg.pathology_label(t.get("pathology", ""))) for t in g.get("to_complete", []) or []],
    })

    congresses = []
    for c in cfg.congresses.get("congresses", []) or []:
        c = dict(c)
        c["link"] = link_status.get(f"congress:{c['id']}")
        congresses.append(c)
    write_json(DATA_DIR / "congresses.json", {"congresses": congresses,
                                              "to_complete": cfg.congresses.get("to_complete", []) or []})

    soc = cfg.societies
    feeds_by_id = {f["id"]: f for f in cfg.sources.get("feeds", [])}
    write_json(DATA_DIR / "societies.json", {
        "societies": [dict(s, link=link_status.get(f"society:{s['id']}"),
                           feed_names=[feeds_by_id[f]["name"] for f in s.get("feeds", []) if f in feeds_by_id])
                      for s in soc.get("societies", []) or []],
        "rare_networks": [dict(s, link=link_status.get(f"society:{s['id']}")) for s in soc.get("rare_networks", []) or []],
        "to_complete": soc.get("to_complete", []) or [],
    })
    write_json(DATA_DIR / "sources_config.json", {
        "feeds": cfg.sources.get("feeds", []), "page_watch": cfg.sources.get("page_watch", []),
        "clinicaltrials": cfg.sources.get("clinicaltrials", {}), "journals": cfg.journals,
    })
    return congresses


# --------------------------------------------------------------------------- #
# Collecte                                                                     #
# --------------------------------------------------------------------------- #
def collect_pubmed(cfg: Config, pubmed: PubMed, since: date, until: date, st: SourceStatus, today: date) -> list[dict]:
    langs = cfg.settings["collection"]["languages"]
    retmax = cfg.settings["collection"]["max_items_per_query"]
    pmid_paths: dict[str, list[str]] = {}
    errors = []
    for slug, p in cfg.pathologies.items():
        q = build_query(p["pubmed"], cfg.journals_for(p.get("journal_sets", [])), langs)
        try:
            for pmid in pubmed.search(q, since, until, retmax):
                pmid_paths.setdefault(pmid, [])
                if slug not in pmid_paths[pmid]:
                    pmid_paths[pmid].append(slug)
        except Exception as exc:
            errors.append(f"{slug}: {exc}")
            log.warning("Requête PubMed %s en échec : %s", slug, exc)
    items: list[dict] = []
    if pmid_paths:
        try:
            records = pubmed.fetch(list(pmid_paths))
        except Exception as exc:
            st.error("pubmed", "PubMed", f"efetch : {exc}")
            return []
        for r in records:
            if not r["pmid"] or not r["title"]:
                continue
            paths = pmid_paths.get(r["pmid"], [])
            r.update({
                "source": "pubmed", "source_name": "PubMed",
                "url": f"https://pubmed.ncbi.nlm.nih.gov/{r['pmid']}/",
                "pathologies": paths, "query_ids": paths,
                "rare": any(cfg.pathologies[s]["group"] == "rare" for s in paths),
                "evidence": classify_pubmed(r), "evidence_level": "non précisé",
                "first_seen": today.isoformat(),
            })
            items.append(r)
    n_queries = len(cfg.pathologies)
    if errors and len(errors) == n_queries:
        st.error("pubmed", "PubMed", "; ".join(errors))
    elif errors:
        st.partial("pubmed", "PubMed", len(items), f"{len(errors)} requête(s) en échec : " + "; ".join(errors))
    else:
        st.ok("pubmed", "PubMed", len(items))
    return items


def collect_trials(cfg: Config, http: HttpClient, since: date, st: SourceStatus, today: date) -> list[dict]:
    ct = cfg.sources.get("clinicaltrials", {})
    if not ct.get("enabled", True):
        st.disabled("clinicaltrials", "ClinicalTrials.gov", "désactivé dans sources.yaml")
        return []
    items, errors, n = [], [], 0
    for slug, p in cfg.pathologies.items():
        for cond in p.get("trials", []) or []:
            n += 1
            try:
                studies = clinicaltrials.search(http, cond, ct.get("statuses", []), since,
                                                ct.get("max_per_condition", 25), ct.get("location", ""))
            except Exception as exc:
                errors.append(f"{cond}: {exc}")
                continue
            for s in studies:
                s.update({
                    "source": "clinicaltrials", "source_name": "ClinicalTrials.gov",
                    "url": f"https://clinicaltrials.gov/study/{s['nct_id']}",
                    "pub_date": s.get("last_update"), "year": int(s["last_update"][:4]) if s.get("last_update") else None,
                    "pathologies": [slug], "query_ids": [f"ct:{cond}"],
                    "rare": p["group"] == "rare", "evidence": "registry", "evidence_level": "non applicable",
                    "first_seen": today.isoformat(),
                })
                items.append(s)
    if errors and len(errors) == n:
        st.error("clinicaltrials", "ClinicalTrials.gov", "; ".join(errors))
    elif errors:
        st.partial("clinicaltrials", "ClinicalTrials.gov", len(items), "; ".join(errors))
    else:
        st.ok("clinicaltrials", "ClinicalTrials.gov", len(items))
    return items


def collect_feeds(cfg: Config, http: HttpClient, since: date, st: SourceStatus, today: date) -> list[dict]:
    resp_kw = cfg.sources.get("respiratory_keywords", [])
    items = []
    for f in cfg.sources.get("feeds", []) or []:
        sid = f"feed:{f['id']}"
        if f.get("enabled") is False:
            st.disabled(sid, f["name"], "désactivé dans sources.yaml")
            continue
        try:
            entries = fetch_feed(http, f["url"], since)
        except Exception as exc:
            st.error(sid, f["name"], str(exc))
            continue
        kept = 0
        for e in entries:
            text = f"{e['title']} {e.get('summary_text') or ''}"
            paths = [slug for slug, p in cfg.pathologies.items() if contains_keyword(text, p.get("keywords", []))]
            if f.get("filter_keywords") and not paths and not contains_keyword(text, resp_kw):
                continue
            e.update({
                "source": "feed", "source_name": f["name"], "org": f.get("org"), "feed_id": f["id"],
                "category": f.get("category", "actualite"), "evidence": f.get("evidence", "communique"),
                "evidence_level": "non précisé", "pathologies": paths, "query_ids": [sid],
                "rare": any(cfg.pathologies[s]["group"] == "rare" for s in paths),
                "alert": f.get("category") == "alerte", "first_seen": today.isoformat(),
                "year": int(e["pub_date"][:4]) if e.get("pub_date") else None,
            })
            items.append(e)
            kept += 1
        st.ok(sid, f["name"], kept, f"{len(entries)} entrée(s) dans la fenêtre, {kept} retenue(s)")
    return items


# --------------------------------------------------------------------------- #
# Vérification                                                                 #
# --------------------------------------------------------------------------- #
def run_verification(items: list[dict], cfg: Config, pubmed: PubMed, http: HttpClient,
                     st: SourceStatus, use_crossref: bool) -> Outcome:
    vcfg = cfg.settings["verification"]
    total = Outcome()
    groups = {
        "pubmed": [i for i in items if i.get("source") == "pubmed"],
        "clinicaltrials": [i for i in items if i.get("source") == "clinicaltrials"],
        "feed": [i for i in items if i.get("source") == "feed"],
    }
    parts = [
        verify_pubmed(groups["pubmed"], pubmed, http, cfg.contact_email, vcfg["title_similarity_min"],
                      vcfg["crossref_title_similarity_min"], use_crossref),
        verify_trials(groups["clinicaltrials"], http, vcfg["title_similarity_min"]),
        verify_feed_items(groups["feed"], http),
    ]
    for p in parts:
        total.verified += p.verified
        total.rejected += p.rejected
        total.unchecked += p.unchecked
        total.warnings += p.warnings
    return total


def public_item(it: dict[str, Any]) -> dict[str, Any]:
    """Champs conservés dans les données publiées."""
    it = dict(it)
    it["evidence_label"] = evidence_label(it.get("evidence", "unspecified"))
    if not it.get("doi_verified"):
        it["doi_display"] = None
    else:
        it["doi_display"] = it.get("doi")
    return it


# --------------------------------------------------------------------------- #
# Programme principal                                                          #
# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Pipeline de veille pneumologie")
    ap.add_argument("--offline", action="store_true", help="aucun accès réseau : exporte la configuration")
    ap.add_argument("--scheduled", action="store_true", help="exécution planifiée (écrit le fichier témoin)")
    ap.add_argument("--no-crossref", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    cfg = load_config()
    tz = ZoneInfo(cfg.tz)
    started = _utcnow()
    today = started.astimezone(tz).date()
    week = iso_week(today)

    status_prev = read_json(DATA_DIR / "status.json", {})
    st = SourceStatus(status_prev.get("sources", {}))
    items_doc = read_json(DATA_DIR / "items.json", {"items": []})
    existing: list[dict] = items_doc.get("items", [])
    watch_state = read_json(STATE_DIR / "pagewatch.json", {})
    link_status = read_json(STATE_DIR / "links.json", {})

    if args.offline:
        congresses = export_config(cfg, link_status, watch_state)
        for name, default in (("items.json", {"generated_at": None, "items": []}),
                              ("digest.json", {"week": None, "lines": [], "mode": None}),
                              ("alerts.json", {"alerts": []}),
                              ("archives/index.json", {"weeks": []}),
                              ("rejected_recent.json", {"rejected": []}),
                              ("runs_recent.json", {"runs": []})):
            path = DATA_DIR / name
            if not path.exists():
                write_json(path, default)
        if not (DATA_DIR / "status.json").exists():
            write_json(DATA_DIR / "status.json", {"last_run": None, "sources": {},
                                                  "llm": "désactivé (aucune clé ANTHROPIC_API_KEY)",
                                                  "version": __version__})
        log.info("Mode hors ligne : configuration exportée.")
        return 0

    api_key = cfg.secrets.get("NCBI_API_KEY")
    http = HttpClient(
        user_agent=f"veille-pneumo/{__version__}" + (f" (mailto:{cfg.contact_email})" if cfg.contact_email else ""),
        min_interval={"eutils.ncbi.nlm.nih.gov": 0.12 if api_key else 0.4, "api.crossref.org": 0.2,
                      "clinicaltrials.gov": 0.3, "api.anthropic.com": 0.5},
    )
    pubmed = PubMed(http, email=cfg.contact_email, api_key=api_key)
    window = cfg.settings["collection"]["window_days"]
    since = today - timedelta(days=window)

    # 1. Collecte ------------------------------------------------------------
    collected: list[dict] = []
    if cfg.sources.get("pubmed", {}).get("enabled", True):
        collected += collect_pubmed(cfg, pubmed, since, today, st, today)
    collected += collect_trials(cfg, http, since, st, today)
    collected += collect_feeds(cfg, http, since, st, today)
    pending = read_json(STATE_DIR / "pending.json", {"items": []}).get("items", [])
    collected += pending
    for it in collected:
        it["id"] = make_id(it)

    # 2. Dédoublonnage -------------------------------------------------------
    existing_ids = {i["id"] for i in existing}
    _, fresh = dedupe([dict(i) for i in existing], collected)
    fresh = [i for i in fresh if i["id"] not in existing_ids]

    # 3. Vérification des nouveaux items --------------------------------------
    out_new = run_verification(fresh, cfg, pubmed, http, st, not args.no_crossref)

    # 4. Re-vérification des items déjà publiés (récents) ---------------------
    cutoff = (today - timedelta(weeks=cfg.settings["verification"]["reverify_weeks"])).isoformat()
    to_recheck = [i for i in existing if (i.get("first_seen") or "") >= cutoff]
    # (Crossref n'est pas réinterrogé : le résultat DOI antérieur est conservé s'il reste cohérent avec PubMed.)
    out_old = run_verification([dict(i) for i in to_recheck], cfg, pubmed, http, st, False)
    refreshed = {i["id"]: i for i in out_old.verified}
    removed = {r["id"] for r in out_old.rejected}

    # Statut de la vérification
    if fresh or to_recheck:
        n_unchecked = len(out_new.unchecked) + len(out_old.unchecked)
        if n_unchecked:
            st.partial("verification", "Vérification des références", len(out_new.verified),
                       f"{n_unchecked} item(s) non vérifiable(s) (service indisponible) — non publiés / date inchangée")
        else:
            st.ok("verification", "Vérification des références", len(out_new.verified))

    # 5. Résumés LLM (optionnels) --------------------------------------------
    llm_key = cfg.secrets.get("ANTHROPIC_API_KEY")
    llm_rejects: list[dict] = []
    if llm_key:
        lc = cfg.settings["llm"]
        llm_rejects = summarize_items(out_new.verified, http, llm_key, lc["model"], lc["max_items_per_run"], lc["max_tokens"])
        llm_state = f"activé ({lc['model']})"
    else:
        llm_state = "désactivé (aucune clé ANTHROPIC_API_KEY) — abstracts d'origine affichés"

    # 6. Assemblage des items publiés ----------------------------------------
    retention_cut = (today - timedelta(weeks=cfg.settings["collection"]["retention_weeks"])).isoformat()
    final: list[dict] = []
    for it in existing:
        if it["id"] in removed:
            continue
        it = refreshed.get(it["id"], it)
        if (it.get("first_seen") or "") >= retention_cut:
            final.append(it)
    new_public = [public_item(i) for i in out_new.verified]
    final = [public_item(i) for i in final] + new_public
    final.sort(key=lambda i: (i.get("first_seen") or "", i.get("pub_date") or ""), reverse=True)

    # 7. Surveillance des pages officielles + liens ---------------------------
    targets = [dict(t) for t in cfg.sources.get("page_watch", []) or []]
    for g in cfg.guidelines.get("guidelines", []) or []:
        if g.get("watch_url"):
            targets.append({"id": f"guideline:{g['id']}", "name": f"{g['org']} {g.get('year', '')} — {g['title']}",
                            "url": g["watch_url"]})
    watch_state, page_alerts = watch(http, targets, watch_state)
    n_watch_err = sum(1 for t in targets if watch_state.get(t["id"], {}).get("status") == "erreur")
    if n_watch_err:
        st.partial("page_watch", "Surveillance des pages officielles", len(targets) - n_watch_err,
                   f"{n_watch_err} page(s) inaccessible(s)")
    else:
        st.ok("page_watch", "Surveillance des pages officielles", len(targets))

    links = []
    for g in cfg.guidelines.get("guidelines", []) or []:
        links.append({"id": f"guideline:{g['id']}", "url": g["url"]})
    for c in cfg.congresses.get("congresses", []) or []:
        links.append({"id": f"congress:{c['id']}", "url": c["url"]})
    for s in (cfg.societies.get("societies", []) or []) + (cfg.societies.get("rare_networks", []) or []):
        links.append({"id": f"society:{s['id']}", "url": s["url"]})
    link_status = check_links(http, links)

    # 8. Alertes -------------------------------------------------------------
    prev_alerts = read_json(DATA_DIR / "alerts.json", {"alerts": []}).get("alerts", [])
    alert_cut = (started - timedelta(days=cfg.settings["alerts"]["days_visible"])).isoformat()
    new_alerts = page_alerts + [
        {"type": "securite", "id": i["id"], "title": f"{i.get('org', '')} — {i['title']}", "url": i["url"],
         "date": i.get("pub_date") or today.isoformat(), "message": i.get("source_name")}
        for i in new_public if i.get("alert")
    ] + [
        {"type": "recommandation", "id": i["id"], "title": f"Nouvelle recommandation : {i['title']}",
         "url": i["url"], "date": i.get("pub_date") or today.isoformat(), "message": i.get("journal_ta") or i.get("source_name")}
        for i in new_public if i.get("evidence") == "guideline" and i.get("source") == "pubmed"
        and (i.get("journal_ta") or "") in cfg.settings["digest"]["major_journals"]
    ]
    seen = set()
    alerts = []
    for a in new_alerts + prev_alerts:
        key = (a.get("type"), a.get("id"), a.get("date"))
        if key in seen or (a.get("date") or "") < alert_cut[:10]:
            continue
        seen.add(key)
        alerts.append(a)

    # 9. Archives + résumé de la semaine --------------------------------------
    congresses = export_config(cfg, link_status, watch_state)
    arch_path = DATA_DIR / "archives" / f"{week}.json"
    archive = read_json(arch_path, {"week": week, "item_ids": [], "runs": []})
    for i in new_public:
        if i["id"] not in archive["item_ids"]:
            archive["item_ids"].append(i["id"])
    by_id = {i["id"]: i for i in final}
    week_items = [by_id[i] for i in archive["item_ids"] if i in by_id]
    digest = build_digest(week, week_items, [a for a in alerts if a["type"] != "page_modifiee"] + page_alerts,
                          congresses, cfg, today, http if llm_key else None, cfg.pathology_label)
    archive.update({"week": week, "digest": digest, "items": week_items})
    archive["runs"].append(started.isoformat())

    # 10. Statut global --------------------------------------------------------
    statuses = [st.data[s]["status"] for s in st.touched if st.data[s]["status"] != "desactive"]
    if statuses and all(s == "erreur" for s in statuses):
        overall = "echec"
    elif any(s in ("erreur", "partiel") for s in statuses):
        overall = "partiel"
    else:
        overall = "succes"
    finished = _utcnow()
    run_rec = {
        "started": started.isoformat(), "finished": finished.isoformat(), "status": overall,
        "scheduled": args.scheduled, "week": week, "collected": len(collected), "new_candidates": len(fresh),
        "published_new": len(new_public), "rejected": len(out_new.rejected) + len(out_old.rejected),
        "pending": len(out_new.unchecked), "reverified": len(out_old.verified), "removed_on_recheck": len(removed),
        "llm_summaries": sum(1 for i in new_public if i.get("summary")),
    }

    # 11. Écriture ------------------------------------------------------------
    rejected_rows = out_new.rejected + out_old.rejected + [dict(r, stage="resume_llm") for r in llm_rejects]
    append_jsonl(LOGS_DIR / "rejected.jsonl", rejected_rows)
    append_jsonl(LOGS_DIR / "warnings.jsonl", [dict(w, date=finished.isoformat()) for w in out_new.warnings + out_old.warnings])
    append_jsonl(LOGS_DIR / "runs.jsonl", [run_rec])

    write_json(DATA_DIR / "items.json", {"generated_at": finished.isoformat(), "items": final})
    write_json(arch_path, archive)
    index = read_json(DATA_DIR / "archives" / "index.json", {"weeks": []})
    weeks = {w["week"]: w for w in index.get("weeks", [])}
    weeks[week] = {"week": week, "count": len(week_items), "updated": finished.isoformat()}
    write_json(DATA_DIR / "archives" / "index.json", {"weeks": sorted(weeks.values(), key=lambda w: w["week"], reverse=True)})
    write_json(DATA_DIR / "digest.json", digest)
    write_json(DATA_DIR / "alerts.json", {"alerts": alerts})
    write_json(DATA_DIR / "status.json", {"last_run": run_rec, "sources": st.data, "llm": llm_state, "version": __version__})
    write_json(DATA_DIR / "rejected_recent.json", {"rejected": tail_jsonl(LOGS_DIR / "rejected.jsonl", 200)})
    write_json(DATA_DIR / "runs_recent.json", {"runs": tail_jsonl(LOGS_DIR / "runs.jsonl", 52)})
    write_json(STATE_DIR / "pagewatch.json", watch_state)
    write_json(STATE_DIR / "links.json", link_status)
    write_json(STATE_DIR / "pending.json", {"items": out_new.unchecked})
    if args.scheduled:
        write_json(marker_path(started, cfg.tz, DATA_DIR), run_rec)
    http.close()

    log.info("Terminé : %s — %d nouveaux items publiés, %d rejetés, %d en attente.",
             overall, len(new_public), run_rec["rejected"], run_rec["pending"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
