from datetime import date

from veille.dedupe import dedupe, make_id
from veille.digest import build_structured
from veille.summarize import check_grounded
from veille.textutil import contains_keyword, similarity

ABSTRACT = ("TEST trial. Exacerbations fell by 23% (HR 0.77; 95% CI 0.65-0.91) in 1,234 patients "
            "with COPD treated in the SYNTH-1 study.")


def test_grounded_summary_accepted():
    s = ("Dans l'essai SYNTH-1 (1234 patients atteints de BPCO), les exacerbations diminuaient de 23 % "
         "(HR 0,77 ; IC 95 % 0,65-0,91).")
    ok, problems = check_grounded(s, ABSTRACT)
    assert ok, problems


def test_invented_number_rejected():
    ok, problems = check_grounded("Les exacerbations diminuaient de 31 %.", ABSTRACT)
    assert not ok and any("31" in p for p in problems)


def test_invented_trial_name_rejected():
    ok, problems = check_grounded("Résultats cohérents avec l'essai IMPACT.", ABSTRACT)
    assert not ok and any("IMPACT" in p for p in problems)


def test_invented_reference_rejected():
    ok, _ = check_grounded("Voir doi 10.1000/xyz.", ABSTRACT)
    assert not ok


def test_dedupe_by_pmid_doi_and_title():
    existing = [{"id": "pmid:1", "pmid": "1", "doi": "10.1/A", "title": "A long enough title about pulmonary fibrosis",
                 "pathologies": ["pid"]}]
    new = [
        {"pmid": "1", "title": "x", "pathologies": ["sarcoidose"]},
        {"doi": "10.1/a", "title": "different", "pathologies": []},
        {"url": "https://x", "title": "A long enough title about pulmonary fibrosis!"},
        {"pmid": "2", "title": "Brand new article on sleep apnoea and CPAP adherence"},
    ]
    allitems, fresh = dedupe(existing, new)
    assert [f["id"] for f in fresh] == ["pmid:2"]
    assert existing[0]["pathologies"] == ["pid", "sarcoidose"]


def test_make_id_priority():
    assert make_id({"pmid": "5", "doi": "x"}) == "pmid:5"
    assert make_id({"doi": "10.1/ABC"}) == "doi:10.1/abc"
    assert make_id({"nct_id": "NCT1"}) == "nct:NCT1"


def test_keywords_accent_insensitive():
    assert contains_keyword("Recommandations : Sarcoïdose pulmonaire", ["sarcoidose"]) == ["sarcoidose"]
    assert contains_keyword("Bpco et exacerbations", ["bpco"])
    assert not contains_keyword("Hypertension artérielle", ["htap"])


def test_similarity_ignores_markup():
    assert similarity("<i>In vitro</i> study.", "In vitro study") == 1.0


def test_structured_digest_only_uses_given_items():
    items = [{"id": "pmid:9", "source": "pubmed", "evidence": "rct", "journal_ta": "Lancet",
              "title": "TEST RCT", "pathologies": ["bpco"]}]
    lines = build_structured(items, [], [{"name": "ERS", "start": "2026-12-01", "city": "X", "confirmed": True}],
                             ["Lancet"], 15, date(2026, 11, 18), lambda s: s.upper())
    assert lines[0]["kind"] == "stats"
    assert any(l["item_ids"] == ["pmid:9"] for l in lines)
    assert any(l["kind"] == "congres" for l in lines)
    assert len(lines) <= 15
