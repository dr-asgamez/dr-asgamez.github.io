"""PubMed via NCBI E-utilities (esearch, efetch, esummary).

Documentation : https://www.ncbi.nlm.nih.gov/books/NBK25499/
Limite : 3 requêtes/s sans clé, 10/s avec clé API (NCBI_API_KEY).
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import date
from typing import Any

from ..http import HttpClient, HttpError

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


class PubMedError(Exception):
    pass


def build_query(term: str, journals: list[str] | None, languages: list[str]) -> str:
    """Assemble la requête finale : (thématique) AND (revues) AND (langues)."""
    parts = [f"({term})"]
    if journals:
        parts.append("(" + " OR ".join(f'"{j}"[ta]' for j in journals) + ")")
    if languages:
        parts.append("(" + " OR ".join(f"{lang}[la]" for lang in languages) + ")")
    return " AND ".join(parts)


class PubMed:
    def __init__(self, http: HttpClient, email: str, api_key: str | None = None, tool: str = "veille-pneumo"):
        self.http = http
        self.email = email
        self.api_key = api_key
        self.tool = tool

    def _params(self, **extra: Any) -> dict[str, Any]:
        p: dict[str, Any] = {"tool": self.tool}
        if self.email:
            p["email"] = self.email
        if self.api_key:
            p["api_key"] = self.api_key
        p.update(extra)
        return p

    # --- Recherche -------------------------------------------------------------
    def search(self, term: str, mindate: date, maxdate: date, retmax: int) -> list[str]:
        resp = self.http.get(
            EUTILS + "esearch.fcgi",
            params=self._params(
                db="pubmed", term=term, retmode="json", retmax=retmax, sort="pub_date",
                datetype="edat", mindate=mindate.strftime("%Y/%m/%d"), maxdate=maxdate.strftime("%Y/%m/%d"),
            ),
        )
        if resp.status_code != 200:
            raise PubMedError(f"esearch HTTP {resp.status_code}")
        data = resp.json()
        res = data.get("esearchresult")
        if res is None or "ERROR" in res:
            raise PubMedError(f"esearch erreur : {data.get('esearchresult', data)}")
        return list(res.get("idlist", []))

    # --- Notices complètes -----------------------------------------------------
    def fetch(self, pmids: list[str]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for i in range(0, len(pmids), 100):
            chunk = pmids[i:i + 100]
            resp = self.http.post(
                EUTILS + "efetch.fcgi",
                data=self._params(db="pubmed", id=",".join(chunk), retmode="xml"),
            )
            if resp.status_code != 200:
                raise PubMedError(f"efetch HTTP {resp.status_code}")
            out.extend(parse_efetch(resp.text))
        return out

    # --- Vérification indépendante ---------------------------------------------
    def summary(self, pmids: list[str]) -> dict[str, dict[str, Any]]:
        """Renvoie {pmid: résumé esummary}. Un PMID absent du résultat n'existe pas.

        Lève HttpError/PubMedError si le service est indisponible (≠ PMID inexistant).
        """
        out: dict[str, dict[str, Any]] = {}
        for i in range(0, len(pmids), 200):
            chunk = pmids[i:i + 200]
            resp = self.http.post(
                EUTILS + "esummary.fcgi",
                data=self._params(db="pubmed", id=",".join(chunk), retmode="json", version="2.0"),
            )
            if resp.status_code != 200:
                raise PubMedError(f"esummary HTTP {resp.status_code}")
            out.update(parse_esummary(resp.json()))
        return out


# ----------------------------------------------------------------------------- #
# Analyse des réponses                                                           #
# ----------------------------------------------------------------------------- #
def _text(el: ET.Element | None) -> str:
    return "".join(el.itertext()).strip() if el is not None else ""


def _month(m: str | None) -> int | None:
    if not m:
        return None
    m = m.strip()
    if m.isdigit():
        return int(m)
    return MONTHS.get(m[:3].lower())


def _iso(year: str | None, month: str | None, day: str | None) -> str | None:
    if not year or not year[:4].isdigit():
        return None
    y = int(year[:4])
    mo = _month(month)
    if not mo:
        return f"{y:04d}"
    d = int(day) if day and day.isdigit() else None
    return f"{y:04d}-{mo:02d}" + (f"-{d:02d}" if d else "")


def parse_efetch(xml_text: str) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_text)
    items: list[dict[str, Any]] = []
    for art in root.findall("PubmedArticle"):
        mc = art.find("MedlineCitation")
        if mc is None:
            continue
        a = mc.find("Article")
        if a is None:
            continue
        pmid = (mc.findtext("PMID") or "").strip()

        abstract_parts = []
        for at in a.findall("Abstract/AbstractText"):
            txt = _text(at)
            if not txt:
                continue
            label = at.get("Label")
            abstract_parts.append(f"{label} : {txt}" if label else txt)

        authors = []
        for au in a.findall("AuthorList/Author"):
            coll = au.findtext("CollectiveName")
            if coll:
                authors.append(coll.strip())
                continue
            last = (au.findtext("LastName") or "").strip()
            ini = (au.findtext("Initials") or "").strip()
            if last:
                authors.append(f"{last} {ini}".strip())

        pd = a.find("Journal/JournalIssue/PubDate")
        pd_year = pd.findtext("Year") if pd is not None else None
        medline_date = pd.findtext("MedlineDate") if pd is not None else None
        if not pd_year and medline_date:
            pd_year = medline_date[:4]
        print_date = _iso(pd_year, pd.findtext("Month") if pd is not None else None,
                          pd.findtext("Day") if pd is not None else None)
        ad = a.find("ArticleDate")
        epub_date = _iso(ad.findtext("Year"), ad.findtext("Month"), ad.findtext("Day")) if ad is not None else None

        doi = None
        for aid in art.findall("PubmedData/ArticleIdList/ArticleId"):
            if aid.get("IdType") == "doi" and aid.text:
                doi = aid.text.strip()
        if not doi:
            for el in a.findall("ELocationID"):
                if el.get("EIdType") == "doi" and el.text:
                    doi = el.text.strip()

        items.append({
            "pmid": pmid,
            "title": _text(a.find("ArticleTitle")).rstrip(),
            "abstract": "\n".join(abstract_parts) or None,
            "authors": authors,
            "first_author": authors[0] if authors else None,
            "journal": (a.findtext("Journal/Title") or "").strip(),
            "journal_iso": (a.findtext("Journal/ISOAbbreviation") or "").strip(),
            "journal_ta": (mc.findtext("MedlineJournalInfo/MedlineTA") or "").strip(),
            "year": int(pd_year[:4]) if pd_year and pd_year[:4].isdigit() else None,
            "pub_date": epub_date or print_date,
            "print_date": print_date,
            "epub_date": epub_date,
            "doi": doi,
            "publication_types": [_text(pt) for pt in a.findall("PublicationTypeList/PublicationType")],
            "mesh": [_text(mh.find("DescriptorName")) for mh in mc.findall("MeshHeadingList/MeshHeading")],
            "keywords": [_text(k) for k in mc.findall("KeywordList/Keyword")],
        })
    return items


def parse_esummary(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result = data.get("result") or {}
    out: dict[str, dict[str, Any]] = {}
    for uid in result.get("uids", []):
        r = result.get(uid) or {}
        if "error" in r:
            continue
        doi = None
        for aid in r.get("articleids", []):
            if aid.get("idtype") == "doi":
                doi = aid.get("value")
        out[uid] = {
            "title": r.get("title", ""),
            "authors": [au.get("name", "") for au in r.get("authors", [])],
            "source": r.get("source", ""),
            "fulljournalname": r.get("fulljournalname", ""),
            "pubdate": r.get("pubdate", ""),
            "epubdate": r.get("epubdate", ""),
            "doi": doi,
            "pubtype": r.get("pubtype", []),
        }
    return out


__all__ = ["PubMed", "PubMedError", "HttpError", "build_query", "parse_efetch", "parse_esummary"]
