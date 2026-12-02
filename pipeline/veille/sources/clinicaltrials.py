"""ClinicalTrials.gov — API v2 (https://clinicaltrials.gov/data-api/api)."""
from __future__ import annotations

from datetime import date
from typing import Any

from ..http import HttpClient

BASE = "https://clinicaltrials.gov/api/v2/studies"


class TrialsError(Exception):
    pass


def parse_study(s: dict[str, Any]) -> dict[str, Any]:
    ps = s.get("protocolSection", {})
    idm = ps.get("identificationModule", {})
    stm = ps.get("statusModule", {})
    design = ps.get("designModule", {})
    sponsor = ps.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {})
    arms = ps.get("armsInterventionsModule", {})
    locations = ps.get("contactsLocationsModule", {}).get("locations", []) or []
    return {
        "nct_id": idm.get("nctId"),
        "title": idm.get("briefTitle") or idm.get("officialTitle") or "",
        "official_title": idm.get("officialTitle"),
        "status": stm.get("overallStatus"),
        "last_update": (stm.get("lastUpdatePostDateStruct") or {}).get("date"),
        "first_posted": (stm.get("studyFirstPostDateStruct") or {}).get("date"),
        "start_date": (stm.get("startDateStruct") or {}).get("date"),
        "phases": design.get("phases", []) or [],
        "study_type": design.get("studyType"),
        "allocation": (design.get("designInfo") or {}).get("allocation"),
        "sponsor": sponsor.get("name"),
        "conditions": ps.get("conditionsModule", {}).get("conditions", []) or [],
        "interventions": [i.get("name") for i in arms.get("interventions", []) or [] if i.get("name")],
        "brief_summary": ps.get("descriptionModule", {}).get("briefSummary"),
        "countries": sorted({loc.get("country") for loc in locations if loc.get("country")}),
    }


def search(http: HttpClient, condition: str, statuses: list[str], since: date,
           page_size: int = 25, location: str = "") -> list[dict[str, Any]]:
    params: dict[str, Any] = {
        "query.cond": condition,
        "filter.overallStatus": ",".join(statuses),
        "filter.advanced": f"AREA[LastUpdatePostDate]RANGE[{since.isoformat()},MAX]",
        "pageSize": page_size,
        "format": "json",
    }
    if location:
        params["query.locn"] = location
    resp = http.get(BASE, params=params)
    client_side_filter = False
    if resp.status_code == 400:
        # Repli : filtre de date côté client si la syntaxe avancée était refusée.
        params.pop("filter.advanced")
        params["pageSize"] = min(100, page_size * 4)
        resp = http.get(BASE, params=params)
        client_side_filter = True
    if resp.status_code != 200:
        raise TrialsError(f"ClinicalTrials.gov HTTP {resp.status_code}")
    studies = [parse_study(s) for s in resp.json().get("studies", [])]
    if client_side_filter:
        studies = [s for s in studies if (s.get("last_update") or "") >= since.isoformat()][:page_size]
    return [s for s in studies if s.get("nct_id")]


def get_study(http: HttpClient, nct_id: str) -> dict[str, Any] | None:
    """Renvoie l'essai, None s'il n'existe pas ; lève HttpError si le service est indisponible."""
    resp = http.get(f"{BASE}/{nct_id}", params={"format": "json"})
    if resp.status_code == 404:
        return None
    if resp.status_code != 200:
        raise TrialsError(f"ClinicalTrials.gov HTTP {resp.status_code}")
    return parse_study(resp.json())
