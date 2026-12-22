"""Routes HTTP du module auth (JWT, refresh, changement/reset MDP) et administration comptes."""

from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Response, status

from recrutement_api.core.config import Settings, get_settings
from recrutement_api.core.db import SessionDep
from recrutement_api.core.rate_limit import rate_limit
from recrutement_api.modules.auth import service
from recrutement_api.modules.auth.dependencies import CurrentUserDep, require_roles
from recrutement_api.modules.auth.models import UserRole
from recrutement_api.modules.auth.schemas import (
    AdminResetPasswordResponse,
    AdminUserCreate,
    AdminUserCreatedRead,
    AdminUserListRead,
    AdminUserUpdate,
    AuthenticatedUser,
    CandidateRegisterRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    ResetPasswordRequest,
    TokenResponse,
    UserRead,
)

REFRESH_COOKIE_NAME = "refresh_token"
REFRESH_COOKIE_PATH = "/api/auth"

router = APIRouter(prefix="/auth", tags=["auth"])
admin_router = APIRouter(prefix="/admin", tags=["admin"])
SettingsDep = Annotated[Settings, Depends(get_settings)]
AdminOrDrhDep = Annotated[
    AuthenticatedUser,
    Depends(require_roles(UserRole.ADMIN, UserRole.DRH)),
]


def _set_refresh_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=raw_token,
        max_age=settings.jwt_refresh_token_expire_days * 86400,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )


def _raise_http(exc: service.AuthError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"error": exc.message, "code": exc.code},
    )


@router.post(
    "/register-candidat",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(rate_limit("auth_register_candidat", max_requests=10, window_seconds=60))
    ],
    summary="Auto-inscription publique d'un compte Candidat (rôle CANDIDAT uniquement)",
)
def register_candidat(
    payload: CandidateRegisterRequest,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
) -> TokenResponse:
    try:
        user = service.register_candidate_user(
            session,
            email=payload.email,
            nom=payload.nom,
            prenom=payload.prenom,
            password=payload.password,
        )
    except service.AuthError as exc:
        raise _raise_http(exc) from exc

    access_token, raw_refresh, expires_in = service.issue_session_tokens(session, user, settings)
    _set_refresh_cookie(response, raw_refresh, settings)
    return TokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=service.to_user_read(user),
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit("auth_login", max_requests=15, window_seconds=60))],
    summary="Connexion par email et mot de passe (argon2id → JWT 15 min + refresh cookie 7j)",
)
def login(
    payload: LoginRequest,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
) -> TokenResponse:
    try:
        user = service.authenticate_user(session, payload.email, payload.password)
    except service.AuthError as exc:
        raise _raise_http(exc) from exc

    access_token, raw_refresh, expires_in = service.issue_session_tokens(session, user, settings)
    _set_refresh_cookie(response, raw_refresh, settings)
    return TokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=service.to_user_read(user),
    )


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Renouvelle le JWT d'accès avec rotation du refresh token en cookie HttpOnly",
)
def refresh(
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE_NAME)] = None,
) -> TokenResponse:
    try:
        user, access_token, new_raw_refresh, expires_in = service.rotate_refresh_token(
            session, refresh_token, settings
        )
    except service.AuthError as exc:
        _clear_refresh_cookie(response, settings)
        raise _raise_http(exc) from exc

    _set_refresh_cookie(response, new_raw_refresh, settings)
    return TokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=service.to_user_read(user),
    )


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Révoque le refresh token courant et efface le cookie",
)
def logout(
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE_NAME)] = None,
) -> None:
    service.revoke_refresh_token(session, refresh_token)
    _clear_refresh_cookie(response, settings)


@router.get(
    "/me",
    response_model=UserRead,
    summary="Identité de l'utilisateur authentifié",
)
def read_me(current_user: CurrentUserDep, session: SessionDep) -> UserRead:
    user = service.get_active_user(session, current_user.id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session invalide.",
        )
    return service.to_user_read(user)


