"""Tests du socle auth & organisation (BE-01 / issue #2).

Les tests d'intégration s'exécutent sur la vraie base PostgreSQL (CI / Compose).
"""

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlmodel import Session, select

from recrutement_api.core.config import Settings, get_settings
from recrutement_api.core.db import get_engine
from recrutement_api.core.security import (
    TokenValidationError,
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from recrutement_api.main import create_app
from recrutement_api.modules.auth import (
    AuthenticatedUser,
    UserRole,
    require_roles,
)
from recrutement_api.modules.auth.models import RefreshToken, User
from recrutement_api.modules.organisation.models import (
    Competence,
    CriteriaCatalog,
    CriteriaCategory,
    Department,
    UserCompetence,
)

TEST_DB_URL = "postgresql+psycopg://ci:ci@127.0.0.1:5432/ci"


def _make_settings() -> Settings:
    return Settings(
        app_env="test",
        database_url=get_settings().database_url,
        jwt_secret=secrets.token_urlsafe(48),
        cookie_secure=True,
    )


def _new_test_password() -> str:
    return f"Doxa-{secrets.token_urlsafe(12)}!"


# ---------------------------------------------------------------------------
# Tests unitaires (sans base de données)
# ---------------------------------------------------------------------------


def test_argon2id_password_hashing_and_verification() -> None:
    plain = _new_test_password()
    hashed = hash_password(plain)

    assert hashed.startswith("$argon2id$")
    assert verify_password(plain, hashed) is True
    assert verify_password("wrong-password", hashed) is False
    assert verify_password(plain, "not-a-valid-hash") is False


def test_jwt_create_and_decode_roundtrip_and_tampering() -> None:
    settings = _make_settings()
    other_settings = _make_settings()

    token, expires_at = create_access_token(user_id=42, role="drh", settings=settings)
    claims = decode_access_token(token, settings=settings)

    assert claims.user_id == 42
    assert claims.role == "drh"
    assert expires_at > datetime.now(UTC)

    with pytest.raises(TokenValidationError):
        decode_access_token(token, settings=other_settings)

    wrong_type_token = jwt.encode(
        {
            "sub": "42",
            "role": "drh",
            "type": "refresh",
            "jti": "abc",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(TokenValidationError):
        decode_access_token(wrong_type_token, settings=settings)

    expired_token, _ = create_access_token(
        user_id=42,
        role="drh",
        settings=settings,
        now=datetime.now(UTC) - timedelta(hours=2),
    )
    with pytest.raises(TokenValidationError):
        decode_access_token(expired_token, settings=settings)


def test_refresh_token_is_hashed_with_sha256() -> None:
    raw, digest = generate_refresh_token()

    assert len(digest) == 64
    assert digest == hash_refresh_token(raw)
    assert raw != digest


def test_production_settings_enforce_security_invariants() -> None:
    with pytest.raises(ValueError, match="JWT_SECRET est obligatoire"):
        Settings(app_env="production", database_url=TEST_DB_URL, jwt_secret="")

    with pytest.raises(ValueError, match="au moins 32"):
        Settings(
            app_env="production",
            database_url=TEST_DB_URL,
            jwt_secret=secrets.token_urlsafe(8),
        )

    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        Settings(
            app_env="test",
            database_url=TEST_DB_URL,
            cors_origins="*",
        )

    normalized_pg = Settings(
        app_env="test",
        database_url="postgres://u:p@db.railway.internal:5432/prod",
    )
    assert normalized_pg.database_url == "postgresql+psycopg://u:p@db.railway.internal:5432/prod"


# ---------------------------------------------------------------------------
# Fixtures PostgreSQL
# ---------------------------------------------------------------------------


@pytest.fixture
def auth_db() -> Iterator[dict[str, object]]:
    """Prépare un jeu de données minimal en base réelle et nettoie après chaque test."""
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE TABLE user_competences, competences, criteria_catalog, "
                "refresh_tokens, users, departments RESTART IDENTITY CASCADE"
            )
        )

    password = _new_test_password()
    pw_hash = hash_password(password)

    with Session(engine) as session:
        dept_commercial = Department(
            nom="Commercial",
            criteres_defaut=[{"libelle": "CRM", "categorie": "FORMABLE"}],
            langues_defaut=["fr", "en"],
        )
        dept_tech = Department(
            nom="Tech & Data",
            criteres_defaut=[{"libelle": "SQL", "categorie": "INDISPENSABLE"}],
            langues_defaut=["fr"],
        )
        session.add_all([dept_commercial, dept_tech])
        session.flush()
        assert dept_commercial.id is not None
        assert dept_tech.id is not None

        crit_crm = CriteriaCatalog(
            department_id=dept_commercial.id,
            libelle="Maîtrise CRM",
            categorie_defaut=CriteriaCategory.FORMABLE.value,
            description="Capacité à utiliser un outil CRM commercial.",
        )
        crit_sql = CriteriaCatalog(
            department_id=dept_tech.id,
            libelle="SQL avancé",
            categorie_defaut=CriteriaCategory.INDISPENSABLE.value,
            description="Requêtes analytiques complexes.",
        )
        session.add_all([crit_crm, crit_sql])

        comp_sql = Competence(libelle="SQL", categorie="technique")
        comp_bi = Competence(libelle="Power BI", categorie="outil")
        session.add_all([comp_sql, comp_bi])
        session.flush()
        assert comp_sql.id is not None
        assert comp_bi.id is not None

        nassim = User(
            email="nassim@doxa.dz",
            nom="Manager",
            prenom="Nassim",
            role=UserRole.MANAGER.value,
            department_id=dept_commercial.id,
            password_hash=pw_hash,
            actif=True,
        )
        samira = User(
            email="samira@doxa.dz",
            nom="DRH",
            prenom="Samira",
            role=UserRole.DRH.value,
            department_id=None,
            password_hash=pw_hash,
            actif=True,
        )
        ines = User(
            email="ines@doxa.dz",
            nom="Recruteuse",
            prenom="Inès",
            role=UserRole.RECRUTEUR.value,
            department_id=None,
            password_hash=pw_hash,
            actif=True,
        )
        eval_interne = User(
            email="eval.interne@doxa.dz",
            nom="Interne",
            prenom="Évaluateur",
            role=UserRole.EVALUATEUR_INTERNE.value,
            department_id=None,
            password_hash=pw_hash,
            actif=True,
        )
        mehdi = User(
            email="mehdi@doxa.dz",
            nom="Évaluateur",
            prenom="Mehdi",
            role=UserRole.EVALUATEUR.value,
            department_id=dept_tech.id,
            password_hash=pw_hash,
            actif=True,
        )
        junior_eval = User(
            email="junior@doxa.dz",
            nom="Junior",
            prenom="Yacine",
            role=UserRole.EVALUATEUR.value,
            department_id=dept_tech.id,
            password_hash=pw_hash,
            actif=True,
        )
        inactive_eval = User(
            email="inactive@doxa.dz",
            nom="Inactif",
            prenom="Karim",
            role=UserRole.EVALUATEUR.value,
            department_id=dept_tech.id,
            password_hash=pw_hash,
            actif=False,
        )
        sarah = User(
            email="sarah@example.com",
            nom="Candidate",
            prenom="Sarah",
            role=UserRole.CANDIDAT.value,
            department_id=None,
            password_hash=pw_hash,
            actif=True,
        )
        session.add_all(
            [nassim, samira, ines, eval_interne, mehdi, junior_eval, inactive_eval, sarah]
        )
        session.flush()
        assert mehdi.id is not None
        assert junior_eval.id is not None
        assert inactive_eval.id is not None
        assert nassim.id is not None

        session.add_all(
            [
                UserCompetence(user_id=mehdi.id, competence_id=comp_sql.id, niveau=5),
                UserCompetence(user_id=mehdi.id, competence_id=comp_bi.id, niveau=4),
                UserCompetence(user_id=junior_eval.id, competence_id=comp_sql.id, niveau=3),
                UserCompetence(user_id=inactive_eval.id, competence_id=comp_sql.id, niveau=5),
                # Manager avec niveau 5 : ne doit pas sortir dans /evaluateurs.
                UserCompetence(user_id=nassim.id, competence_id=comp_sql.id, niveau=5),
            ]
        )
        session.commit()

        data: dict[str, object] = {
            "password": password,
            "dept_commercial_id": dept_commercial.id,
            "dept_tech_id": dept_tech.id,
            "comp_sql_id": comp_sql.id,
            "mehdi_id": mehdi.id,
            "nassim_id": nassim.id,
        }

    yield data

    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE TABLE user_competences, competences, criteria_catalog, "
                "refresh_tokens, users, departments RESTART IDENTITY CASCADE"
            )
        )


