"""Point d'entrée CLI pour (re)générer les CV PDF texte natifs de démonstration.

Usage :
    cd apps/api
    uv run python fixtures/demo_cvs/generate_cvs.py
"""

from __future__ import annotations

from pathlib import Path

from recrutement_api.demo_cvs import (
    DEMO_CV_SPECS,
    DemoCvSpec,
    build_cv_pdf_bytes,
    extract_pdf_text,
    generate_all_demo_cvs,
)

OUTPUT_DIR = Path(__file__).resolve().parent

__all__ = [
    "DEMO_CV_SPECS",
    "OUTPUT_DIR",
    "DemoCvSpec",
    "build_cv_pdf_bytes",
    "extract_pdf_text",
    "generate_all_demo_cvs",
    "main",
]


def main() -> None:
    paths = generate_all_demo_cvs(OUTPUT_DIR, force=True)
    data_analyst_count = sum(1 for spec in DEMO_CV_SPECS if spec.offre_tag == "data_analyst")
    print(
        f"[demo_cvs] {len(paths)} PDF texte natifs générés et vérifiés par pypdf "
        f"(dont {data_analyst_count} pour l'Offre 2 Data Analyst) dans {OUTPUT_DIR}"
    )


if __name__ == "__main__":
    main()
