"""Templates email HTML et texte brut (français, sans jargon interne — CDC §3.3).

Les 5 templates obligatoires :
1. Convocation entretien (offre, type, durée, lieu/lien, consignes, plages Option B + lien sécurisé)
2. Confirmation de créneau (récapitulatif date/heure unique — source de vérité)
3. Changement de plage / Report traité (annulation explicite ancien créneau + nouveau créneau)
4. Désistement évaluateur / Urgence (alerte anti-déplacement inutile + nouvelles plages proposées)
5. Changement d'étape / Décision finale (nom explicite de l'offre + statut lisible multi-offres)

Sécurité : toutes les chaînes dynamiques sont échappées avec `html.escape(..., quote=True)`
et les en-têtes (objet) sont nettoyés contre toute injection CRLF.
"""

import html
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from recrutement_api.modules.notifications.schemas import EmailSlotOption

_CONTROL_CHARS_RE = re.compile(r"[\r\n\x00-\x1f\x7f]+")

_FR_DAYS: tuple[str, ...] = (
    "lundi",
    "mardi",
    "mercredi",
    "jeudi",
    "vendredi",
    "samedi",
    "dimanche",
)
_FR_MONTHS: tuple[str, ...] = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)

INTERVIEW_TYPE_LABELS: dict[str, str] = {
    "rh": "Entretien RH",
    "technique": "Entretien technique",
    "manager": "Entretien avec le responsable d'équipe",
    "test": "Test pratique",
    "mise_en_situation": "Mise en situation professionnelle",
}

MODALITE_LABELS: dict[str, str] = {
    "presentiel": "En présentiel",
    "visio": "En visioconférence",
}

CANDIDATURE_STATUS_LABELS: dict[str, str] = {
    "RECUE": "Candidature reçue",
    "EN_ANALYSE": "Candidature en cours d'étude",
    "PRESELECTIONNEE": "Candidature présélectionnée",
    "ECARTEE": "Candidature non retenue",
    "ENTRETIEN_PLANIFIE": "Entretien planifié",
    "REPORT_A_TRAITER": "Demande de report en cours de traitement",
    "REPROGRAMME": "Entretien reprogrammé",
    "EVALUEE": "Évaluation terminée",
    "EN_DECISION": "En cours de décision finale",
    "RETENUE": "Candidature retenue",
    "NON_RETENUE": "Candidature non retenue",
}

_STATUS_DESCRIPTIONS: dict[str, str] = {
    "PRESELECTIONNEE": (
        "Bonne nouvelle : votre profil a été retenu pour la phase d'évaluation. "
        "Notre équipe vous contactera très prochainement avec des propositions de créneaux."
    ),
    "RETENUE": (
        "Félicitations ! Votre candidature a été retenue à l'issue du processus de recrutement. "
        "L'équipe RH prendra contact avec vous prochainement pour la suite."
    ),
    "NON_RETENUE": (
        "Après étude attentive de votre parcours, nous ne donnons malheureusement pas suite à "
        "votre candidature pour ce poste. Nous vous remercions sincèrement pour l'intérêt porté "
        "à Doxa."
    ),
    "ECARTEE": (
        "Après étude attentive de votre dossier, nous ne pouvons malheureusement pas retenir "
        "votre candidature pour ce poste. Nous vous remercions pour votre temps et votre intérêt."
    ),
    "ENTRETIEN_PLANIFIE": (
        "Votre entretien est désormais planifié. Vous pouvez consulter les détails pratiques "
        "dans votre espace candidat."
    ),
    "REPORT_A_TRAITER": (
        "Votre demande de report a bien été prise en compte. Notre équipe recherche de nouveaux "
        "créneaux adaptés."
    ),
    "REPROGRAMME": (
        "Votre entretien a été reprogrammé. Merci de consulter le nouveau créneau proposé."
    ),
    "EVALUEE": (
        "Vos entretiens sont terminés. Notre équipe finalise actuellement la synthèse de votre "
        "dossier."
    ),
    "EN_DECISION": (
        "Votre dossier est actuellement en phase de décision finale auprès de l'équipe de "
        "recrutement."
    ),
}

