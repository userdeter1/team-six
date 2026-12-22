"""Configuration de l'application, lue depuis l'environnement puis le `.env` racine."""

import logging
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# src/recrutement_api/core/config.py -> racine du dépôt (le .env est partagé avec docker compose).
REPO_ROOT = Path(__file__).resolve().parents[5]
ROOT_ENV_FILE = REPO_ROOT / ".env"
DEFAULT_DOCUMENT_STORAGE_DIR = REPO_ROOT / "var" / "documents"
PUBLIC_WEB_DIR = REPO_ROOT / "apps" / "web" / "public"

MIN_JWT_SECRET_LENGTH = 32
logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_ENV_FILE, extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    database_url: str
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Authentification JWT (production — aucun mode démo)
    jwt_secret: str = ""
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_access_token_expire_minutes: int = Field(default=15, gt=0, le=60)
    jwt_refresh_token_expire_days: int = Field(default=7, gt=0, le=30)
    cookie_secure: bool = True
    rate_limit_enabled: bool = True

    # Stockage sécurisé des documents (BE-07 & pipeline RAG AI-02, local ou RustFS S3)
    document_storage_dir: str = ""
    object_storage_backend: Literal["local", "rustfs"] = "local"
    rustfs_endpoint_url: str = "http://rustfs:9000"
    rustfs_access_key: str = "rustfsadmin"
    rustfs_secret_key: str = ""
    rustfs_bucket: str = "doxa-documents"
    rustfs_region: str = "us-east-1"
    rustfs_timeout_seconds: float = Field(default=15.0, gt=0, le=60)

    # Notifications Email SMTP / Mailpit (BE-09, canal candidat = email seul)
    smtp_host: str = "127.0.0.1"
    smtp_port: int = Field(default=1025, gt=0, le=65535)
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = False
    smtp_use_ssl: bool = False
    smtp_from_email: str = "recrutement@doxa.local"
    smtp_from_name: str = "Doxa Recrutement"
    smtp_timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    # API Resend (prioritaire sur SMTP dès que RESEND_API_KEY est renseignée)
    resend_api_key: str = ""
    resend_from_email: str = "Doxa Recrutement <onboarding@resend.dev>"
    app_public_base_url: str = "http://localhost:5173"

    # CORS (liste d'origines séparées par des virgules ; wildcard interdit avec credentials)
    cors_origins: str = "http://localhost:5173"

    # Configuration LLM & Embeddings (fournisseur OpenAI ou compatible : OpenRouter, Groq, Gemini…)
    llm_provider: Literal["openai", "openai_compatible"] = "openai_compatible"
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    llm_fast_model: str = "gpt-4o-mini"
    llm_smart_model: str = "gpt-4o"
    llm_embedding_model: str = "text-embedding-3-small"
    llm_temperature: float = 0.0
    llm_timeout_seconds: float = 30.0
    llm_max_retries: int = 1

    # Checkpointer LangGraph (memory par défaut, interchangeable avec postgres)
    assistant_checkpointer: Literal["memory"] = "memory"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def document_storage_path(self) -> Path:
        raw = self.document_storage_dir.strip()
        if raw:
            return Path(raw).expanduser().resolve()
        return DEFAULT_DOCUMENT_STORAGE_DIR.resolve()

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalize_database_url(cls, value: object) -> object:
        """Convertit les URLs Cloud managées (`postgres://`, `postgresql://`) vers `psycopg`."""
        if not isinstance(value, str):
            return value
        cleaned = value.strip()
        if cleaned.startswith("postgres://"):
            return "postgresql+psycopg://" + cleaned[len("postgres://") :]
        if cleaned.startswith("postgresql://"):
            return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
        return cleaned

    @model_validator(mode="after")
    def _validate_security_settings(self) -> "Settings":
        if "*" in self.cors_origins_list:
            raise ValueError("CORS_ORIGINS ne doit pas contenir '*' lorsque credentials est actif.")

        if self.document_storage_path.is_relative_to(PUBLIC_WEB_DIR.resolve()):
            raise ValueError(
                "DOCUMENT_STORAGE_DIR ne doit jamais pointer vers un dossier public web."
            )

        if self.smtp_use_tls and self.smtp_use_ssl:
            raise ValueError(
                "SMTP_USE_TLS et SMTP_USE_SSL ne peuvent pas être activés simultanément."
            )

        for field_name, value in (
            ("SMTP_HOST", self.smtp_host),
            ("SMTP_FROM_EMAIL", self.smtp_from_email),
            ("SMTP_FROM_NAME", self.smtp_from_name),
            ("APP_PUBLIC_BASE_URL", self.app_public_base_url),
        ):
            if "\r" in value or "\n" in value:
                raise ValueError(f"{field_name} ne doit pas contenir de saut de ligne.")

        if (
            self.is_production
            and self.object_storage_backend == "rustfs"
            and (
                not self.rustfs_secret_key
                or len(self.rustfs_secret_key) < 16
                or self.rustfs_secret_key == "rustfsadmin"  # noqa: S105
            )
        ):
            raise ValueError(
                "RUSTFS_SECRET_KEY robuste (>= 16 caractères, différent de 'rustfsadmin') "
                "obligatoire en production."
            )

        if not self.jwt_secret:
            if self.is_production:
                raise ValueError("JWT_SECRET est obligatoire en production.")
            # Secret éphémère par processus pour dev/test (aucun secret codé en dur).
            self.jwt_secret = secrets.token_urlsafe(48)
            logger.warning(
                "JWT_SECRET absent : secret éphémère généré pour l'environnement '%s'.",
                self.app_env,
            )
        elif self.is_production and len(self.jwt_secret) < MIN_JWT_SECRET_LENGTH:
            raise ValueError(
                f"JWT_SECRET doit contenir au moins {MIN_JWT_SECRET_LENGTH} caractères."
            )

        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
