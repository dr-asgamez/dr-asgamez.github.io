"""Tests d'intégration sur les VRAIES API (PubMed, Crossref, ClinicalTrials.gov).

Désactivés par défaut. Exécutés dans GitHub Actions (workflow CI) avec VEILLE_NETWORK_TESTS=1.
Aucun identifiant n'est codé en dur comme « réel » : le test récupère un PMID via une recherche,
puis vérifie qu'il est bien confirmé par l'étape de contrôle ; des identifiants manifestement
inexistants doivent être rejetés.
"""
import os
from datetime import date, timedelta

import pytest

from veille.dedupe import make_id
from veille.http import HttpClient
from veille.sources import clinicaltrials, crossref
from veille.sources.pubmed import PubMed
from veille.verify import verify_pubmed

pytestmark = [pytest.mark.network, pytest.mark.skipif(os.environ.get("VEILLE_NETWORK_TESTS") != "1",
                                reason="VEILLE_NETWORK_TESTS=1 requis")]

EMAIL = os.environ.get("NCBI_EMAIL", "")


@pytest.fixture(scope="module")
def http():
    c = HttpClient("veille-pneumo-tests (mailto:%s)" % EMAIL, min_interval={"eutils.ncbi.nlm.nih.gov": 0.4})
    yield c
    c.close()


@pytest.fixture(scope="module")
def pubmed(http):
    return PubMed(http, EMAIL, os.environ.get("NCBI_API_KEY"))


def test_real_pmid_roundtrip_is_verified(pubmed, http):
    today = date.today()
    ids = pubmed.search('("Eur Respir J"[ta]) AND asthma[tiab]', today - timedelta(days=60), today, 3)
    assert ids, "aucun résultat PubMed sur 60 jours (requête de test)"
    recs = pubmed.fetch(ids[:1])
    for r in recs:
        r["source"] = "pubmed"
        r["id"] = make_id(r)
    out = verify_pubmed(recs, pubmed, http, EMAIL, 0.95, 0.9)
    assert len(out.verified) == 1, out.rejected


def test_nonexistent_pmid_is_rejected(pubmed, http):
    fake = {"pmid": "999999999", "title": "Nonexistent article", "source": "pubmed", "id": "pmid:999999999",
            "first_author": "Nobody X", "journal_ta": "Chest", "year": 2026}
    out = verify_pubmed([fake], pubmed, http, EMAIL, 0.95, 0.9)
    assert not out.verified and out.rejected


def test_nonexistent_doi_unknown_to_crossref(http):
    assert crossref.lookup(http, "10.99999/veille-pneumo-inexistant-000", EMAIL) is None


def test_clinicaltrials_search_and_missing_id(http):
    studies = clinicaltrials.search(http, "Cystic Fibrosis", ["RECRUITING"], date.today() - timedelta(days=90), 2)
    assert isinstance(studies, list)
    assert clinicaltrials.get_study(http, "NCT99999999") is None
