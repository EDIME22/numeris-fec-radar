"""
build_dashboard.py — Numeris · Radar d'opportunités FEC
==========================================================

Régénère `dashboard/dashboard_numeris.html` en injectant `exports/dashboard_data.json`
dans le template `dashboard/template.html`.

Aucune dépendance externe (bibliothèque standard uniquement) : peut tourner sans
environnement Polars, juste après avoir exécuté les notebooks 00/01/02.

Usage (depuis la racine du projet) :
    python scripts/build_dashboard.py
"""

from __future__ import annotations
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = ROOT / "dashboard" / "template.html"
DATA_PATH = ROOT / "exports" / "dashboard_data.json"
OUTPUT_PATH = ROOT / "dashboard" / "dashboard_numeris.html"

PLACEHOLDER = "__DATA_JSON__"


def main() -> None:
    if not DATA_PATH.exists():
        raise SystemExit(
            f"Fichier introuvable : {DATA_PATH}\n"
            "→ Exécutez d'abord les notebooks 00, 01 puis 02 (section 8) pour le générer."
        )
    if not TEMPLATE_PATH.exists():
        raise SystemExit(f"Template introuvable : {TEMPLATE_PATH}")

    data_raw = DATA_PATH.read_text(encoding="utf-8")

    # Validation : on s'assure que le JSON est bien formé avant de l'injecter,
    # pour ne jamais produire un dashboard cassé silencieusement.
    payload = json.loads(data_raw)
    nb_opportunites = len(payload.get("opportunites", []))

    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    if PLACEHOLDER not in template:
        raise SystemExit(f"Le template ne contient pas le marqueur {PLACEHOLDER!r} attendu.")

    html = template.replace(PLACEHOLDER, data_raw)
    OUTPUT_PATH.write_text(html, encoding="utf-8")

    print(f"Dashboard régénéré : {OUTPUT_PATH.relative_to(ROOT)}")
    print(f"  {len(html):,} octets · {nb_opportunites} opportunités embarquées".replace(",", " "))


if __name__ == "__main__":
    main()
