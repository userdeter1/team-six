"""Client S3 compatible RustFS (https://github.com/rustfs/rustfs) avec signature AWS SigV4.

Implémentation légère, typée (`mypy --strict`) et sans dépendance lourde supplémentaire
(basée sur `httpx` + `hmac`/`hashlib` de la bibliothèque standard) :
- Adressage path-style (`http://rustfs:9000/<bucket>/<key>`), standard RustFS.
- Création idempotente du bucket privé au premier accès (`HEAD` puis `PUT /<bucket>`).
- Upload (`PUT`), téléchargement complet (`GET`), streaming borné par blocs, vérification
  (`HEAD`) et suppression (`DELETE`).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock
from urllib.parse import quote, urlparse

import httpx

logger = logging.getLogger(__name__)

_AWS_ALGORITHM = "AWS4-HMAC-SHA256"
_AWS_SERVICE = "s3"
_EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
_SAFE_STORAGE_KEY_RE = re.compile(r"^[0-9a-f]{2}/[0-9a-f]{2}/[0-9a-f]{32}\.(?:pdf|docx|png|jpg)$")
_SAFE_BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")


class RustFsStorageError(RuntimeError):
    """Erreur de communication ou d'opération objet avec le serveur RustFS S3."""


@dataclass(frozen=True, slots=True)
class RustFsConfig:
    endpoint_url: str
    access_key: str
    secret_key: str
    bucket: str
    region: str = "us-east-1"
    timeout_seconds: float = 15.0


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(secret_key: str, date_stamp: str, region: str) -> bytes:
    k_date = _hmac_sha256(f"AWS4{secret_key}".encode(), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, _AWS_SERVICE)
    return _hmac_sha256(k_service, "aws4_request")


