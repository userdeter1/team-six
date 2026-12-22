"""Logique métier d'authentification production (argon2id, JWT, refresh, reset MDP & admin)."""

import html
import logging
import secrets
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from fastapi import status
from sqlalchemy import func, or_
from sqlmodel import Session, col, select

from recrutement_api.core.config import Settings
from recrutement_api.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    password_needs_rehash,
    verify_dummy_password,
    verify_password,
)
from recrutement_api.modules.auth.models import (
    PasswordResetToken,
    RefreshToken,
    User,
    UserRole,
    utcnow,
)
from recrutement_api.modules.auth.schemas import (
    AdminResetPasswordResponse,
    AdminUserCreate,
    AdminUserCreatedRead,
    AdminUserListRead,
    AdminUserUpdate,
    AuthenticatedUser,
    UserRead,
    UserSummary,
)

logger = logging.getLogger(__name__)
PASSWORD_RESET_EXPIRE_MINUTES = 30
TRANSVERSE_NO_DEPARTMENT_ROLES: frozenset[UserRole] = frozenset({UserRole.DRH, UserRole.ADMIN})
ROLE_LABELS_FR: dict[UserRole, str] = {
    UserRole.MANAGER: "Manager",
    UserRole.DRH: "DRH",
    UserRole.RECRUTEUR: "Recruteur",
    UserRole.EVALUATEUR_INTERNE: "Évaluateur interne",
    UserRole.EVALUATEUR: "Évaluateur opérationnel",
    UserRole.CANDIDAT: "Candidat",
    UserRole.ADMIN: "Administrateur",
}


class AuthError(Exception):
    def __init__(self, message: str, *, code: str, status_code: int) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class InvalidCredentialsError(AuthError):
    def __init__(self) -> None:
        super().__init__(
            "Identifiants invalides.",
            code="INVALID_CREDENTIALS",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )


class InvalidRefreshTokenError(AuthError):
    def __init__(self) -> None:
        super().__init__(
            "Session expirée ou invalide.",
            code="INVALID_REFRESH_TOKEN",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )


class InvalidResetTokenError(AuthError):
    def __init__(self) -> None:
        super().__init__(
            "Lien de réinitialisation invalide ou expiré.",
            code="INVALID_RESET_TOKEN",
            status_code=status.HTTP_400_BAD_REQUEST,
        )


class UserConflictError(AuthError):
    def __init__(self, message: str = "Un compte existe déjà avec cette adresse email.") -> None:
        super().__init__(
            message,
            code="USER_EMAIL_CONFLICT",
            status_code=status.HTTP_409_CONFLICT,
        )


class UserNotFoundError(AuthError):
    def __init__(self, user_id: int) -> None:
        super().__init__(
            f"Utilisateur #{user_id} introuvable.",
            code="USER_NOT_FOUND",
            status_code=status.HTTP_404_NOT_FOUND,
        )


class AdminForbiddenError(AuthError):
    def __init__(self, message: str) -> None:
        super().__init__(
            message,
            code="ADMIN_FORBIDDEN",
            status_code=status.HTTP_403_FORBIDDEN,
        )


def _require_user_id(user_id: int | None) -> int:
    if user_id is None:
        raise RuntimeError("Identifiant utilisateur manquant après persistance.")
    return user_id


def normalize_email(email: str) -> str:
    return email.strip().lower()


def to_authenticated_user(user: User) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=_require_user_id(user.id),
        email=user.email,
        nom=user.nom,
        prenom=user.prenom,
        role=UserRole(user.role),
        department_id=user.department_id,
        actif=user.actif,
    )


def to_user_read(user: User) -> UserRead:
    return UserRead(
        id=_require_user_id(user.id),
        email=user.email,
        nom=user.nom,
        prenom=user.prenom,
        role=UserRole(user.role),
        department_id=user.department_id,
        actif=user.actif,
        created_at=user.created_at,
    )


def to_user_summary(user: User) -> UserSummary:
    return UserSummary(
        id=_require_user_id(user.id),
        email=user.email,
        nom=user.nom,
        prenom=user.prenom,
        role=UserRole(user.role),
        department_id=user.department_id,
    )