DEFAULT_CONSIGNES_PREPARATION = (
    "Merci de prévoir d'être disponible 5 à 10 minutes avant le début de l'entretien "
    "et de garder votre parcours à portée de main pour échanger sur vos réalisations."
)


@dataclass(frozen=True, slots=True)
class RenderedEmail:
    subject: str
    body_html: str
    body_text: str


def sanitize_header(value: str, *, max_length: int = 255) -> str:
    """Nettoie un champ d'en-tête SMTP (objet, nom) contre l'injection CRLF."""
    cleaned = _CONTROL_CHARS_RE.sub(" ", value).strip()
    return cleaned[:max_length]


def _esc(value: str) -> str:
    return html.escape(value, quote=True)


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def format_slot_fr(debut: datetime, fin: datetime) -> str:
    """Formate un créneau horaire en français lisible sans dépendance à la locale OS."""
    start = _to_utc(debut)
    end = _to_utc(fin)
    day_name = _FR_DAYS[start.weekday()]
    month_name = _FR_MONTHS[start.month - 1]
    if start.date() == end.date():
        return (
            f"{day_name} {start.day} {month_name} {start.year} "
            f"de {start.hour:02d}h{start.minute:02d} à {end.hour:02d}h{end.minute:02d} (UTC)"
        )
    end_day = _FR_DAYS[end.weekday()]
    end_month = _FR_MONTHS[end.month - 1]
    return (
        f"du {day_name} {start.day} {month_name} {start.year} "
        f"à {start.hour:02d}h{start.minute:02d} "
        f"au {end_day} {end.day} {end_month} {end.year} "
        f"à {end.hour:02d}h{end.minute:02d} (UTC)"
    )


def format_interview_type(raw_type: str) -> str:
    return INTERVIEW_TYPE_LABELS.get(raw_type.strip().lower(), "Entretien de recrutement")


def format_modalite(raw_modalite: str) -> str:
    return MODALITE_LABELS.get(raw_modalite.strip().lower(), "Entretien")


def format_candidature_status(raw_statut: str) -> str:
    key = raw_statut.strip().upper()
    return CANDIDATURE_STATUS_LABELS.get(key, "Mise à jour de votre candidature")


def _wrap_html(*, title: str, badge: str, badge_color: str, content_html: str) -> str:
    return (
        "<!DOCTYPE html>"
        '<html lang="fr">'
        "<head>"
        '<meta charset="utf-8" />'
        f"<title>{_esc(title)}</title>"
        "</head>"
        '<body style="margin:0;padding:24px;background-color:#f4f6f9;'
        "font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,Arial,sans-serif;"
        'color:#1f2937;line-height:1.6;">'
        '<div style="max-width:640px;margin:0 auto;background:#ffffff;border-radius:10px;'
        'border:1px solid #e5e7eb;overflow:hidden;">'
        '<div style="background:#0f172a;color:#ffffff;padding:20px 28px;">'
        '<div style="font-size:13px;letter-spacing:0.06em;text-transform:uppercase;'
        'opacity:0.8;">Doxa Recrutement</div>'
        f'<h1 style="margin:6px 0 0 0;font-size:20px;font-weight:600;">{_esc(title)}</h1>'
        "</div>"
        '<div style="padding:24px 28px;">'
        f'<div style="display:inline-block;padding:4px 10px;border-radius:999px;'
        f"background:{badge_color};color:#ffffff;font-size:12px;font-weight:600;"
        f'margin-bottom:16px;">{_esc(badge)}</div>'
        f"{content_html}"
        "</div>"
        '<div style="padding:16px 28px;background:#f9fafb;border-top:1px solid #e5e7eb;'
        'font-size:12px;color:#6b7280;">'
        "Cet email a été envoyé automatiquement par la plateforme Doxa Recrutement."
        "</div>"
        "</div>"
        "</body>"
        "</html>"
    )