def build_sigv4_headers(
    *,
    method: str,
    endpoint_url: str,
    canonical_uri: str,
    access_key: str,
    secret_key: str,
    region: str,
    payload_sha256: str,
    content_type: str | None = None,
    now: datetime | None = None,
) -> dict[str, str]:
    """Calcule les en-têtes AWS Signature Version 4 pour une requête S3 path-style."""
    parsed = urlparse(endpoint_url)
    host = parsed.netloc
    dt = (now or datetime.now(UTC)).astimezone(UTC)
    amz_date = dt.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = dt.strftime("%Y%m%d")

    headers_to_sign: dict[str, str] = {
        "host": host,
        "x-amz-content-sha256": payload_sha256,
        "x-amz-date": amz_date,
    }
    if content_type:
        headers_to_sign["content-type"] = content_type

    sorted_keys = sorted(headers_to_sign.keys())
    canonical_headers = "".join(f"{k}:{headers_to_sign[k].strip()}\n" for k in sorted_keys)
    signed_headers = ";".join(sorted_keys)

    canonical_request = "\n".join(
        [
            method.upper(),
            canonical_uri,
            "",  # canonical query string
            canonical_headers,
            signed_headers,
            payload_sha256,
        ]
    )
    credential_scope = f"{date_stamp}/{region}/{_AWS_SERVICE}/aws4_request"
    string_to_sign = "\n".join(
        [
            _AWS_ALGORITHM,
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    signature = hmac.new(
        _signing_key(secret_key, date_stamp, region),
        string_to_sign.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    authorization = (
        f"{_AWS_ALGORITHM} Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )

    out: dict[str, str] = {
        "Host": host,
        "x-amz-content-sha256": payload_sha256,
        "x-amz-date": amz_date,
        "Authorization": authorization,
    }
    if content_type:
        out["Content-Type"] = content_type
    return out


class RustFsClient:
    """Client S3 path-style pour stocker les fichiers bruts candidats dans RustFS."""

    def __init__(self, config: RustFsConfig) -> None:
        parsed = urlparse(config.endpoint_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise RustFsStorageError("RUSTFS_ENDPOINT_URL invalide (schéma http/https requis).")
        cleaned_bucket = config.bucket.strip("/")
        if not _SAFE_BUCKET_RE.fullmatch(cleaned_bucket):
            raise RustFsStorageError("Nom de bucket RustFS invalide.")
        self._config = config
        self._base_url = config.endpoint_url.rstrip("/")
        self._bucket_ready = False
        self._bucket_lock = Lock()

    def _object_uri(self, storage_key: str) -> str:
        cleaned_key = storage_key.lstrip("/")
        if not _SAFE_STORAGE_KEY_RE.fullmatch(cleaned_key):
            raise RustFsStorageError("Clé d'objet RustFS refusée (format UUID attendu).")
        safe_bucket = quote(self._config.bucket.strip("/"), safe="")
        safe_key = quote(cleaned_key, safe="/")
        return f"/{safe_bucket}/{safe_key}"

    def _bucket_uri(self) -> str:
        safe_bucket = quote(self._config.bucket.strip("/"), safe="")
        return f"/{safe_bucket}"

    def ensure_bucket(self) -> None:
        """Crée le bucket privé dans RustFS s'il n'existe pas encore (idempotent)."""
        if self._bucket_ready:
            return
        with self._bucket_lock:
            if self._bucket_ready:
                return
            uri = self._bucket_uri()
            head_headers = build_sigv4_headers(
                method="HEAD",
                endpoint_url=self._base_url,
                canonical_uri=uri,
                access_key=self._config.access_key,
                secret_key=self._config.secret_key,
                region=self._config.region,
                payload_sha256=_EMPTY_SHA256,
            )
            try:
                with httpx.Client(
                    timeout=self._config.timeout_seconds, follow_redirects=False
                ) as client:
                    head_resp = client.head(f"{self._base_url}{uri}", headers=head_headers)
                    if head_resp.status_code == 200:
                        self._bucket_ready = True
                        return
                    put_headers = build_sigv4_headers(
                        method="PUT",
                        endpoint_url=self._base_url,
                        canonical_uri=uri,
                        access_key=self._config.access_key,
                        secret_key=self._config.secret_key,
                        region=self._config.region,
                        payload_sha256=_EMPTY_SHA256,
                    )
                    put_resp = client.put(f"{self._base_url}{uri}", headers=put_headers)
                    if put_resp.status_code in (200, 204, 409):
                        self._bucket_ready = True
                        logger.info(
                            "Bucket RustFS '%s' prêt sur %s",
                            self._config.bucket,
                            self._base_url,
                        )
                        return
                    raise RustFsStorageError(
                        f"Échec création bucket RustFS '{self._config.bucket}' : "
                        f"HTTP {put_resp.status_code}"
                    )
            except httpx.HTTPError as exc:
                raise RustFsStorageError(f"RustFS injoignable ({self._base_url}) : {exc}") from exc

    def put_object(self, storage_key: str, content: bytes, *, content_type: str) -> None:
        self.ensure_bucket()
        uri = self._object_uri(storage_key)
        payload_hash = hashlib.sha256(content).hexdigest()
        headers = build_sigv4_headers(
            method="PUT",
            endpoint_url=self._base_url,
            canonical_uri=uri,
            access_key=self._config.access_key,
            secret_key=self._config.secret_key,
            region=self._config.region,
            payload_sha256=payload_hash,
            content_type=content_type,
        )
        try:
            with httpx.Client(
                timeout=self._config.timeout_seconds, follow_redirects=False
            ) as client:
                resp = client.put(f"{self._base_url}{uri}", content=content, headers=headers)
            if resp.status_code not in (200, 201, 204):
                raise RustFsStorageError(
                    f"RustFS PUT '{storage_key}' refusé : HTTP {resp.status_code}"
                )
        except httpx.HTTPError as exc:
            raise RustFsStorageError(f"Erreur upload RustFS '{storage_key}' : {exc}") from exc

    def head_object(self, storage_key: str) -> int | None:
        """Retourne la taille en octets si l'objet existe dans RustFS, sinon `None`."""
        uri = self._object_uri(storage_key)
        headers = build_sigv4_headers(
            method="HEAD",
            endpoint_url=self._base_url,
            canonical_uri=uri,
            access_key=self._config.access_key,
            secret_key=self._config.secret_key,
            region=self._config.region,
            payload_sha256=_EMPTY_SHA256,
        )
        try:
            with httpx.Client(
                timeout=self._config.timeout_seconds, follow_redirects=False
            ) as client:
                resp = client.head(f"{self._base_url}{uri}", headers=headers)
            if resp.status_code == 200:
                raw_len = resp.headers.get("content-length")
                return int(raw_len) if raw_len and raw_len.isdigit() else 0
            return None
        except httpx.HTTPError:
            return None

    def get_object_bytes(self, storage_key: str) -> bytes | None:
        uri = self._object_uri(storage_key)
        headers = build_sigv4_headers(
            method="GET",
            endpoint_url=self._base_url,
            canonical_uri=uri,
            access_key=self._config.access_key,
            secret_key=self._config.secret_key,
            region=self._config.region,
            payload_sha256=_EMPTY_SHA256,
        )
        try:
            with httpx.Client(
                timeout=self._config.timeout_seconds, follow_redirects=False
            ) as client:
                resp = client.get(f"{self._base_url}{uri}", headers=headers)
            if resp.status_code == 200:
                return resp.content
            if resp.status_code == 404:
                return None
            raise RustFsStorageError(f"RustFS GET '{storage_key}' : HTTP {resp.status_code}")
        except httpx.HTTPError as exc:
            raise RustFsStorageError(f"Erreur lecture RustFS '{storage_key}' : {exc}") from exc

    def iter_object_chunks(
        self,
        storage_key: str,
        *,
        chunk_size: int = 64 * 1024,
    ) -> Iterator[bytes]:
        uri = self._object_uri(storage_key)
        headers = build_sigv4_headers(
            method="GET",
            endpoint_url=self._base_url,
            canonical_uri=uri,
            access_key=self._config.access_key,
            secret_key=self._config.secret_key,
            region=self._config.region,
            payload_sha256=_EMPTY_SHA256,
        )
        with (
            httpx.Client(timeout=self._config.timeout_seconds, follow_redirects=False) as client,
            client.stream("GET", f"{self._base_url}{uri}", headers=headers) as resp,
        ):
            if resp.status_code != 200:
                raise RustFsStorageError(f"RustFS STREAM '{storage_key}' : HTTP {resp.status_code}")
            yield from resp.iter_bytes(chunk_size=chunk_size)

    def delete_object(self, storage_key: str) -> None:
        uri = self._object_uri(storage_key)
        headers = build_sigv4_headers(
            method="DELETE",
            endpoint_url=self._base_url,
            canonical_uri=uri,
            access_key=self._config.access_key,
            secret_key=self._config.secret_key,
            region=self._config.region,
            payload_sha256=_EMPTY_SHA256,
        )
        try:
            with httpx.Client(
                timeout=self._config.timeout_seconds, follow_redirects=False
            ) as client:
                client.delete(f"{self._base_url}{uri}", headers=headers)
        except httpx.HTTPError:
            logger.debug("Suppression RustFS ignorée pour '%s'", storage_key, exc_info=True)
