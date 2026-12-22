"""Tests unitaires et sécurité : RustFS S3, durcissement upload, candidat, liens publics et A3."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from recrutement_api.core.config import Settings
from recrutement_api.modules.assistant.graphs.router_graph import classify_intent_deterministic
from recrutement_api.modules.documents import storage as doc_storage
from recrutement_api.modules.documents.errors import DocumentValidationError
from recrutement_api.modules.documents.models import DocumentMime, DocumentType
from recrutement_api.modules.documents.rustfs import (
    RustFsClient,
    RustFsConfig,
    RustFsStorageError,
    build_sigv4_headers,
)


def _minimal_pdf_bytes() -> bytes:
    return b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"


def _minimal_png_bytes() -> bytes:
    # En-tête PNG valide + chunk IHDR (24+ octets)
    return (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00"
    )


def test_rustfs_sigv4_headers_format() -> None:
    payload_sha = hashlib.sha256(b"hello-doxa").hexdigest()
    headers = build_sigv4_headers(
        method="PUT",
        endpoint_url="http://rustfs:9000",
        canonical_uri="/doxa-documents/ab/cd/" + ("a" * 32) + ".pdf",
        access_key="doxaadmin",
        secret_key="doxaadmin123",  # noqa: S106
        region="us-east-1",
        payload_sha256=payload_sha,
        content_type="application/pdf",
    )
    assert headers["Host"] == "rustfs:9000"
    assert headers["Content-Type"] == "application/pdf"
    assert headers["x-amz-date"].endswith("Z")
    assert headers["x-amz-content-sha256"] == payload_sha
    auth = headers["Authorization"]
    assert auth.startswith("AWS4-HMAC-SHA256 Credential=doxaadmin/")
    assert "/us-east-1/s3/aws4_request" in auth
    assert "SignedHeaders=content-type;host;x-amz-content-sha256;x-amz-date" in auth
    assert "Signature=" in auth


def test_rustfs_blocks_non_uuid_and_traversal_keys() -> None:
    client = RustFsClient(
        RustFsConfig(
            endpoint_url="http://rustfs:9000",
            access_key="test",
            secret_key="StrongTestSecret123456",  # noqa: S106
            bucket="doxa-documents",
        )
    )
    with pytest.raises(RustFsStorageError):
        client._object_uri("../../etc/passwd")
    with pytest.raises(RustFsStorageError):
        client._object_uri("arbitrary/user-name.pdf")


def test_storage_delegates_to_rustfs_when_configured(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store: dict[str, tuple[bytes, str]] = {}

    class _FakeRustFsClient(RustFsClient):
        def __init__(self) -> None:
            super().__init__(
                RustFsConfig(
                    endpoint_url="http://rustfs:9000",
                    access_key="test",
                    secret_key="StrongTestSecret123456",  # noqa: S106
                    bucket="doxa-test",
                )
            )

        def put_object(self, storage_key: str, content: bytes, *, content_type: str) -> None:
            store[storage_key] = (content, content_type)

        def head_object(self, storage_key: str) -> int | None:
            item = store.get(storage_key)
            return len(item[0]) if item is not None else None

        def get_object_bytes(self, storage_key: str) -> bytes | None:
            item = store.get(storage_key)
            return item[0] if item is not None else None

        def iter_object_chunks(
            self,
            storage_key: str,
            *,
            chunk_size: int = 65536,
        ) -> Iterator[bytes]:
            data = store[storage_key][0]
            for i in range(0, len(data), chunk_size):
                yield data[i : i + chunk_size]

        def delete_object(self, storage_key: str) -> None:
            store.pop(storage_key, None)

    fake_client = _FakeRustFsClient()
    monkeypatch.setattr(doc_storage, "_resolve_rustfs_client", lambda settings=None: fake_client)

    payload = _minimal_png_bytes()
    key = doc_storage.generate_storage_key(DocumentMime.PNG)
    doc_storage.write_document_bytes(tmp_path, key, payload, mime=DocumentMime.PNG)

    assert key in store
    assert store[key][1] == "image/png"
    assert doc_storage.get_document_stored_size(tmp_path, key) == len(payload)
    assert doc_storage.read_document_bytes(tmp_path, key) == payload
    assert b"".join(doc_storage.iter_document_chunks(tmp_path, key)) == payload

    doc_storage.delete_document_file(tmp_path, key)
    assert doc_storage.get_document_stored_size(tmp_path, key) is None


def test_upload_security_blocks_malicious_pdf_polyglot_and_mime_confusion() -> None:
    # 1. PDF contenant /JavaScript bloqué AVANT stockage RustFS
    malicious_pdf = _minimal_pdf_bytes() + b"\n2 0 obj << /S /JavaScript /JS (app.alert(1)) >>\n"
    with pytest.raises(DocumentValidationError) as exc_pdf:
        doc_storage.detect_verified_mime(malicious_pdf)
    assert exc_pdf.value.code == "DOCUMENT_UNSAFE_CONTENT"

    # 2. Image PNG polyglotte XSS bloquée AVANT stockage RustFS
    polyglot_png = _minimal_png_bytes() + b"<script>alert(1)</script>"
    with pytest.raises(DocumentValidationError) as exc_img:
        doc_storage.detect_verified_mime(polyglot_png)
    assert exc_img.value.code == "DOCUMENT_UNSAFE_CONTENT"

    # 3. Confusion de type : PDF uploadé en tant que PHOTO -> refusé
    with pytest.raises(DocumentValidationError) as exc_photo:
        doc_storage.validate_mime_for_document_type(DocumentType.PHOTO, DocumentMime.PDF, 1024)
    assert exc_photo.value.code == "DOCUMENT_TYPE_MIME_MISMATCH"

    # 4. Confusion de type : PNG uploadé en tant que CV -> refusé
    with pytest.raises(DocumentValidationError) as exc_cv:
        doc_storage.validate_mime_for_document_type(DocumentType.CV, DocumentMime.PNG, 1024)
    assert exc_cv.value.code == "DOCUMENT_TYPE_MIME_MISMATCH"


def test_production_refuses_weak_rustfs_secret() -> None:
    with pytest.raises(ValueError, match="RUSTFS_SECRET_KEY"):
        Settings(
            app_env="production",
            database_url="postgresql+psycopg://u:p@localhost:5432/db",
            jwt_secret="x" * 40,
            object_storage_backend="rustfs",
            rustfs_secret_key="rustfsadmin",  # noqa: S106
        )


def test_document_type_enum_includes_photo() -> None:
    assert DocumentType.PHOTO.value == "photo"


def test_a3_channel_selection_routes_english_and_french_prompts() -> None:
    en = classify_intent_deterministic(
        "help me choose the proper recuirtement channel",
        role="recruteur",
    )
    assert en.intention == "strategie_canaux"
    assert en.confiance >= 0.8

    fr = classify_intent_deterministic(
        "aide moi à choisir les meilleurs canaux de recrutement pour cette offre",
        role="recruteur",
    )
    assert fr.intention == "strategie_canaux"
    assert fr.confiance >= 0.8


def test_candidate_self_registration_and_duplicate_rejection(client: TestClient) -> None:
    unique_email = f"cand.{uuid.uuid4().hex[:10]}@doxa-test.dz"
    resp = client.post(
        "/api/auth/register-candidat",
        json={
            "email": unique_email,
            "password": "StrongPassword2026",
            "nom": "Benali",
            "prenom": "Sarah",
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["token_type"] == "bearer"  # noqa: S105
    assert data["user"]["role"] == "candidat"
    assert data["user"]["email"] == unique_email
    assert data["user"]["department_id"] is None

    me = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {data['access_token']}"},
    )
    assert me.status_code == 200
    assert me.json()["role"] == "candidat"

    dup = client.post(
        "/api/auth/register-candidat",
        json={
            "email": unique_email,
            "password": "StrongPassword2026",
            "nom": "Benali",
            "prenom": "Sarah",
        },
    )
    assert dup.status_code == 409

    weak = client.post(
        "/api/auth/register-candidat",
        json={
            "email": f"weak.{uuid.uuid4().hex[:8]}@doxa-test.dz",
            "password": "short",
            "nom": "Test",
            "prenom": "Weak",
        },
    )
    assert weak.status_code == 422


def test_public_apply_url_in_offre_schema() -> None:
    from recrutement_api.modules.offres.schemas import OffreSummaryRead

    item = OffreSummaryRead(
        id=77,
        demande_id=12,
        department_id=1,
        recruteur_id=3,
        fiche_version_id=4,
        statut="OUVERTE_PRESELECTION",
        statut_libelle="Ouverte · présélection",
        version_courante=1,
        intitule_courant="Ingénieur Backend",
        lieu_courant="Alger",
        canaux_courants=["PLATEFORME_EMPLOI"],
        strategie_statut="VALIDEE",
        public_apply_url="http://localhost:5173/carrieres/77",
        created_at="2026-12-22T09:00:00Z",
    )
    assert item.public_apply_url == "http://localhost:5173/carrieres/77"
