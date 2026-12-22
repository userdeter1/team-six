"""Module notifications : emails SMTP / Mailpit, 5 templates CDC §3.3 & idempotence (BE-09)."""

from recrutement_api.modules.notifications.models import (
    NotificationCanal,
    NotificationEventType,
    NotificationStatus,
)
from recrutement_api.modules.notifications.schemas import (
    EmailSlotOption,
    NotificationListRead,
    NotificationRead,
)
from recrutement_api.modules.notifications.service import (
    SmtpInterviewNotificationPort,
    build_candidate_interview_link,
    build_candidate_portal_link,
    dispatch_interview_notification_event,
    get_my_notification,
    list_my_notifications,
    send_changement_etape_decision_email,
    send_changement_plage_email,
    send_confirmation_creneau_email,
    send_convocation_entretien_email,
    send_desistement_urgence_email,
    send_email_notification,
)
from recrutement_api.modules.notifications.templates import (
    RenderedEmail,
    format_candidature_status,
    format_interview_type,
    format_modalite,
    format_slot_fr,
    render_changement_etape_decision,
    render_changement_plage,
    render_confirmation_creneau,
    render_convocation_entretien,
    render_desistement_urgence,
    render_report_a_traiter_interne,
)
from recrutement_api.modules.notifications.transport import (
    EmailTransport,
    SmtpEmailTransport,
    get_email_transport,
)

__all__ = [
    "EmailSlotOption",
    "EmailTransport",
    "NotificationCanal",
    "NotificationEventType",
    "NotificationListRead",
    "NotificationRead",
    "NotificationStatus",
    "RenderedEmail",
    "SmtpEmailTransport",
    "SmtpInterviewNotificationPort",
    "build_candidate_interview_link",
    "build_candidate_portal_link",
    "dispatch_interview_notification_event",
    "format_candidature_status",
    "format_interview_type",
    "format_modalite",
    "format_slot_fr",
    "get_email_transport",
    "get_my_notification",
    "list_my_notifications",
    "render_changement_etape_decision",
    "render_changement_plage",
    "render_confirmation_creneau",
    "render_convocation_entretien",
    "render_desistement_urgence",
    "render_report_a_traiter_interne",
    "send_changement_etape_decision_email",
    "send_changement_plage_email",
    "send_confirmation_creneau_email",
    "send_convocation_entretien_email",
    "send_desistement_urgence_email",
    "send_email_notification",
]
