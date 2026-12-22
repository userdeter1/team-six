"""Transport Email découplé via Protocol : Resend API (si RESEND_API_KEY) ou SMTP standard."""

import asyncio
import logging
import smtplib
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Protocol

import httpx

from recrutement_api.core.config import Settings, get_settings
from recrutement_api.modules.notifications.templates import sanitize_header

logger = logging.getLogger(__name__)
RESEND_API_URL = "https://api.resend.com/emails"


class EmailTransport(Protocol):
    """Contrat d'envoi Email (implémenté par Resend, SMTP, et mocké dans `pytest`)."""

    def send_email(
        self,
        *,
        recipient_email: str,
        subject: str,
        body_text: str,
        body_html: str,
    ) -> None: ...


class ResendEmailTransport:
    """Client HTTP pour l'API Resend (`POST https://api.resend.com/emails`)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings

    def _resolve_settings(self) -> Settings:
        return self._settings or get_settings()

    def send_email(
        self,
        *,
        recipient_email: str,
        subject: str,
        body_text: str,
        body_html: str,
    ) -> None:
        cfg = self._resolve_settings()
        api_key = cfg.resend_api_key.strip()
        if not api_key:
            raise RuntimeError("RESEND_API_KEY est vide.")

        safe_recipient = sanitize_header(recipient_email, max_length=320)
        safe_subject = sanitize_header(subject, max_length=255)
        raw_sender = cfg.resend_from_email.strip()
        placeholder_domains = ("votre-domaine.com", "example.com", "doxa.local")
        if not raw_sender or any(dom in raw_sender.lower() for dom in placeholder_domains):
            sender = f"{cfg.smtp_from_name} <onboarding@resend.dev>"
        else:
            sender = raw_sender

        response = httpx.post(
            RESEND_API_URL,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "from": sender,
                "to": [safe_recipient],
                "subject": safe_subject,
                "html": body_html,
                "text": body_text,
            },
            timeout=max(10.0, cfg.smtp_timeout_seconds),
        )
        if response.status_code >= 400:
            detail = response.text[:300]
            try:
                payload = response.json()
                if isinstance(payload, dict) and isinstance(payload.get("message"), str):
                    detail = payload["message"]
            except ValueError:
                logger.debug("Réponse d'erreur Resend non JSON (HTTP %s).", response.status_code)
            if response.status_code == 403 and (
                "only send testing emails" in detail.lower() or "not verified" in detail.lower()
            ):
                raise RuntimeError(
                    "Resend est en mode sandbox (domaine non vérifié : l'expéditeur "
                    "onboarding@resend.dev ne peut livrer qu'à l'adresse propriétaire du compte "
                    "Resend). Pour livrer à tous les collaborateurs, vérifiez un domaine sur "
                    "resend.com/domains (RESEND_FROM_EMAIL) ou configurez un relais SMTP "
                    "(ex. Gmail App Password via SMTP_HOST=smtp.gmail.com, SMTP_PORT=587, "
                    "SMTP_USE_TLS=true, SMTP_USER, SMTP_PASSWORD)."
                )
            raise RuntimeError(f"Resend HTTP {response.status_code} : {detail}")


class SmtpEmailTransport:
    """Client SMTP standard (stdlib `smtplib`) compatible SMTP TLS/SSL prod et local."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings

    def _resolve_settings(self) -> Settings:
        return self._settings or get_settings()

    def build_message(
        self,
        *,
        recipient_email: str,
        subject: str,
        body_text: str,
        body_html: str,
    ) -> EmailMessage:
        cfg = self._resolve_settings()
        safe_recipient = sanitize_header(recipient_email, max_length=320)
        safe_subject = sanitize_header(subject, max_length=255)
        raw_from = cfg.smtp_from_email.strip()
        if (not raw_from or raw_from.endswith(".local")) and "@" in cfg.smtp_user:
            raw_from = cfg.smtp_user.strip()
        safe_from_email = sanitize_header(raw_from, max_length=320)
        safe_from_name = sanitize_header(cfg.smtp_from_name, max_length=120)

        msg = EmailMessage()
        msg["From"] = formataddr((safe_from_name, safe_from_email))
        msg["To"] = safe_recipient
        msg["Subject"] = safe_subject
        msg["Date"] = formatdate(localtime=False)
        msg["Message-ID"] = make_msgid(domain="doxa.local")
        msg.set_content(body_text, subtype="plain", charset="utf-8")
        msg.add_alternative(body_html, subtype="html", charset="utf-8")
        return msg

    def send_email(
        self,
        *,
        recipient_email: str,
        subject: str,
        body_text: str,
        body_html: str,
    ) -> None:
        cfg = self._resolve_settings()
        message = self.build_message(
            recipient_email=recipient_email,
            subject=subject,
            body_text=body_text,
            body_html=body_html,
        )

        smtp_user = cfg.smtp_user.strip()
        smtp_password = (
            cfg.smtp_password.replace(" ", "")
            if "gmail.com" in cfg.smtp_host.lower()
            else cfg.smtp_password
        )

        if cfg.smtp_use_ssl:
            with smtplib.SMTP_SSL(
                host=cfg.smtp_host,
                port=cfg.smtp_port,
                timeout=cfg.smtp_timeout_seconds,
            ) as client:
                if smtp_user:
                    client.login(smtp_user, smtp_password)
                client.send_message(message)
            return

        with smtplib.SMTP(
            host=cfg.smtp_host,
            port=cfg.smtp_port,
            timeout=cfg.smtp_timeout_seconds,
        ) as client:
            if cfg.smtp_use_tls:
                client.ehlo()
                client.starttls()
                client.ehlo()
            if smtp_user:
                client.login(smtp_user, smtp_password)
            client.send_message(message)

    async def send_email_async(
        self,
        *,
        recipient_email: str,
        subject: str,
        body_text: str,
        body_html: str,
    ) -> None:
        """Exécute l'envoi SMTP dans un thread dédié sans bloquer la boucle asyncio."""
        await asyncio.to_thread(
            self.send_email,
            recipient_email=recipient_email,
            subject=subject,
            body_text=body_text,
            body_html=body_html,
        )