def get_active_user(session: Session, user_id: int) -> User | None:
    user = session.get(User, user_id)
    if user is None or not user.actif:
        return None
    return user


def get_or_create_candidate_user(
    session: Session,
    *,
    email: str,
    nom: str,
    prenom: str,
) -> UserSummary:
    """Service public utilisé lors d'une candidature pour associer un compte candidat."""
    normalized = normalize_email(email)
    existing = session.exec(select(User).where(User.email == normalized)).first()
    if existing is not None:
        return to_user_summary(existing)

    # Mot de passe aléatoire fort non communiqué ; le candidat peut l'activer par reset-password.
    user = User(
        email=normalized,
        nom=nom.strip(),
        prenom=prenom.strip(),
        role=UserRole.CANDIDAT.value,
        department_id=None,
        password_hash=hash_password(secrets.token_urlsafe(32)),
        actif=True,
    )
    session.add(user)
    session.flush()
    return to_user_summary(user)


def list_active_users_by_ids(
    session: Session,
    user_ids: Sequence[int],
    *,
    roles: Sequence[UserRole] | None = None,
) -> list[UserSummary]:
    """Service public utilisé par `organisation` pour éviter tout import de `auth.models`."""
    if not user_ids:
        return []
    stmt = select(User).where(col(User.id).in_(list(user_ids)), col(User.actif).is_(True))
    if roles:
        stmt = stmt.where(col(User.role).in_([role.value for role in roles]))
    stmt = stmt.order_by(col(User.nom), col(User.prenom), col(User.id))
    return [to_user_summary(user) for user in session.exec(stmt).all()]


