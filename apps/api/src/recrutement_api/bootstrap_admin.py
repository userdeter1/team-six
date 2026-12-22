"""Bootstrap de production : crée le premier compte administrateur et les motifs standards.

Usage :
    ADMIN_EMAIL=admin@entreprise.com ADMIN_PASSWORD=... python -m recrutement_api.bootstrap_admin
"""

from __future__ import annotations

import argparse
import os
import sys

from sqlmodel import Session, select

from recrutement_api.core.db import get_engine
from recrutement_api.core.security import hash_password
from recrutement_api.modules.auth.models import User, UserRole
from recrutement_api.modules.candidatures.models import Motif, MotifApplicableA
from recrutement_api.modules.organisation.models import Department

STANDARD_DEPARTMENTS: tuple[tuple[str, list[str]], ...] = (
    ("Direction Générale", ["Français", "Anglais"]),
    ("Ressources Humaines", ["Français", "Arabe"]),
    ("Tech & Data", ["Français", "Anglais"]),
    ("Commercial", ["Français", "Arabe"]),
    ("Finance", ["Français", "Anglais"]),
    ("Marketing", ["Français", "Anglais"]),
    ("Opérations", ["Français", "Arabe"]),
)

STANDARD_MOTIFS: tuple[tuple[str, str, MotifApplicableA], ...] = (
    (
        "EXP_INSUFFISANTE",
        "Expérience insuffisante sur les critères indispensables",
        MotifApplicableA.ECART,
    ),
    (
        "COMPETENCES_ECART",
        "Écart important sur les compétences clés du poste",
        MotifApplicableA.ECART,
    ),
    (
        "SALAIRE_HORS_BUDGET",
        "Prétentions salariales hors enveloppe validée",
        MotifApplicableA.ECART,
    ),
    (
        "DISPONIBILITE_INCOMPATIBLE",
        "Disponibilité incompatible avec l'échéance du poste",
        MotifApplicableA.ECART,
    ),
    (
        "AUTRE_PROFIL_RETENU",
        "Autre profil plus aligné retenu à l'issue des entretiens",
        MotifApplicableA.NON_RETENU,
    ),
    ("DESISTEMENT_CANDIDAT", "Désistement du candidat", MotifApplicableA.NON_RETENU),
    (
        "POSTE_SUSPENDU",
        "Demande suspendue ou réorientée par la direction",
        MotifApplicableA.REFUS_DEMANDE,
    ),
)


def bootstrap_production_admin(
    session: Session,
    *,
    email: str,
    password: str,
    nom: str,
    prenom: str,
) -> tuple[User, bool, int]:
    """Crée idempotemment le compte admin initial et les motifs de décision de référence."""
    normalized = email.strip().lower()
    existing = session.exec(select(User).where(User.email == normalized)).first()
    created = False
    if existing is None:
        user = User(
            email=normalized,
            nom=nom.strip(),
            prenom=prenom.strip(),
            role=UserRole.ADMIN.value,
            department_id=None,
            password_hash=hash_password(password),
            actif=True,
        )
        session.add(user)
        created = True
    else:
        user = existing

    motifs_added = 0
    for code, libelle, applicable_a in STANDARD_MOTIFS:
        found = session.exec(select(Motif).where(Motif.code == code)).first()
        if found is None:
            session.add(
                Motif(
                    code=code,
                    libelle=libelle,
                    applicable_a=applicable_a.value,
                )
            )
            motifs_added += 1

    for dept_nom, langs in STANDARD_DEPARTMENTS:
        dept_found = session.exec(select(Department).where(Department.nom == dept_nom)).first()
        if dept_found is None:
            session.add(Department(nom=dept_nom, langues_defaut=langs, criteres_defaut=[]))

    session.commit()
    session.refresh(user)
    return user, created, motifs_added


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Bootstrap administrateur production Doxa Recrutement"
    )
    parser.add_argument("--email", default=os.environ.get("ADMIN_EMAIL", ""))
    parser.add_argument("--password", default=os.environ.get("ADMIN_PASSWORD", ""))
    parser.add_argument("--nom", default=os.environ.get("ADMIN_NOM", "Administrateur"))
    parser.add_argument("--prenom", default=os.environ.get("ADMIN_PRENOM", "Doxa"))
    args = parser.parse_args()

    if not args.email or len(args.password) < 10:
        print(
            "Erreur : fournissez --email / ADMIN_EMAIL et --password / ADMIN_PASSWORD "
            "(>= 10 caractères).",
            file=sys.stderr,
        )
        return 1

    engine = get_engine()
    with Session(engine) as session:
        user, created, motifs_added = bootstrap_production_admin(
            session,
            email=args.email,
            password=args.password,
            nom=args.nom,
            prenom=args.prenom,
        )
    status_label = "créé" if created else "déjà présent"
    print(
        f"Administrateur {user.email} {status_label} "
        f"(id={user.id}), {motifs_added} motif(s) ajouté(s)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