def _render_slots_blocks(slots: Sequence[EmailSlotOption]) -> tuple[str, str]:
    if not slots:
        return "", ""
    html_items: list[str] = []
    text_lines: list[str] = []
    for idx, slot in enumerate(slots, start=1):
        label = format_slot_fr(slot.debut, slot.fin)
        tag = " (créneau principal proposé)" if slot.is_primary else ""
        html_items.append(
            f'<li style="margin:4px 0;"><strong>Plage {idx} :</strong> {_esc(label)}'
            f"{_esc(tag)}</li>"
        )
        text_lines.append(f"  - Plage {idx} : {label}{tag}")
    html_block = (
        '<div style="margin:16px 0;padding:14px 16px;background:#f8fafc;'
        'border:1px solid #e2e8f0;border-radius:8px;">'
        '<div style="font-weight:600;margin-bottom:8px;">Plages horaires proposées :</div>'
        f'<ul style="margin:0;padding-left:18px;">{"".join(html_items)}</ul>'
        "</div>"
    )
    text_block = "Plages horaires proposées :\n" + "\n".join(text_lines) + "\n"
    return html_block, text_block


def _render_cta_button(url: str | None, label: str) -> tuple[str, str]:
    if not url:
        return "", ""
    safe_url = _esc(url)
    html_cta = (
        '<div style="margin:22px 0;">'
        f'<a href="{safe_url}" style="display:inline-block;padding:12px 20px;'
        "background:#1d4ed8;color:#ffffff;text-decoration:none;border-radius:6px;"
        f'font-weight:600;">{_esc(label)}</a>'
        '<div style="margin-top:8px;font-size:12px;color:#6b7280;word-break:break-all;">'
        f"Si le bouton ne s'ouvre pas, copiez ce lien sécurisé : {safe_url}"
        "</div>"
        "</div>"
    )
    text_cta = f"{label} :\n{url}\n"
    return html_cta, text_cta


# ---------------------------------------------------------------------------
# Template 1 : Convocation entretien (CDC §3.3)
# ---------------------------------------------------------------------------


def render_convocation_entretien(
    *,
    recipient_name: str,
    offre_titre: str,
    type_entretien: str,
    duree_minutes: int,
    modalite: str,
    lieu_ou_lien: str,
    debut: datetime,
    fin: datetime,
    consignes_preparation: str | None = None,
    proposed_slots: Sequence[EmailSlotOption] = (),
    action_url: str | None = None,
    is_evaluator_copy: bool = False,
) -> RenderedEmail:
    type_label = format_interview_type(type_entretien)
    modalite_label = format_modalite(modalite)
    slot_label = format_slot_fr(debut, fin)
    consignes = (
        consignes_preparation.strip()
        if consignes_preparation and consignes_preparation.strip()
        else DEFAULT_CONSIGNES_PREPARATION
    )

    if is_evaluator_copy:
        subject = sanitize_header(f"Entretien planifié ({type_label}) — {offre_titre}")
        intro = (
            f"Vous avez été désigné(e) pour participer à l'étape « {type_label} » "
            f"pour le poste « {offre_titre} »."
        )
        badge = "Copie évaluateur"
    else:
        subject = sanitize_header(f"Convocation à votre {type_label} — {offre_titre}")
        intro = (
            f"Nous avons le plaisir de vous convier à l'étape « {type_label} » "
            f"dans le cadre de votre candidature au poste « {offre_titre} »."
        )
        badge = "Convocation entretien"

    slots_html, slots_text = _render_slots_blocks(proposed_slots)
    cta_html, cta_text = _render_cta_button(
        action_url,
        "Confirmer ou choisir une plage horaire",
    )

    content_html = (
        f"<p>Bonjour {_esc(recipient_name)},</p>"
        f"<p>{_esc(intro)}</p>"
        '<table style="width:100%;border-collapse:collapse;margin:16px 0;font-size:14px;">'
        f'<tr><td style="padding:8px 0;color:#6b7280;width:36%;">Poste concerné</td>'
        f'<td style="padding:8px 0;font-weight:600;">{_esc(offre_titre)}</td></tr>'
        f'<tr><td style="padding:8px 0;color:#6b7280;">Type d\'entretien</td>'
        f'<td style="padding:8px 0;font-weight:600;">{_esc(type_label)}</td></tr>'
        f'<tr><td style="padding:8px 0;color:#6b7280;">Date et heure proposées</td>'
        f'<td style="padding:8px 0;font-weight:600;">{_esc(slot_label)}</td></tr>'
        f'<tr><td style="padding:8px 0;color:#6b7280;">Durée prévue</td>'
        f'<td style="padding:8px 0;">{duree_minutes} minutes</td></tr>'
        f'<tr><td style="padding:8px 0;color:#6b7280;">Modalité</td>'
        f'<td style="padding:8px 0;">{_esc(modalite_label)}</td></tr>'
        f'<tr><td style="padding:8px 0;color:#6b7280;">Lieu / Lien visio</td>'
        f'<td style="padding:8px 0;">{_esc(lieu_ou_lien)}</td></tr>'
        "</table>"
        '<div style="margin:16px 0;padding:14px 16px;background:#eff6ff;'
        'border-left:4px solid #2563eb;border-radius:4px;">'
        '<div style="font-weight:600;margin-bottom:4px;">Consignes de préparation</div>'
        f"<div>{_esc(consignes)}</div>"
        "</div>"
        f"{slots_html}"
        f"{cta_html}"
        "<p>À très bientôt,<br/>L'équipe Doxa Recrutement</p>"
    )

    body_html = _wrap_html(
        title=f"{type_label} — {offre_titre}",
        badge=badge,
        badge_color="#1d4ed8",
        content_html=content_html,
    )
    body_text = (
        f"Bonjour {recipient_name},\n\n"
        f"{intro}\n\n"
        f"Poste concerné : {offre_titre}\n"
        f"Type d'entretien : {type_label}\n"
        f"Date et heure proposées : {slot_label}\n"
        f"Durée prévue : {duree_minutes} minutes\n"
        f"Modalité : {modalite_label}\n"
        f"Lieu / Lien visio : {lieu_ou_lien}\n\n"
        f"Consignes de préparation :\n{consignes}\n\n"
        f"{slots_text}"
        f"{cta_text}\n"
        "À très bientôt,\nL'équipe Doxa Recrutement\n"
    )
    return RenderedEmail(subject=subject, body_html=body_html, body_text=body_text)