@router.post(
    "/change-password",
    response_model=MessageResponse,
    summary="Modifie le mot de passe de l'utilisateur connecté et révoque les anciennes sessions",
)
def change_password(
    payload: ChangePasswordRequest,
    response: Response,
    current_user: CurrentUserDep,
    session: SessionDep,
    settings: SettingsDep,
) -> MessageResponse:
    try:
        service.change_user_password(
            session,
            user_id=current_user.id,
            current_password=payload.current_password,
            new_password=payload.new_password,
        )
    except service.AuthError as exc:
        raise _raise_http(exc) from exc

    _clear_refresh_cookie(response, settings)
    return MessageResponse(message="Mot de passe mis à jour avec succès.")


@router.post(
    "/forgot-password",
    response_model=MessageResponse,
    dependencies=[Depends(rate_limit("auth_forgot", max_requests=5, window_seconds=60))],
    summary="Déclenche l'envoi d'un lien de réinitialisation de mot de passe par email",
)
def forgot_password(
    payload: ForgotPasswordRequest,
    session: SessionDep,
    settings: SettingsDep,
) -> MessageResponse:
    service.request_password_reset(session, email=payload.email, settings=settings)
    return MessageResponse(
        message=(
            "Si un compte actif correspond à cette adresse, "
            "un email de réinitialisation a été envoyé."
        )
    )


@router.post(
    "/reset-password",
    response_model=MessageResponse,
    dependencies=[Depends(rate_limit("auth_reset", max_requests=10, window_seconds=60))],
    summary="Confirme la réinitialisation du mot de passe via un jeton sécurisé à usage unique",
)
def reset_password(
    payload: ResetPasswordRequest,
    session: SessionDep,
) -> MessageResponse:
    try:
        service.confirm_password_reset(
            session,
            raw_token=payload.token,
            new_password=payload.new_password,
        )
    except service.AuthError as exc:
        raise _raise_http(exc) from exc
    return MessageResponse(
        message="Mot de passe réinitialisé. Vous pouvez maintenant vous connecter."
    )


# ---------------------------------------------------------------------------
# Routes d'administration des comptes (/api/admin/users)
# ---------------------------------------------------------------------------


@admin_router.get(
    "/users",
    response_model=AdminUserListRead,
    summary="Liste paginée et filtrable des comptes utilisateurs (Admin / DRH)",
)
def admin_list_users(
    session: SessionDep,
    _: AdminOrDrhDep,
    q: Annotated[str | None, Query(max_length=200)] = None,
    role: Annotated[UserRole | None, Query()] = None,
    actif: Annotated[bool | None, Query()] = None,
    department_id: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminUserListRead:
    return service.list_users_admin(
        session,
        q=q,
        role=role,
        actif=actif,
        department_id=department_id,
        limit=limit,
        offset=offset,
    )


@admin_router.post(
    "/users",
    response_model=AdminUserCreatedRead,
    status_code=status.HTTP_201_CREATED,
    summary="Crée un compte collaborateur et envoie son mot de passe par email (Resend / SMTP)",
)
def admin_create_user(
    payload: AdminUserCreate,
    session: SessionDep,
    actor: AdminOrDrhDep,
    settings: SettingsDep,
) -> AdminUserCreatedRead:
    try:
        return service.create_user_admin(
            session,
            actor=actor,
            payload=payload,
            settings=settings,
        )
    except service.AuthError as exc:
        raise _raise_http(exc) from exc


@admin_router.patch(
    "/users/{user_id}",
    response_model=UserRead,
    summary="Met à jour un compte utilisateur (rôle, département, statut actif)",
)
def admin_update_user(
    user_id: int,
    payload: AdminUserUpdate,
    session: SessionDep,
    actor: AdminOrDrhDep,
) -> UserRead:
    try:
        return service.update_user_admin(
            session,
            actor=actor,
            user_id=user_id,
            payload=payload,
        )
    except service.AuthError as exc:
        raise _raise_http(exc) from exc


@admin_router.post(
    "/users/{user_id}/reset-password",
    response_model=AdminResetPasswordResponse,
    summary="Envoie un lien de réinitialisation de mot de passe à un utilisateur",
)
def admin_reset_user_password(
    user_id: int,
    session: SessionDep,
    actor: AdminOrDrhDep,
    settings: SettingsDep,
) -> AdminResetPasswordResponse:
    try:
        return service.admin_trigger_password_reset(
            session,
            actor=actor,
            user_id=user_id,
            settings=settings,
        )
    except service.AuthError as exc:
        raise _raise_http(exc) from exc
