"""Exécution complète du pipeline avec des API simulées (aucun accès réseau).

Vérifie : publication des items confirmés, rejet journalisé des items incohérents,
conservation des données et signalement quand une source tombe en panne.
"""
import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

from conftest import FIXTURES, FakeResp

import veille.run as run_mod
from veille.http import HttpError

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"

ESUMMARY = {"result": {"uids": ["99000001", "99000002"],
    "99000001": {"title": "TEST synthetic trial of inhaled therapy in COPD.", "authors": [{"name": "Martin-Dupont JP"}],
                 "source": "Eur Respir J", "fulljournalname": "The European respiratory journal",
                 "pubdate": "2026 Nov", "epubdate": "2026 Oct 28",
                 "articleids": [{"idtype": "doi", "value": "10.0000/test.0001"}], "pubtype": []},
    # 2e article : titre discordant -> doit être REJETÉ
    "99000002": {"title": "Something else entirely", "authors": [{"name": "TEST Collaborative Group"}],
                 "source": "Thorax", "fulljournalname": "Thorax", "pubdate": "2026 Sep", "epubdate": "",
                 "articleids": [], "pubtype": []}}}

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>Rappel de lot inhalateur TEST pneumologie</title><link>https://ansm.example/item1</link>
<pubDate>{PUBDATE}</pubDate><description>Information de sécurité respiratoire</description></item>
</channel></rss>""".replace("{PUBDATE}", format_datetime(datetime.now(timezone.utc) - timedelta(days=1)))


class E2EHttp:
    def __init__(self, ct_down=False):
        self.ct_down = ct_down

    def close(self):
        pass

    def get(self, url, params=None, **kw):
        if url.startswith(EUTILS + "esearch"):
            return FakeResp(200, {"esearchresult": {"idlist": ["99000001", "99000002"]}})
        if url.startswith("https://api.crossref.org/works/"):
            return FakeResp(200, {"message": {"DOI": "10.0000/test.0001",
                                              "title": ["TEST synthetic trial of inhaled therapy in COPD"],
                                              "issued": {"date-parts": [[2026]]}}})
        if url.startswith("https://clinicaltrials.gov/api/v2/studies"):
            if self.ct_down:
                raise HttpError("ClinicalTrials.gov indisponible")
            return FakeResp(200, {"studies": []})
        if url.endswith(".xml") or "rss" in url or "feed" in url.lower():
            return FakeResp(200, text=RSS)
        if url == "https://ansm.example/item1":
            return FakeResp(200, text="<h1>Rappel de lot inhalateur TEST pneumologie</h1>")
        return FakeResp(200, text="<html><body>page officielle</body></html>")

    def post(self, url, data=None, **kw):
        if url.startswith(EUTILS + "efetch"):
            return FakeResp(200, text=(FIXTURES / "efetch_sample.xml").read_text())
        if url.startswith(EUTILS + "esummary"):
            return FakeResp(200, ESUMMARY)
        return FakeResp(404)


def setup(tmp_path, monkeypatch, http):
    data, logs = tmp_path / "data", tmp_path / "logs"
    monkeypatch.setattr(run_mod, "DATA_DIR", data)
    monkeypatch.setattr(run_mod, "LOGS_DIR", logs)
    monkeypatch.setattr(run_mod, "STATE_DIR", data / "state")
    monkeypatch.setattr(run_mod, "HttpClient", lambda **kw: http)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return data, logs


def test_full_run_publishes_only_verified(tmp_path, monkeypatch):
    data, logs = setup(tmp_path, monkeypatch, E2EHttp())
    assert run_mod.main(["--scheduled"]) == 0
    items = json.loads((data / "items.json").read_text())["items"]
    ids = {i["id"] for i in items}
    assert "pmid:99000001" in ids                      # vérifié -> publié
    assert "pmid:99000002" not in ids                  # titre discordant -> rejeté
    pub = next(i for i in items if i["id"] == "pmid:99000001")
    assert pub["evidence_label"] == "RCT"
    assert pub["doi_display"] == "10.0000/test.0001"
    assert pub["last_verified"]
    rejected = [json.loads(l) for l in (logs / "rejected.jsonl").read_text().splitlines()]
    assert any(r["id"] == "pmid:99000002" for r in rejected)
    # Flux ANSM : item vérifié sur sa page + alerte
    assert any(i.get("feed_id") == "ansm_securite_pneumo" for i in items)
    alerts = json.loads((data / "alerts.json").read_text())["alerts"]
    assert any(a["type"] == "securite" for a in alerts)
    digest = json.loads((data / "digest.json").read_text())
    assert digest["mode"] == "structure" and 1 <= len(digest["lines"]) <= 15
    assert list((data / "runs").glob("scheduled-*.json"))   # fichier témoin écrit
    status = json.loads((data / "status.json").read_text())
    assert status["last_run"]["published_new"] >= 2


def test_source_failure_keeps_previous_data_and_is_reported(tmp_path, monkeypatch):
    data, _ = setup(tmp_path, monkeypatch, E2EHttp())
    run_mod.main([])
    before = {i["id"] for i in json.loads((data / "items.json").read_text())["items"]}

    class Down(E2EHttp):
        def post(self, url, data=None, **kw):
            raise HttpError("NCBI indisponible")

    monkeypatch.setattr(run_mod, "HttpClient", lambda **kw: Down())
    run_mod.main([])
    after = {i["id"] for i in json.loads((data / "items.json").read_text())["items"]}
    assert before <= after                              # rien n'a été supprimé
    status = json.loads((data / "status.json").read_text())
    assert status["sources"]["pubmed"]["status"] == "erreur"
    assert status["last_run"]["status"] in ("partiel", "echec")
    assert status["sources"]["pubmed"].get("last_success")  # date de la dernière réussite conservée