# ---------------------------------------------------------------------------
# Template 2 : Confirmation de créneau (source de vérité unique — CDC §3.3)
# ---------------------------------------------------------------------------


def render_confirmation_creneau(
    *,
    recipient_name: str,
    offre_titre: str,
    type_entretien: str,
    duree_minutes: int,
    modalite: str,
    lieu_ou_lien: str,
    debut: datetime,
    fin: datetime,
    consignes_preparation: str | None = None,
) -> RenderedEmail:
    type_label = format_interview_type(type_entretien)
    modalite_label = format_modalite(modalite)
    slot_label = format_slot_fr(debut, fin)
    subject = sanitize_header(f"Confirmation de votre créneau d'entretien — {offre_titre}")

    consignes_html = ""
    consignes_text = ""
    if consignes_preparation and consignes_preparation.strip():
        consignes_html = (
            '<div style="margin:16px 0;padding:14px 16px;background:#f8fafc;'
            'border-left:4px solid #0f766e;border-radius:4px;">'
            '<div style="font-weight:600;margin-bottom:4px;">Rappel des consignes</div>'
            f"<div>{_esc(consignes_preparation.strip())}</div>"
            "</div>"
        )
        consignes_text = f"\nRappel des consignes :\n{consignes_preparation.strip()}\n"

    content_html = (
        f"<p>Bonjour {_esc(recipient_name)},</p>"
        f"<p>Votre créneau pour l'{_esc(type_label.lower())} relatif au poste "
        f"<strong>« {_esc(offre_titre)} »</strong> est officiellement confirmé.</p>"
        '<div style="margin:16px 0;padding:16px;background:#ecfdf5;'
        'border:1px solid #10b981;border-radius:8px;">'
        '<div style="font-size:12px;text-transform:uppercase;color:#047857;font-weight:700;">'
        "Créneau confirmé (référence unique)</div>"
        f'<div style="font-size:16px;font-weight:700;margin-top:4px;">{_esc(slot_label)}</div>'
        "</div>"
        '<table style="width:100%;border-collapse:collapse;margin:12px 0;font-size:14px;">'
        f'<tr><td style="padding:6px 0;color:#6b7280;width:36%;">Poste</td>'
        f'<td style="padding:6px 0;font-weight:600;">{_esc(offre_titre)}</td></tr>'
        f'<tr><td style="padding:6px 0;color:#6b7280;">Type d\'entretien</td>'
        f'<td style="padding:6px 0;">{_esc(type_label)}</td></tr>'
        f'<tr><td style="padding:6px 0;color:#6b7280;">Durée</td>'
        f'<td style="padding:6px 0;">{duree_minutes} minutes</td></tr>'
        f'<tr><td style="padding:6px 0;color:#6b7280;">Modalité</td>'
        f'<td style="padding:6px 0;">{_esc(modalite_label)}</td></tr>'
        f'<tr><td style="padding:6px 0;color:#6b7280;">Lieu / Lien visio</td>'
        f'<td style="padding:6px 0;">{_esc(lieu_ou_lien)}</td></tr>'
        "</table>"
        f"{consignes_html}"
        "<p>Cet email fait foi comme récapitulatif unique de votre rendez-vous.</p>"
        "<p>Bien cordialement,<br/>L'équipe Doxa Recrutement</p>"
    )

    body_html = _wrap_html(
        title=f"Créneau confirmé — {offre_titre}",
        badge="Créneau confirmé",
        badge_color="#059669",
        content_html=content_html,
    )
    body_text = (
        f"Bonjour {recipient_name},\n\n"
        f"Votre créneau pour l'{type_label.lower()} relatif au poste « {offre_titre} » "
        "est officiellement confirmé.\n\n"
        f"Créneau confirmé (référence unique) : {slot_label}\n"
        f"Poste : {offre_titre}\n"
        f"Type d'entretien : {type_label}\n"
        f"Durée : {duree_minutes} minutes\n"
        f"Modalité : {modalite_label}\n"
        f"Lieu / Lien visio : {lieu_ou_lien}\n"
        f"{consignes_text}\n"
        "Cet email fait foi comme récapitulatif unique de votre rendez-vous.\n\n"
        "Bien cordialement,\nL'équipe Doxa Recrutement\n"
    )
    return RenderedEmail(subject=subject, body_html=body_html, body_text=body_text)


