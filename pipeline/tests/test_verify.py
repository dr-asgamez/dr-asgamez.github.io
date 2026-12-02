"""Tests de l'étape de vérification des références (cœur de la règle de fiabilité)."""
from conftest import FIXTURES, FakeHttp, FakeResp

from veille.dedupe import make_id
from veille.http import HttpError
from veille.sources.pubmed import parse_efetch
from veille.verify import compare_pubmed, verify_feed_items, verify_pubmed, verify_trials

CROSSREF = "https://api.crossref.org/works/"
GOOD_SUMMARY = {
    "title": "TEST synthetic trial of inhaled therapy in COPD.",
    "authors": ["Martin-Dupont JP", "Smith A"],
    "source": "Eur Respir J", "fulljournalname": "The European respiratory journal",
    "pubdate": "2026 Nov", "epubdate": "2026 Oct 28", "doi": "10.0000/test.0001", "pubtype": ["Journal Article"],
}


class FakePubMed:
    def __init__(self, summaries=None, error=None):
        self.summaries = summaries or {}
        self.error = error

    def summary(self, pmids):
        if self.error:
            raise self.error
        return {p: self.summaries[p] for p in pmids if p in self.summaries}


def item():
    it = parse_efetch((FIXTURES / "efetch_sample.xml").read_text())[0]
    it["source"] = "pubmed"
    it["id"] = make_id(it)
    return it


def crossref_ok(title="TEST synthetic trial of inhaled therapy in COPD"):
    return FakeHttp({CROSSREF: FakeResp(200, {"message": {"DOI": "10.0000/test.0001", "title": [title],
                                                          "author": [{"family": "Martin-Dupont"}],
                                                          "issued": {"date-parts": [[2026, 11]]}}})})


def test_verified_when_all_metadata_match():
    out = verify_pubmed([item()], FakePubMed({"99000001": GOOD_SUMMARY}), crossref_ok(), "x@y", 0.95, 0.9)
    assert len(out.verified) == 1 and not out.rejected
    v = out.verified[0]
    assert v["verification"]["status"] == "verified"
    assert v["doi_verified"] is True
    assert v["last_verified"]


def test_rejected_when_pmid_does_not_exist():
    out = verify_pubmed([item()], FakePubMed({}), crossref_ok(), "x@y", 0.95, 0.9)
    assert not out.verified
    assert out.rejected[0]["reason"].startswith("PMID introuvable")


def test_rejected_when_title_differs():
    bad = dict(GOOD_SUMMARY, title="A completely different article about sleep apnoea")
    out = verify_pubmed([item()], FakePubMed({"99000001": bad}), crossref_ok(), "x@y", 0.95, 0.9)
    assert not out.verified
    assert out.rejected[0]["details"]["titre"]["ok"] is False


def test_rejected_when_first_author_journal_or_year_differs():
    for field, value in (("authors", ["Nguyen T"]), ("source", "Chest"), ("pubdate", "2019 Jan")):
        bad = dict(GOOD_SUMMARY, **{field: value})
        if field == "source":
            bad["fulljournalname"] = "Chest"
        if field == "pubdate":
            bad["epubdate"] = ""
        out = verify_pubmed([item()], FakePubMed({"99000001": bad}), crossref_ok(), "x@y", 0.95, 0.9)
        assert not out.verified, field


def test_rejected_when_doi_inconsistent_with_pubmed():
    bad = dict(GOOD_SUMMARY, doi="10.0000/other")
    out = verify_pubmed([item()], FakePubMed({"99000001": bad}), crossref_ok(), "x@y", 0.95, 0.9)
    assert not out.verified


def test_unchecked_not_rejected_when_service_down():
    out = verify_pubmed([item()], FakePubMed(error=HttpError("down")), crossref_ok(), "x@y", 0.95, 0.9)
    assert not out.verified and not out.rejected
    assert len(out.unchecked) == 1


def test_doi_hidden_when_unknown_to_crossref():
    out = verify_pubmed([item()], FakePubMed({"99000001": GOOD_SUMMARY}), FakeHttp({}), "x@y", 0.95, 0.9)
    assert out.verified and out.verified[0]["doi_verified"] is False
    assert out.warnings


def test_doi_hidden_when_crossref_title_discordant():
    out = verify_pubmed([item()], FakePubMed({"99000001": GOOD_SUMMARY}), crossref_ok("Unrelated paper"),
                        "x@y", 0.95, 0.9)
    assert out.verified[0]["doi_verified"] is False


def test_retraction_flagged():
    retracted = dict(GOOD_SUMMARY, pubtype=["Journal Article", "Retracted Publication"])
    out = verify_pubmed([item()], FakePubMed({"99000001": retracted}), crossref_ok(), "x@y", 0.95, 0.9)
    assert out.verified[0]["retracted"] is True


def test_compare_tolerates_punctuation_and_case():
    it = item()
    s = dict(GOOD_SUMMARY, title="Test synthetic trial of inhaled therapy in COPD")
    ok, _ = compare_pubmed(it, s, 0.95)
    assert ok


def test_trials_verification():
    study = {"protocolSection": {"identificationModule": {"nctId": "NCT00000000", "briefTitle": "TEST Trial of X"},
                                 "statusModule": {"overallStatus": "RECRUITING"}}}
    http = FakeHttp({"https://clinicaltrials.gov/api/v2/studies/NCT00000000": FakeResp(200, study)})
    ok = verify_trials([{"id": "nct:NCT00000000", "nct_id": "NCT00000000", "title": "TEST Trial of X"}], http, 0.95)
    assert ok.verified
    missing = verify_trials([{"id": "nct:NCT00000001", "nct_id": "NCT00000001", "title": "Y"}], http, 0.95)
    assert missing.rejected


def test_feed_item_verification_reads_the_page():
    page = "<html><body><h1>Rappel de lot : inhalateur TEST 200 microgrammes</h1></body></html>"
    http = FakeHttp({"https://example.org/ok": FakeResp(200, text=page),
                     "https://example.org/gone": FakeResp(404)})
    good = {"id": "u1", "url": "https://example.org/ok", "title": "Rappel de lot : inhalateur TEST 200 microgrammes"}
    other = {"id": "u2", "url": "https://example.org/ok", "title": "Titre totalement différent sans rapport"}
    gone = {"id": "u3", "url": "https://example.org/gone", "title": "x"}
    out = verify_feed_items([good, other, gone], http)
    assert [i["id"] for i in out.verified] == ["u1"]
    assert {r["id"] for r in out.rejected} == {"u2", "u3"}


def test_unreadable_response_is_unchecked_not_crash():
    out = verify_pubmed([item()], FakePubMed(error=ValueError("JSON illisible")), crossref_ok(), "x@y", 0.95, 0.9)
    assert out.unchecked and not out.rejected and not out.verified
