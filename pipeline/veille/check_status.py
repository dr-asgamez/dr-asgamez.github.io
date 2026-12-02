"""Étape finale du workflow : échoue (code 1) si la dernière exécution est partielle ou en échec,
afin que GitHub envoie la notification email d'échec. Les données ont déjà été publiées."""
from __future__ import annotations

import sys

from .config import DATA_DIR
from .store import read_json


def main() -> int:
    status = read_json(DATA_DIR / "status.json", {})
    run = status.get("last_run") or {}
    state = run.get("status")
    print(f"Dernière exécution : {state} ({run.get('finished')})")
    bad = {k: v for k, v in (status.get("sources") or {}).items() if v.get("status") in ("erreur", "partiel")}
    for k, v in bad.items():
        print(f"  - {v.get('name', k)} : {v.get('status')} — {v.get('message', '')}")
    return 0 if state == "succes" else 1


if __name__ == "__main__":
    sys.exit(main())