# ---------------------------------------------------------------------------
# Template 3 : Changement de plage / Report traité (anti-quiproquo Sarah)
# ---------------------------------------------------------------------------


def render_changement_plage(
    *,
    recipient_name: str,
    offre_titre: str,
    type_entretien: str,
    duree_minutes: int,
    modalite: str,
    lieu_ou_lien: str,
    old_debut: datetime,
    old_fin: datetime,
    new_debut: datetime,
    new_fin: datetime,
    proposed_slots: Sequence[EmailSlotOption] = (),
    action_url: str | None = None,
    requires_confirmation: bool = False,
) -> RenderedEmail:
    type_label = format_interview_type(type_entretien)
    modalite_label = format_modalite(modalite)
    old_label = format_slot_fr(old_debut, old_fin)
    new_label = format_slot_fr(new_debut, new_fin)

    if requires_confirmation:
        subject = sanitize_header(f"Nouveau créneau proposé pour votre entretien — {offre_titre}")
        new_heading = "Nouveau créneau proposé"
        status_note = (
            "Merci de confirmer ce nouveau créneau ou de sélectionner une autre plage "
            "proposée via le lien sécurisé ci-dessous."
        )
    else:
        subject = sanitize_header(f"Modification confirmée de votre entretien — {offre_titre}")
        new_heading = "Nouveau créneau confirmé"
        status_note = (
            "Ce nouveau créneau remplace définitivement l'horaire précédent et fait désormais foi."
        )

    slots_html, slots_text = _render_slots_blocks(proposed_slots)
    cta_html, cta_text = _render_cta_button(
        action_url,
        "Confirmer ou choisir votre nouvelle plage",
    )

    content_html = (
        f"<p>Bonjour {_esc(recipient_name)},</p>"
        f"<p>Le changement d'horaire pour votre {_esc(type_label.lower())} "
        f"concernant le poste <strong>« {_esc(offre_titre)} »</strong> a bien été enregistré.</p>"
        '<div style="margin:14px 0;padding:14px 16px;background:#fef2f2;'
        'border:1px solid #fca5a5;border-radius:8px;">'
        '<div style="font-size:12px;text-transform:uppercase;color:#b91c1c;font-weight:700;">'
        "Ancien créneau annulé</div>"
        f'<div style="text-decoration:line-through;color:#7f1d1d;margin-top:4px;">'
        f"{_esc(old_label)}</div>"
        '<div style="font-size:13px;color:#991b1b;margin-top:4px;">'
        "Ce créneau est définitivement annulé et ne doit plus être pris en compte.</div>"
        "</div>"
        '<div style="margin:14px 0;padding:14px 16px;background:#ecfdf5;'
        'border:1px solid #10b981;border-radius:8px;">'
        f'<div style="font-size:12px;text-transform:uppercase;color:#047857;font-weight:700;">'
        f"{_esc(new_heading)}</div>"
        f'<div style="font-size:16px;font-weight:700;margin-top:4px;">{_esc(new_label)}</div>'
        "</div>"
        '<table style="width:100%;border-collapse:collapse;margin:12px 0;font-size:14px;">'
        f'<tr><td style="padding:6px 0;color:#6b7280;width:36%;">Poste</td>'
        f'<td style="padding:6px 0;font-weight:600;">{_esc(offre_titre)}</td></tr>'
        f'<tr><td style="padding:6px 0;color:#6b7280;">Type d\'entretien</td>'
        f'<td style="padding:6px 0;">{_esc(type_label)}</td></tr>'
        f'<tr><td style="padding:6px 0;color:#6b7280;">Durée</td>'
        f'<td style="padding:6px 0;">{duree_minutes} minutes</td></tr>'
        f'<tr><td style="padding:6px 0;color:#6b7280;">Modalité</td>'
        f'<td style="padding:6px 0;">{_esc(modalite_label)}</td></tr>'
        f'<tr><td style="padding:6px 0;color:#6b7280;">Lieu / Lien visio</td>'
        f'<td style="padding:6px 0;">{_esc(lieu_ou_lien)}</td></tr>'
        "</table>"
        f"<p>{_esc(status_note)}</p>"
        f"{slots_html}"
        f"{cta_html}"
        "<p>Bien cordialement,<br/>L'équipe Doxa Recrutement</p>"
    )

    body_html = _wrap_html(
        title=f"Report d'entretien traité — {offre_titre}",
        badge="Changement de créneau",
        badge_color="#0284c7",
        content_html=content_html,
    )
    body_text = (
        f"Bonjour {recipient_name},\n\n"
        f"Le changement d'horaire pour votre {type_label.lower()} concernant le poste "
        f"« {offre_titre} » a bien été enregistré.\n\n"
        f"ANCIEN CRÉNEAU ANNULÉ : {old_label}\n"
        "Ce créneau est définitivement annulé et ne doit plus être pris en compte.\n\n"
        f"{new_heading.upper()} : {new_label}\n\n"
        f"Poste : {offre_titre}\n"
        f"Type d'entretien : {type_label}\n"
        f"Durée : {duree_minutes} minutes\n"
        f"Modalité : {modalite_label}\n"
        f"Lieu / Lien visio : {lieu_ou_lien}\n\n"
        f"{status_note}\n\n"
        f"{slots_text}"
        f"{cta_text}"
        "Bien cordialement,\nL'équipe Doxa Recrutement\n"
    )
    return RenderedEmail(subject=subject, body_html=body_html, body_text=body_text)


