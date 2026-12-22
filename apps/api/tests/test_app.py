"""Exigences transverses : erreurs sans fuite, en-têtes de sécurité, docs fermées en prod."""

import secrets

from fastapi import FastAPI
from fastapi.testclient import TestClient

from recrutement_api.core.config import Settings, get_settings
from recrutement_api.core.errors import INTERNAL_ERROR_MESSAGE
from recrutement_api.core.security import SECURITY_HEADERS
from recrutement_api.main import create_app


def test_every_response_carries_security_headers(client: TestClient) -> None:
    response = client.get("/api/health")

    for header, value in SECURITY_HEADERS.items():
        assert response.headers[header] == value


def test_unhandled_error_returns_generic_500_without_details(app: FastAPI) -> None:
    @app.get("/api/boom")
    def boom() -> None:
        raise RuntimeError("secret interne: /srv/app/config.py")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/api/boom")

    assert response.status_code == 500
    assert response.json() == {"detail": INTERNAL_ERROR_MESSAGE}
    assert "secret" not in response.text


def test_unknown_route_returns_404_json(client: TestClient) -> None:
    response = client.get("/api/inexistant")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


def test_interactive_docs_are_disabled_in_production() -> None:
    settings = Settings(
        app_env="production",
        database_url=get_settings().database_url,
        jwt_secret=secrets.token_urlsafe(48),
    )

    with TestClient(create_app(settings)) as client:
        assert client.get("/api/docs").status_code == 404
        assert client.get("/api/openapi.json").status_code == 404


def test_interactive_docs_are_available_outside_production(client: TestClient) -> None:
    assert client.get("/api/openapi.json").status_code == 200
