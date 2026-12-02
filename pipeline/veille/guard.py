"""Garde horaire : n'autorise l'exécution planifiée que le mercredi vers 6h30, heure de Paris.

GitHub Actions planifie en UTC. Deux déclencheurs sont définis (04:30 et 05:30 UTC) ;
cette garde ne laisse passer que celui qui correspond à 6h–7h59 heure de Paris, et un
fichier témoin par date empêche toute double exécution la même semaine.

Usage (dans le workflow) :
    python -m veille.guard --event "$GITHUB_EVENT_NAME"
Écrit `run=true|false` et `reason=...` dans $GITHUB_OUTPUT.
"""
from __future__ import annotations

import argparse
import os
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import DATA_DIR, load_config


def local_now(now_utc: datetime, tz: str) -> datetime:
    return now_utc.astimezone(ZoneInfo(tz))


def within_window(now_utc: datetime, tz: str, weekday: int, target_hour: int, tolerance_hours: int) -> tuple[bool, str]:
    loc = local_now(now_utc, tz)
    if loc.weekday() != weekday:
        return False, f"jour local {loc:%A %Y-%m-%d} ≠ jour prévu"
    if not (target_hour <= loc.hour <= target_hour + tolerance_hours):
        return False, f"heure locale {loc:%H:%M} hors fenêtre [{target_hour}h00 ; {target_hour + tolerance_hours}h59]"
    return True, f"heure locale {loc:%Y-%m-%d %H:%M} ({tz}) dans la fenêtre"


def marker_path(now_utc: datetime, tz: str, data_dir: Path = DATA_DIR) -> Path:
    return data_dir / "runs" / f"scheduled-{local_now(now_utc, tz):%Y-%m-%d}.json"


def decide(event: str, now_utc: datetime, tz: str, weekday: int, target_hour: int, tolerance_hours: int,
           data_dir: Path = DATA_DIR) -> tuple[bool, str]:
    if event != "schedule":
        return True, f"déclenchement {event} (manuel) : garde horaire non appliquée"
    ok, reason = within_window(now_utc, tz, weekday, target_hour, tolerance_hours)
    if not ok:
        return False, reason
    if marker_path(now_utc, tz, data_dir).exists():
        return False, "exécution planifiée déjà effectuée aujourd'hui (fichier témoin présent)"
    return True, reason


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--event", default=os.environ.get("GITHUB_EVENT_NAME", "workflow_dispatch"))
    args = ap.parse_args()
    cfg = load_config()
    sch = cfg.settings["schedule"]
    run, reason = decide(args.event, datetime.now(timezone.utc), cfg.tz,
                         sch["weekday"], sch["target_hour"], sch["tolerance_hours"])
    print(f"run={str(run).lower()} — {reason}")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"run={str(run).lower()}\nreason={reason}\n")


if __name__ == "__main__":
    main()