# ---------------------------------------------------------------------------
# Template 4 : Désistement évaluateur / Urgence (anti-déplacement inutile Mehdi)
# ---------------------------------------------------------------------------


def render_desistement_urgence(
    *,
    recipient_name: str,
    offre_titre: str,
    type_entretien: str,
    old_debut: datetime,
    old_fin: datetime,
    proposed_slots: Sequence[EmailSlotOption] = (),
    action_url: str | None = None,
    is_cancelled_definitively: bool = False,
) -> RenderedEmail:
    type_label = format_interview_type(type_entretien)
    old_label = format_slot_fr(old_debut, old_fin)

    if is_cancelled_definitively:
        subject = sanitize_header(f"Important — Annulation de votre entretien ({offre_titre})")
        action_message = (
            "Votre entretien initialement prévu est annulé. Notre équipe recrutement "
            "reviendra vers vous très rapidement pour vous indiquer la suite."
        )
    else:
        subject = sanitize_header(f"Important — Report de votre entretien ({offre_titre})")
        action_message = (
            "Suite à un imprévu indépendant de notre volonté, nous devons reporter votre "
            "entretien afin de vous éviter tout déplacement ou attente inutile."
        )

    slots_html, slots_text = _render_slots_blocks(proposed_slots)
    if not proposed_slots and not is_cancelled_definitively:
        followup_html = (
            "<p><strong>Prochaine étape :</strong> de nouvelles plages horaires vont vous être "
            "proposées dans les plus brefs délais par email.</p>"
        )
        followup_text = (
            "Prochaine étape : de nouvelles plages horaires vont vous être proposées "
            "dans les plus brefs délais par email.\n"
        )
    else:
        followup_html = ""
        followup_text = ""

    cta_html, cta_text = _render_cta_button(
        action_url,
        "Choisir une nouvelle plage horaire",
    )

    content_html = (
        f"<p>Bonjour {_esc(recipient_name)},</p>"
        f"<p>{_esc(action_message)}</p>"
        '<div style="margin:16px 0;padding:16px;background:#fef2f2;'
        'border:2px solid #dc2626;border-radius:8px;">'
        '<div style="font-size:13px;text-transform:uppercase;color:#b91c1c;font-weight:700;">'
        "Alerte immédiate — Créneau annulé / reporté</div>"
        f'<div style="font-size:15px;font-weight:700;color:#7f1d1d;margin-top:6px;">'
        f"{_esc(type_label)} — {_esc(offre_titre)}</div>"
        f'<div style="margin-top:4px;color:#7f1d1d;">Ancien créneau : '
        f'<span style="text-decoration:line-through;">{_esc(old_label)}</span></div>'
        '<div style="margin-top:8px;font-weight:600;color:#991b1b;">'
        "Merci de ne pas vous déplacer ni vous connecter pour ce créneau.</div>"
        "</div>"
        f"{slots_html}"
        f"{followup_html}"
        f"{cta_html}"
        "<p>Nous vous prions de nous excuser pour la gêne occasionnée.<br/>"
        "L'équipe Doxa Recrutement</p>"
    )

    body_html = _wrap_html(
        title=f"Information urgente — {offre_titre}",
        badge="Alerte report / annulation",
        badge_color="#dc2626",
        content_html=content_html,
    )
    body_text = (
        f"Bonjour {recipient_name},\n\n"
        f"{action_message}\n\n"
        "ALERTE IMMÉDIATE — CRÉNEAU ANNULÉ / REPORTÉ\n"
        f"Poste : {offre_titre}\n"
        f"Type d'entretien : {type_label}\n"
        f"Ancien créneau annulé : {old_label}\n"
        "Merci de ne pas vous déplacer ni vous connecter pour ce créneau.\n\n"
        f"{slots_text}"
        f"{followup_text}"
        f"{cta_text}\n"
        "Nous vous prions de nous excuser pour la gêne occasionnée.\n"
        "L'équipe Doxa Recrutement\n"
    )
    return RenderedEmail(subject=subject, body_html=body_html, body_text=body_text)