class AutoEmailTransport:
    """Sélectionne automatiquement Resend (si `RESEND_API_KEY` est définie) sinon SMTP."""

    def __init__(self) -> None:
        self._resend = ResendEmailTransport()
        self._smtp = SmtpEmailTransport()

    def send_email(
        self,
        *,
        recipient_email: str,
        subject: str,
        body_text: str,
        body_html: str,
    ) -> None:
        cfg = get_settings()
        has_smtp = bool(cfg.smtp_host.strip())
        has_authenticated_smtp = (
            has_smtp and bool(cfg.smtp_user.strip()) and bool(cfg.smtp_password.strip())
        )
        has_resend = bool(cfg.resend_api_key.strip()) and cfg.app_env != "test"

        # Si un relais SMTP authentifié (ex. Gmail, Brevo, Office365) est configuré,
        # il est prioritaire car il délivre vers n'importe quel destinataire sans limite sandbox.
        if has_authenticated_smtp and cfg.app_env != "test":
            self._smtp.send_email(
                recipient_email=recipient_email,
                subject=subject,
                body_text=body_text,
                body_html=body_html,
            )
            return

        if has_resend:
            try:
                self._resend.send_email(
                    recipient_email=recipient_email,
                    subject=subject,
                    body_text=body_text,
                    body_html=body_html,
                )
                return
            except Exception:
                if has_smtp:
                    logger.warning(
                        "Resend indisponible/restreint pour %s — bascule automatique vers SMTP.",
                        recipient_email,
                    )
                    self._smtp.send_email(
                        recipient_email=recipient_email,
                        subject=subject,
                        body_text=body_text,
                        body_html=body_html,
                    )
                    return
                raise

        self._smtp.send_email(
            recipient_email=recipient_email,
            subject=subject,
            body_text=body_text,
            body_html=body_html,
        )


_DEFAULT_EMAIL_TRANSPORT: EmailTransport = AutoEmailTransport()


def get_email_transport() -> EmailTransport:
    return _DEFAULT_EMAIL_TRANSPORT