def _create_app_with_settings(settings: Settings) -> FastAPI:
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    @app.get("/api/_test/drh-only")
    def _drh_only(
        user: AuthenticatedUser = Depends(require_roles(UserRole.DRH)),  # noqa: B008
    ) -> dict[str, str]:
        return {"role": user.role.value}

    return app


def _login_bearer(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    assert isinstance(token, str)
    return token


# ---------------------------------------------------------------------------
# Tests d'intégration PostgreSQL : Auth JWT, Refresh, Logout & Demo Mode
# ---------------------------------------------------------------------------


def test_login_sets_secure_cookie_and_returns_jwt_without_password_hash(
    auth_db: dict[str, object],
) -> None:
    password = str(auth_db["password"])
    app = _create_app_with_settings(_make_settings())

    with TestClient(app) as client:
        resp = client.post(
            "/api/auth/login",
            json={"email": "SAMIRA@doxa.dz", "password": password},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["token_type"] == "bearer"  # noqa: S105 — schéma OAuth2, pas un secret.
        assert body["expires_in"] == 900
        assert body["user"]["email"] == "samira@doxa.dz"
        assert body["user"]["role"] == "drh"
        assert "password_hash" not in body["user"]

        set_cookie = resp.headers["set-cookie"].lower()
        assert "httponly" in set_cookie
        assert "secure" in set_cookie
        assert "samesite=strict" in set_cookie
        assert "path=/api/auth" in set_cookie

        me_resp = client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {body['access_token']}"},
        )
        assert me_resp.status_code == 200
        assert me_resp.json()["email"] == "samira@doxa.dz"

        # Vérifie que seul le hash SHA-256 est stocké en base.
        raw_cookie = resp.cookies.get("refresh_token")
        assert raw_cookie is not None
        with Session(get_engine()) as session:
            stored = session.exec(select(RefreshToken)).one()
            assert stored.token_hash == hash_refresh_token(raw_cookie)
            assert stored.token_hash != raw_cookie


def test_login_rejects_bad_credentials_and_inactive_user(auth_db: dict[str, object]) -> None:
    password = str(auth_db["password"])
    app = _create_app_with_settings(_make_settings())

    with TestClient(app) as client:
        assert (
            client.post(
                "/api/auth/login",
                json={"email": "samira@doxa.dz", "password": "wrong"},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/auth/login",
                json={"email": "unknown@doxa.dz", "password": password},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/auth/login",
                json={"email": "inactive@doxa.dz", "password": password},
            ).status_code
            == 401
        )


def test_refresh_rotation_reuse_detection_and_logout(auth_db: dict[str, object]) -> None:
    password = str(auth_db["password"])
    app = _create_app_with_settings(_make_settings())

    with TestClient(app, base_url="https://testserver") as client:
        login_resp = client.post(
            "/api/auth/login",
            json={"email": "ines@doxa.dz", "password": password},
        )
        assert login_resp.status_code == 200
        old_refresh = login_resp.cookies.get("refresh_token")
        assert old_refresh is not None

        refresh_resp = client.post("/api/auth/refresh")
        assert refresh_resp.status_code == 200
        new_refresh = refresh_resp.cookies.get("refresh_token")
        assert new_refresh is not None
        assert new_refresh != old_refresh

        # Réutilisation de l'ancien refresh token révoqué -> 401 + révocation globale.
        reuse_resp = client.post(
            "/api/auth/refresh",
            cookies={"refresh_token": old_refresh},
        )
        assert reuse_resp.status_code == 401

        # Le nouveau refresh token lui-même a été révoqué par la détection de réutilisation.
        after_reuse = client.post(
            "/api/auth/refresh",
            cookies={"refresh_token": new_refresh},
        )
        assert after_reuse.status_code == 401

        # Nouvelle session puis logout explicite.
        login2 = client.post(
            "/api/auth/login",
            json={"email": "ines@doxa.dz", "password": password},
        )
        active_cookie = login2.cookies.get("refresh_token")
        assert active_cookie is not None
        assert client.post("/api/auth/logout").status_code == 204
        assert (
            client.post(
                "/api/auth/refresh",
                cookies={"refresh_token": active_cookie},
            ).status_code
            == 401
        )


def test_demo_endpoints_are_removed_and_admin_crud_works(
    auth_db: dict[str, object],
) -> None:
    password = str(auth_db["password"])
    app = _create_app_with_settings(_make_settings())
    with TestClient(app) as client:
        assert client.get("/api/auth/demo-personas").status_code == 404
        assert client.post("/api/auth/demo-login", json={"persona": "nassim"}).status_code == 404

        drh_token = _login_bearer(client, "samira@doxa.dz", password)
        headers = {"Authorization": f"Bearer {drh_token}"}

        # DRH peut lister et créer un utilisateur interne (mais pas créer un ADMIN).
        list_resp = client.get("/api/admin/users", headers=headers)
        assert list_resp.status_code == 200
        assert list_resp.json()["total"] >= 4

        forbidden_admin = client.post(
            "/api/admin/users",
            headers=headers,
            json={
                "email": "superadmin@entreprise.com",
                "nom": "Root",
                "prenom": "Admin",
                "role": "admin",
                "password": "StrongPassword2026",
            },
        )
        assert forbidden_admin.status_code == 403

        created_resp = client.post(
            "/api/admin/users",
            headers=headers,
            json={
                "email": "nouveau.recruteur@entreprise.com",
                "nom": "Bensaid",
                "prenom": "Yasmine",
                "role": "recruteur",
                "password": "StrongPassword2026",
                "send_invitation_email": False,
            },
        )
        assert created_resp.status_code == 201
        created_id = created_resp.json()["id"]

        # Connexion immédiate + changement de mot de passe
        new_tok = _login_bearer(client, "nouveau.recruteur@entreprise.com", "StrongPassword2026")
        chg_resp = client.post(
            "/api/auth/change-password",
            headers={"Authorization": f"Bearer {new_tok}"},
            json={
                "current_password": "StrongPassword2026",
                "new_password": "UpdatedPassword2027",
            },
        )
        assert chg_resp.status_code == 200
        assert _login_bearer(client, "nouveau.recruteur@entreprise.com", "UpdatedPassword2027")

        # Désactivation par DRH
        patch_resp = client.patch(
            f"/api/admin/users/{created_id}",
            headers=headers,
            json={"actif": False},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["actif"] is False

        # Création d'un département et d'une compétence
        dept_resp = client.post(
            "/api/organisation/departments",
            headers=headers,
            json={"nom": "Opérations Cloud", "langues_defaut": ["Français", "Anglais"]},
        )
        assert dept_resp.status_code == 201
        comp_resp = client.post(
            "/api/organisation/competences",
            headers=headers,
            json={"libelle": "Kubernetes", "categorie": "Technique"},
        )
        assert comp_resp.status_code == 201


def test_require_roles_distinguishes_401_and_403(auth_db: dict[str, object]) -> None:
    password = str(auth_db["password"])
    app = _create_app_with_settings(_make_settings())

    with TestClient(app) as client:
        assert client.get("/api/_test/drh-only").status_code == 401

        manager_token = _login_bearer(client, "nassim@doxa.dz", password)
        assert (
            client.get(
                "/api/_test/drh-only",
                headers={"Authorization": f"Bearer {manager_token}"},
            ).status_code
            == 403
        )

        drh_token = _login_bearer(client, "samira@doxa.dz", password)
        ok_resp = client.get(
            "/api/_test/drh-only",
            headers={"Authorization": f"Bearer {drh_token}"},
        )
        assert ok_resp.status_code == 200
        assert ok_resp.json() == {"role": "drh"}


# ---------------------------------------------------------------------------
# Tests d'intégration PostgreSQL : Organisation & /api/me/perimetre
# ---------------------------------------------------------------------------


def test_organisation_departments_and_detail_with_criteria_catalog(
    auth_db: dict[str, object],
) -> None:
    password = str(auth_db["password"])
    dept_commercial_id = int(str(auth_db["dept_commercial_id"]))
    app = _create_app_with_settings(_make_settings())

    with TestClient(app) as client:
        sarah_token = _login_bearer(client, "sarah@example.com", password)
        assert (
            client.get(
                "/api/organisation/departments",
                headers={"Authorization": f"Bearer {sarah_token}"},
            ).status_code
            == 403
        )

        nassim_token = _login_bearer(client, "nassim@doxa.dz", password)
        headers = {"Authorization": f"Bearer {nassim_token}"}

        list_resp = client.get("/api/organisation/departments?limit=1&offset=0", headers=headers)
        assert list_resp.status_code == 200
        body = list_resp.json()
        assert body["total"] == 2
        assert len(body["items"]) == 1
        assert body["items"][0]["nom"] == "Commercial"

        detail_resp = client.get(
            f"/api/organisation/departments/{dept_commercial_id}",
            headers=headers,
        )
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        assert detail["nom"] == "Commercial"
        assert len(detail["criteria_catalog"]) == 1
        assert detail["criteria_catalog"][0]["libelle"] == "Maîtrise CRM"
        assert detail["criteria_catalog"][0]["categorie_defaut"] == "FORMABLE"

        assert (
            client.get("/api/organisation/departments/999999", headers=headers).status_code == 404
        )


def test_organisation_evaluateurs_filters_competence_level_role_and_active(
    auth_db: dict[str, object],
) -> None:
    password = str(auth_db["password"])
    comp_sql_id = int(str(auth_db["comp_sql_id"]))
    mehdi_id = int(str(auth_db["mehdi_id"]))
    app = _create_app_with_settings(_make_settings())

    with TestClient(app) as client:
        eval_interne_token = _login_bearer(client, "eval.interne@doxa.dz", password)
        headers = {"Authorization": f"Bearer {eval_interne_token}"}

        resp = client.get(
            f"/api/organisation/evaluateurs?competence_id={comp_sql_id}&niveau_min=4",
            headers=headers,
        )
        assert resp.status_code == 200
        body = resp.json()
        # Seul Mehdi est actif, rôle évaluateur et niveau SQL >= 4.
        assert body["total"] == 1
        assert body["items"][0]["id"] == mehdi_id
        assert body["items"][0]["competences"][0]["niveau"] == 5

        sarah_token = _login_bearer(client, "sarah@example.com", password)
        assert (
            client.get(
                "/api/organisation/evaluateurs",
                headers={"Authorization": f"Bearer {sarah_token}"},
            ).status_code
            == 403
        )


def test_me_perimetre_returns_role_context_and_competences(auth_db: dict[str, object]) -> None:
    password = str(auth_db["password"])
    app = _create_app_with_settings(_make_settings())

    with TestClient(app) as client:
        assert client.get("/api/me/perimetre").status_code == 401

        mehdi_token = _login_bearer(client, "mehdi@doxa.dz", password)
        mehdi_resp = client.get(
            "/api/me/perimetre",
            headers={"Authorization": f"Bearer {mehdi_token}"},
        )
        assert mehdi_resp.status_code == 200
        mehdi_data = mehdi_resp.json()
        assert mehdi_data["role"] == "evaluateur"
        assert mehdi_data["department_nom"] == "Tech & Data"
        assert mehdi_data["is_internal"] is True
        assert mehdi_data["can_use_assistant"] is True
        assert mehdi_data["eligible_evaluateur"] is True
        assert len(mehdi_data["competences"]) == 2

        sarah_token = _login_bearer(client, "sarah@example.com", password)
        sarah_resp = client.get(
            "/api/me/perimetre",
            headers={"Authorization": f"Bearer {sarah_token}"},
        )
        assert sarah_resp.status_code == 200
        sarah_data = sarah_resp.json()
        assert sarah_data["role"] == "candidat"
        assert sarah_data["is_internal"] is False
        assert sarah_data["can_use_assistant"] is False
        assert sarah_data["eligible_evaluateur"] is False