# ---------------------------------------------------------------------------
# Template 5 : Changement d'étape / Décision finale (multi-candidatures Sarah)
# ---------------------------------------------------------------------------


def render_changement_etape_decision(
    *,
    recipient_name: str,
    offre_titre: str,
    nouveau_statut: str,
    message_complementaire: str | None = None,
    portal_url: str | None = None,
) -> RenderedEmail:
    statut_key = nouveau_statut.strip().upper()
    statut_label = format_candidature_status(statut_key)
    description = (
        message_complementaire.strip()
        if message_complementaire and message_complementaire.strip()
        else _STATUS_DESCRIPTIONS.get(
            statut_key,
            "Le statut de votre candidature a évolué. Consultez votre espace candidat "
            "pour en savoir plus.",
        )
    )

    badge_color = "#1d4ed8"
    if statut_key in {"RETENUE", "PRESELECTIONNEE"}:
        badge_color = "#059669"
    elif statut_key in {"NON_RETENUE", "ECARTEE"}:
        badge_color = "#4b5563"

    subject = sanitize_header(f"Mise à jour de votre candidature — {offre_titre}")
    cta_html, cta_text = _render_cta_button(portal_url, "Suivre mes candidatures")

    content_html = (
        f"<p>Bonjour {_esc(recipient_name)},</p>"
        f"<p>Voici une mise à jour concernant votre candidature pour l'offre "
        f"<strong>« {_esc(offre_titre)} »</strong> :</p>"
        '<div style="margin:16px 0;padding:16px;background:#f8fafc;'
        'border:1px solid #cbd5e1;border-radius:8px;">'
        f'<div style="font-size:13px;color:#475569;">Offre concernée : '
        f"<strong>{_esc(offre_titre)}</strong></div>"
        f'<div style="font-size:17px;font-weight:700;color:#0f172a;margin-top:6px;">'
        f"Nouveau statut : {_esc(statut_label)}</div>"
        "</div>"
        f"<p>{_esc(description)}</p>"
        f"{cta_html}"
        "<p>Bien cordialement,<br/>L'équipe Doxa Recrutement</p>"
    )

    body_html = _wrap_html(
        title=f"Suivi de candidature — {offre_titre}",
        badge=statut_label,
        badge_color=badge_color,
        content_html=content_html,
    )
    body_text = (
        f"Bonjour {recipient_name},\n\n"
        f"Voici une mise à jour concernant votre candidature pour l'offre « {offre_titre} » :\n\n"
        f"Offre concernée : {offre_titre}\n"
        f"Nouveau statut : {statut_label}\n\n"
        f"{description}\n\n"
        f"{cta_text}"
        "Bien cordialement,\nL'équipe Doxa Recrutement\n"
    )
    return RenderedEmail(subject=subject, body_html=body_html, body_text=body_text)


