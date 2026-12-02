from conftest import FIXTURES

from veille.classify import classify_pubmed
from veille.sources.pubmed import build_query, parse_efetch, parse_esummary


def load():
    return parse_efetch((FIXTURES / "efetch_sample.xml").read_text())


def test_parse_main_fields():
    a, b = load()
    assert a["pmid"] == "99000001"
    assert a["title"] == "TEST synthetic trial of inhaled therapy in COPD."   # balises <i> retirées
    assert a["first_author"] == "Martin-Dupont JP"
    assert a["journal_ta"] == "Eur Respir J"
    assert a["year"] == 2026
    assert a["epub_date"] == "2026-10-28"
    assert a["pub_date"] == "2026-10-28"   # date électronique prioritaire
    assert a["doi"] == "10.0000/test.0001"
    assert "RESULTS : Exacerbations fell by 23%" in a["abstract"]
    assert "Randomized Controlled Trial" in a["publication_types"]


def test_parse_editorial_without_abstract_and_medline_date():
    _, b = load()
    assert b["abstract"] is None
    assert b["year"] == 2026
    assert b["first_author"] == "TEST Collaborative Group"
    assert b["doi"] is None


def test_classification_from_publication_types():
    a, b = load()
    assert classify_pubmed(a) == "rct"
    assert classify_pubmed(b) == "expert"


def test_build_query_adds_journals_and_languages():
    q = build_query('"Asthma"[MeSH]', ["Eur Respir J", "Thorax"], ["english", "french"])
    assert q == '("Asthma"[MeSH]) AND ("Eur Respir J"[ta] OR "Thorax"[ta]) AND (english[la] OR french[la])'
    assert build_query("x", None, []) == "(x)"


def test_parse_esummary_ignores_errors():
    data = {"result": {"uids": ["1", "2"],
                       "1": {"title": "T", "authors": [{"name": "Doe J"}], "source": "Chest",
                             "pubdate": "2026 Nov", "articleids": [{"idtype": "doi", "value": "10.1/x"}]},
                       "2": {"error": "cannot get document summary"}}}
    out = parse_esummary(data)
    assert set(out) == {"1"}
    assert out["1"]["doi"] == "10.1/x"
