"""Chargement de la configuration (fichiers YAML du dossier config/)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(os.environ.get("VEILLE_ROOT", Path(__file__).resolve().parents[2]))
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
LOGS_DIR = ROOT / "logs"


def _load(name: str) -> dict[str, Any]:
    path = CONFIG_DIR / name
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


@dataclass
class Config:
    settings: dict[str, Any]
    journals: dict[str, list[str]]
    pathologies: dict[str, dict[str, Any]]   # slug -> définition (+ "group")
    sources: dict[str, Any]
    guidelines: dict[str, Any]
    congresses: dict[str, Any]
    societies: dict[str, Any]
    secrets: dict[str, str | None] = field(default_factory=dict)

    # Raccourcis -----------------------------------------------------------------
    @property
    def tz(self) -> str:
        return self.settings["site"]["timezone"]

    @property
    def contact_email(self) -> str:
        return self.secrets.get("NCBI_EMAIL") or self.settings["site"].get("contact_email") or ""

    def journals_for(self, sets: list[str]) -> list[str] | None:
        """Renvoie la liste des revues pour les ensembles demandés, ou None si 'any'."""
        if not sets or "any" in sets:
            return None
        out: list[str] = []
        for s in sets:
            if s not in self.journals:
                raise ValueError(f"Ensemble de revues inconnu dans pathologies.yaml : {s!r}")
            for j in self.journals[s]:
                if j not in out:
                    out.append(j)
        return out

    def pathology_label(self, slug: str) -> str:
        p = self.pathologies.get(slug)
        return p["label"] if p else slug


def load_config() -> Config:
    patho_raw = _load("pathologies.yaml")
    pathologies: dict[str, dict[str, Any]] = {}
    for group in ("frequent", "rare"):
        for slug, definition in (patho_raw.get(group) or {}).items():
            if slug in pathologies:
                raise ValueError(f"Thématique en double dans pathologies.yaml : {slug}")
            d = dict(definition)
            d["group"] = group
            d["slug"] = slug
            pathologies[slug] = d
    journals = (_load("journals.yaml").get("sets")) or {}
    secrets = {
        "NCBI_API_KEY": os.environ.get("NCBI_API_KEY") or None,
        "NCBI_EMAIL": os.environ.get("NCBI_EMAIL") or None,
        "ANTHROPIC_API_KEY": os.environ.get("ANTHROPIC_API_KEY") or None,
    }
    return Config(
        settings=_load("settings.yaml"),
        journals=journals,
        pathologies=pathologies,
        sources=_load("sources.yaml"),
        guidelines=_load("guidelines.yaml"),
        congresses=_load("congresses.yaml"),
        societies=_load("societies.yaml"),
        secrets=secrets,
    )