# ---------------------------------------------------------------------------
# Alerte interne : Report à traiter (évaluateur interne)
# ---------------------------------------------------------------------------


def render_report_a_traiter_interne(
    *,
    recipient_name: str,
    offre_titre: str,
    candidat_nom: str,
    old_debut: datetime,
    old_fin: datetime,
    raison: str | None = None,
) -> RenderedEmail:
    old_label = format_slot_fr(old_debut, old_fin)
    reason_text = (
        raison.strip()
        if raison and raison.strip()
        else "Aucune plage proposée ne convenait ou un évaluateur s'est désisté."
    )
    subject = sanitize_header(f"Action requise : report d'entretien à traiter — {offre_titre}")

    content_html = (
        f"<p>Bonjour {_esc(recipient_name)},</p>"
        f"<p>Un entretien pour l'offre <strong>« {_esc(offre_titre)} »</strong> "
        f"(candidat : <strong>{_esc(candidat_nom)}</strong>) nécessite une reprogrammation.</p>"
        '<div style="margin:14px 0;padding:14px 16px;background:#fffbeb;'
        'border:1px solid #f59e0b;border-radius:8px;">'
        f"<div><strong>Créneau impacté :</strong> {_esc(old_label)}</div>"
        f'<div style="margin-top:6px;"><strong>Précision :</strong> {_esc(reason_text)}</div>'
        "</div>"
        "<p>Merci de proposer de nouvelles plages depuis votre espace planning.</p>"
        "<p>L'équipe Doxa Recrutement</p>"
    )
    body_html = _wrap_html(
        title=f"Report à traiter — {offre_titre}",
        badge="Action requise",
        badge_color="#d97706",
        content_html=content_html,
    )
    body_text = (
        f"Bonjour {recipient_name},\n\n"
        f"Un entretien pour l'offre « {offre_titre} » (candidat : {candidat_nom}) "
        "nécessite une reprogrammation.\n\n"
        f"Créneau impacté : {old_label}\n"
        f"Précision : {reason_text}\n\n"
        "Merci de proposer de nouvelles plages depuis votre espace planning.\n"
        "L'équipe Doxa Recrutement\n"
    )
    return RenderedEmail(subject=subject, body_html=body_html, body_text=body_text)