def list_active_users_by_roles(
    session: Session,
    roles: Sequence[UserRole],
) -> list[UserSummary]:
    """Liste tous les utilisateurs actifs portant l'un des rôles demandés (sans import croisé)."""
    if not roles:
        return []
    stmt = (
        select(User)
        .where(
            col(User.actif).is_(True),
            col(User.role).in_([role.value for role in roles]),
        )
        .order_by(col(User.nom), col(User.prenom), col(User.id))
    )
    return [to_user_summary(user) for user in session.exec(stmt).all()]


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def register_candidate_user(
    session: Session,
    *,
    email: str,
    nom: str,
    prenom: str,
    password: str,
) -> User:
    """Crée un compte autonome avec rôle strictement figé à `UserRole.CANDIDAT`."""
    normalized = normalize_email(email)
    existing = session.exec(select(User).where(User.email == normalized)).first()
    if existing is not None:
        raise AuthError(
            "Un compte existe déjà avec cette adresse email. "
            "Connectez-vous ou utilisez « Mot de passe oublié ».",
            code="EMAIL_ALREADY_EXISTS",
            status_code=409,
        )

    user = User(
        email=normalized,
        password_hash=hash_password(password),
        nom=nom.strip(),
        prenom=prenom.strip(),
        role=UserRole.CANDIDAT.value,
        department_id=None,
        actif=True,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def authenticate_user(session: Session, email: str, password: str) -> User:
    normalized = normalize_email(email)
    user = session.exec(select(User).where(User.email == normalized)).first()
    if user is None:
        verify_dummy_password(password)
        raise InvalidCredentialsError()

    if not verify_password(password, user.password_hash):
        raise InvalidCredentialsError()

    if not user.actif:
        raise InvalidCredentialsError()

    # Mise à niveau transparente du hachage si les paramètres argon2id évoluent.
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
        session.add(user)
        session.commit()
        session.refresh(user)

    return user


def _persist_refresh_token(
    session: Session,
    *,
    user_id: int,
    settings: Settings,
    now: datetime,
) -> tuple[str, datetime]:
    raw_token, token_hash = generate_refresh_token()
    expires_at = now + timedelta(days=settings.jwt_refresh_token_expire_days)
    session.add(
        RefreshToken(
            user_id=user_id,
            token_hash=token_hash,
            expires_at=expires_at,
            created_at=now,
        )
    )
    return raw_token, expires_at


def issue_session_tokens(
    session: Session,
    user: User,
    settings: Settings,
) -> tuple[str, str, int]:
    """Émet un JWT d'accès (15 min) + un refresh token (7j) persisté haché en SHA-256."""
    now = utcnow()
    user_id = _require_user_id(user.id)
    access_token, _ = create_access_token(
        user_id=user_id,
        role=user.role,
        settings=settings,
        now=now,
    )
    raw_refresh_token, _ = _persist_refresh_token(
        session,
        user_id=user_id,
        settings=settings,
        now=now,
    )
    session.commit()
    return access_token, raw_refresh_token, settings.jwt_access_token_expire_minutes * 60


def _revoke_all_user_tokens(session: Session, user_id: int, revoked_at: datetime) -> None:
    active_tokens = session.exec(
        select(RefreshToken).where(
            RefreshToken.user_id == user_id,
            col(RefreshToken.revoked_at).is_(None),
        )
    ).all()
    for token in active_tokens:
        token.revoked_at = revoked_at
        session.add(token)


def rotate_refresh_token(
    session: Session,
    raw_refresh_token: str | None,
    settings: Settings,
) -> tuple[User, str, str, int]:
    """Effectue la rotation du refresh token ; révoque tout en cas de réutilisation."""
    if not raw_refresh_token:
        raise InvalidRefreshTokenError()

    token_hash = hash_refresh_token(raw_refresh_token)
    now = utcnow()

    stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
    stored = session.exec(stmt).first()
    if stored is None:
        raise InvalidRefreshTokenError()

    if stored.revoked_at is not None:
        _revoke_all_user_tokens(session, stored.user_id, now)
        session.commit()
        raise InvalidRefreshTokenError()

    if _ensure_utc(stored.expires_at) <= now:
        stored.revoked_at = now
        session.add(stored)
        session.commit()
        raise InvalidRefreshTokenError()

    user = get_active_user(session, stored.user_id)
    if user is None:
        stored.revoked_at = now
        session.add(stored)
        session.commit()
        raise InvalidRefreshTokenError()

    stored.revoked_at = now
    session.add(stored)

    user_id = _require_user_id(user.id)
    access_token, _ = create_access_token(
        user_id=user_id,
        role=user.role,
        settings=settings,
        now=now,
    )
    new_raw_refresh, _ = _persist_refresh_token(
        session,
        user_id=user_id,
        settings=settings,
        now=now,
    )
    session.commit()
    return user, access_token, new_raw_refresh, settings.jwt_access_token_expire_minutes * 60


def revoke_refresh_token(session: Session, raw_refresh_token: str | None) -> None:
    if not raw_refresh_token:
        return
    token_hash = hash_refresh_token(raw_refresh_token)
    stored = session.exec(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
    ).first()
    if stored is not None and stored.revoked_at is None:
        stored.revoked_at = utcnow()
        session.add(stored)
        session.commit()


def change_user_password(
    session: Session,
    *,
    user_id: int,
    current_password: str,
    new_password: str,
) -> None:
    user = get_active_user(session, user_id)
    if user is None or not verify_password(current_password, user.password_hash):
        raise InvalidCredentialsError()

    now = utcnow()
    user.password_hash = hash_password(new_password)
    session.add(user)
    _revoke_all_user_tokens(session, user_id, now)
    session.commit()


def _send_password_reset_email(
    *,
    recipient_email: str,
    prenom: str,
    raw_token: str,
    settings: Settings,
    is_invitation: bool = False,
) -> tuple[bool, str | None, str]:
    """Envoie l'email de réinitialisation ou d'activation via Resend ou SMTP."""
    from recrutement_api.modules.notifications.transport import get_email_transport

    base_url = settings.app_public_base_url.rstrip("/")
    reset_url = f"{base_url}/reset-password/{raw_token}"
    safe_name = html.escape(prenom or "Utilisateur")
    safe_url = html.escape(reset_url)

    if is_invitation:
        subject = "Bienvenue sur Doxa Recrutement — Activez votre compte"
        body_text = (
            f"Bonjour {prenom},\n\n"
            "Votre compte Doxa Recrutement a été créé.\n"
            "Définissez votre mot de passe via ce lien "
            f"(valide {PASSWORD_RESET_EXPIRE_MINUTES} min) :\n"
            f"{reset_url}\n\n"
            "Si vous n'êtes pas à l'origine de cette demande, ignorez ce message.\n"
        )
        body_html = (
            f"<p>Bonjour {safe_name},</p>"
            "<p>Votre compte <strong>Doxa Recrutement</strong> a été créé.</p>"
            f'<p><a href="{safe_url}">Définir mon mot de passe</a> '
            f"(lien valide {PASSWORD_RESET_EXPIRE_MINUTES} minutes).</p>"
        )
    else:
        subject = "Doxa Recrutement — Réinitialisation de votre mot de passe"
        body_text = (
            f"Bonjour {prenom},\n\n"
            "Une réinitialisation de votre mot de passe a été demandée.\n"
            f"Utilisez ce lien sécurisé (valide {PASSWORD_RESET_EXPIRE_MINUTES} min) :\n"
            f"{reset_url}\n\n"
            "Si vous n'êtes pas à l'origine de cette demande, ignorez simplement cet email.\n"
        )
        body_html = (
            f"<p>Bonjour {safe_name},</p>"
            "<p>Une réinitialisation de votre mot de passe Doxa Recrutement a été demandée.</p>"
            f'<p><a href="{safe_url}">Réinitialiser mon mot de passe</a> '
            f"(lien valide {PASSWORD_RESET_EXPIRE_MINUTES} minutes).</p>"
        )

    try:
        get_email_transport().send_email(
            recipient_email=recipient_email,
            subject=subject,
            body_text=body_text,
            body_html=body_html,
        )
        return True, None, reset_url
    except Exception as exc:
        logger.warning(
            "Échec d'envoi pour l'email de réinitialisation de %s : %s",
            recipient_email,
            exc,
            exc_info=True,
        )
        return False, str(exc), reset_url


def _issue_password_reset_token(
    session: Session,
    *,
    user: User,
    settings: Settings,
    is_invitation: bool = False,
) -> tuple[bool, str | None, str]:
    now = utcnow()
    user_id = _require_user_id(user.id)
    raw_token, token_hash = generate_refresh_token()
    expires_at = now + timedelta(minutes=PASSWORD_RESET_EXPIRE_MINUTES)
    session.add(
        PasswordResetToken(
            user_id=user_id,
            token_hash=token_hash,
            expires_at=expires_at,
            created_at=now,
        )
    )
    session.commit()
    return _send_password_reset_email(
        recipient_email=user.email,
        prenom=user.prenom,
        raw_token=raw_token,
        settings=settings,
        is_invitation=is_invitation,
    )


def request_password_reset(session: Session, *, email: str, settings: Settings) -> None:
    """Ne révèle jamais si l'adresse email existe en base (anti-énumération)."""
    normalized = normalize_email(email)
    user = session.exec(select(User).where(User.email == normalized)).first()
    if user is None or not user.actif:
        return
    _issue_password_reset_token(session, user=user, settings=settings, is_invitation=False)


def confirm_password_reset(session: Session, *, raw_token: str, new_password: str) -> None:
    token_hash = hash_refresh_token(raw_token.strip())
    now = utcnow()
    stored = session.exec(
        select(PasswordResetToken)
        .where(PasswordResetToken.token_hash == token_hash)
        .with_for_update()
    ).first()
    if stored is None or stored.used_at is not None or _ensure_utc(stored.expires_at) <= now:
        raise InvalidResetTokenError()

    user = get_active_user(session, stored.user_id)
    if user is None:
        raise InvalidResetTokenError()

    stored.used_at = now
    user.password_hash = hash_password(new_password)
    session.add(stored)
    session.add(user)
    _revoke_all_user_tokens(session, stored.user_id, now)
    session.commit()


# ---------------------------------------------------------------------------
# Administration des comptes (Admin / DRH)
# ---------------------------------------------------------------------------


def list_users_admin(
    session: Session,
    *,
    q: str | None = None,
    role: UserRole | None = None,
    actif: bool | None = None,
    department_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> AdminUserListRead:
    stmt = select(User)
    count_stmt = select(func.count()).select_from(User)

    if q and q.strip():
        pattern = f"%{q.strip()}%"
        cond = or_(
            col(User.email).ilike(pattern),
            col(User.nom).ilike(pattern),
            col(User.prenom).ilike(pattern),
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if role is not None:
        stmt = stmt.where(User.role == role.value)
        count_stmt = count_stmt.where(User.role == role.value)
    if actif is not None:
        stmt = stmt.where(col(User.actif).is_(actif))
        count_stmt = count_stmt.where(col(User.actif).is_(actif))
    if department_id is not None:
        stmt = stmt.where(User.department_id == department_id)
        count_stmt = count_stmt.where(User.department_id == department_id)

    total = int(session.exec(count_stmt).one())
    rows = session.exec(
        stmt.order_by(col(User.created_at).desc(), col(User.id).desc()).limit(limit).offset(offset)
    ).all()
    return AdminUserListRead(
        items=[to_user_read(u) for u in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def _generate_temporary_password() -> str:
    """Génère un mot de passe temporaire lisible et conforme (>= 12 car., lettres + chiffres)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
    body = "".join(secrets.choice(alphabet) for _ in range(10))
    return f"Dx{body}9!"


def _send_welcome_credentials_email(
    *,
    recipient_email: str,
    prenom: str,
    role_label: str,
    temporary_password: str,
    settings: Settings,
) -> tuple[bool, str | None]:
    """Envoie les identifiants initiaux (email + mot de passe) via Resend ou SMTP."""
    from recrutement_api.modules.notifications.transport import get_email_transport

    base_url = settings.app_public_base_url.rstrip("/")
    login_url = f"{base_url}/login"
    safe_name = html.escape(prenom or "Collaborateur")
    safe_email = html.escape(recipient_email)
    safe_pwd = html.escape(temporary_password)
    safe_role = html.escape(role_label)
    safe_url = html.escape(login_url)

    subject = "Bienvenue sur Doxa Recrutement — Vos identifiants de connexion"
    body_text = (
        f"Bonjour {prenom},\n\n"
        f"Votre compte Doxa Recrutement (rôle : {role_label}) a été créé.\n\n"
        f"Adresse email : {recipient_email}\n"
        f"Mot de passe temporaire : {temporary_password}\n"
        f"Connexion : {login_url}\n\n"
        "Par sécurité, nous vous invitons à modifier ce mot de passe après votre première "
        "connexion (en cliquant sur votre profil en bas à gauche -> Sécurité du compte).\n"
    )
    body_html = (
        f"<div style='font-family:Arial,sans-serif;max-width:560px;margin:0 auto;color:#111827'>"
        f"<h2 style='margin-bottom:8px'>Bienvenue sur Doxa Recrutement</h2>"
        f"<p>Bonjour {safe_name},</p>"
        f"<p>Votre compte collaborateur (<strong>{safe_role}</strong>) a été activé.</p>"
        "<div style='background:#f3f4f6;border:1px solid #e5e7eb;border-radius:8px;"
        "padding:14px 16px;margin:16px 0'>"
        f"<p style='margin:0 0 6px'><strong>Email :</strong> {safe_email}</p>"
        f"<p style='margin:0'><strong>Mot de passe :</strong> "
        f"<code style='font-size:15px;background:#fff;padding:2px 6px;border-radius:4px'>"
        f"{safe_pwd}</code></p>"
        "</div>"
        f"<p><a href='{safe_url}' style='display:inline-block;background:#111827;color:#fff;"
        "padding:10px 16px;border-radius:6px;text-decoration:none;font-weight:600'>"
        "Se connecter à la plateforme</a></p>"
        "<p style='font-size:13px;color:#4b5563'>Pensez à modifier votre mot de passe dès votre "
        "première connexion depuis votre profil (Sécurité du compte).</p>"
        "</div>"
    )

    try:
        get_email_transport().send_email(
            recipient_email=recipient_email,
            subject=subject,
            body_text=body_text,
            body_html=body_html,
        )
        return True, None
    except Exception as exc:
        logger.warning(
            "Échec d'envoi de l'email d'identifiants à %s : %s",
            recipient_email,
            exc,
            exc_info=True,
        )
        return False, str(exc)


def create_user_admin(
    session: Session,
    *,
    actor: AuthenticatedUser,
    payload: AdminUserCreate,
    settings: Settings,
) -> AdminUserCreatedRead:
    if payload.role == UserRole.ADMIN and actor.role != UserRole.ADMIN:
        raise AdminForbiddenError("Seul un administrateur peut créer un compte administrateur.")

    normalized = normalize_email(payload.email)
    if session.exec(select(User).where(User.email == normalized)).first() is not None:
        raise UserConflictError()

    resolved_dept_id: int | None = None
    if payload.role not in TRANSVERSE_NO_DEPARTMENT_ROLES:
        resolved_dept_id = payload.department_id
        if resolved_dept_id is None and payload.department_name and payload.department_name.strip():
            from recrutement_api.modules.organisation.service import (
                get_or_create_department_by_name,
            )

            resolved_dept_id = get_or_create_department_by_name(session, payload.department_name)

    raw_password = payload.password or _generate_temporary_password()
    user = User(
        email=normalized,
        nom=payload.nom.strip(),
        prenom=payload.prenom.strip(),
        role=payload.role.value,
        department_id=resolved_dept_id,
        password_hash=hash_password(raw_password),
        actif=True,
    )
    session.add(user)
    session.commit()
    session.refresh(user)

    email_sent = False
    email_error: str | None = None
    if payload.send_invitation_email:
        email_sent, email_error = _send_welcome_credentials_email(
            recipient_email=user.email,
            prenom=user.prenom,
            role_label=ROLE_LABELS_FR.get(payload.role, payload.role.value),
            temporary_password=raw_password,
            settings=settings,
        )

    base = to_user_read(user)
    return AdminUserCreatedRead(
        **base.model_dump(),
        email_sent=email_sent,
        email_error=email_error,
        temporary_password=None if email_sent else raw_password,
    )


def update_user_admin(
    session: Session,
    *,
    actor: AuthenticatedUser,
    user_id: int,
    payload: AdminUserUpdate,
) -> UserRead:
    user = session.get(User, user_id)
    if user is None:
        raise UserNotFoundError(user_id)

    if (
        user.role == UserRole.ADMIN.value or payload.role == UserRole.ADMIN
    ) and actor.role != UserRole.ADMIN:
        raise AdminForbiddenError("Seul un administrateur peut modifier un compte administrateur.")

    if user_id == actor.id:
        if payload.actif is False:
            raise AdminForbiddenError("Vous ne pouvez pas désactiver votre propre compte.")
        if payload.role is not None and payload.role != actor.role:
            raise AdminForbiddenError("Vous ne pouvez pas modifier votre propre rôle.")

    if payload.nom is not None:
        user.nom = payload.nom.strip()
    if payload.prenom is not None:
        user.prenom = payload.prenom.strip()
    if payload.role is not None:
        user.role = payload.role.value
    effective_role = UserRole(user.role)
    if effective_role in TRANSVERSE_NO_DEPARTMENT_ROLES or payload.clear_department:
        user.department_id = None
    elif payload.department_id is not None:
        user.department_id = payload.department_id
    if payload.actif is not None:
        user.actif = payload.actif
        if not payload.actif:
            _revoke_all_user_tokens(session, user_id, utcnow())

    session.add(user)
    session.commit()
    session.refresh(user)
    return to_user_read(user)


def admin_trigger_password_reset(
    session: Session,
    *,
    actor: AuthenticatedUser,
    user_id: int,
    settings: Settings,
) -> AdminResetPasswordResponse:
    user = session.get(User, user_id)
    if user is None:
        raise UserNotFoundError(user_id)
    if user.role == UserRole.ADMIN.value and actor.role != UserRole.ADMIN:
        raise AdminForbiddenError(
            "Seul un administrateur peut réinitialiser le mot de passe d'un administrateur."
        )
    email_sent, email_error, reset_url = _issue_password_reset_token(
        session,
        user=user,
        settings=settings,
        is_invitation=False,
    )
    return AdminResetPasswordResponse(
        message=(
            "Un lien de réinitialisation a été envoyé à l'utilisateur."
            if email_sent
            else (
                "Lien de réinitialisation généré, mais l'envoi automatique d'email "
                "n'a pas abouti. Transmettez le lien sécurisé ci-dessous."
            )
        ),
        email_sent=email_sent,
        email_error=email_error,
        reset_url=None if email_sent else reset_url,
    )
