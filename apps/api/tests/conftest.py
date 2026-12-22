"""Fixtures partagées. Les tests utilisent la vraie base PostgreSQL (compose ou service CI)."""

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from recrutement_api.main import create_app


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--live-llm",
        action="store_true",
        default=False,
        help="Exécute la suite d'évaluation IA (AI-09) avec les vrais modèles LLM configurés.",
    )


@pytest.fixture
def live_llm(request: pytest.FixtureRequest) -> bool:
    return bool(request.config.getoption("--live-llm"))


@pytest.fixture
def app() -> FastAPI:
    return create_app()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
