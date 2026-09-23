"""
Magneetar Evidence Object Storage — Cloudflare R2 (ADR A2, stage S0)
────────────────────────────────────────────────────────────────────
Evidence bytes live in OBJECT STORAGE, never on container disk. Postgres
holds media keys and metadata; R2 holds the bytes; the owner reaches them
through the API (which fetches server-side), so evidence is reachable by
the owner and nobody else.

Why R2: S3-compatible API (boto3 works unchanged), zero egress fees, and
the same provider already fronts the product (Cloudflare).

FAIL-CLOSED LAW (SYSTEM_PLAN.md rule 4): an unprovisioned backend refuses
to serve rather than falling back to a less durable default. When
``is_configured()`` is False:

- ``put_object`` / ``get_object`` / ``delete_object`` raise ``R2NotConfigured``.
- Callers translate that into a 503 — a RECOVERABLE operator error ("R2 not
  configured") — instead of a 2xx that lies about durability. A silent
  disk fallback is how evidence gets destroyed on the next redeploy.

Ingestion policy: capture-and-validate FIRST (``media_store.validate_media_data``),
then upload. Validation errors (413/415) short-circuit before any network
call, so R2 is never asked to hold a payload the magic-byte gate rejects.

Env vars (all four required — partial config is not configuration):
  MT_R2_ACCOUNT_ID           Cloudflare account ID (builds the endpoint)
  MT_R2_ACCESS_KEY_ID        R2 API token access key
  MT_R2_SECRET_ACCESS_KEY    R2 API token secret
  MT_R2_BUCKET               Bucket name (e.g. magneetar-evidence)

Optional:
  MT_R2_ENDPOINT_URL         Explicit endpoint override (tests / previews)
  MT_R2_PREFIX               Key prefix (default "media")
"""

from __future__ import annotations

import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)


class R2NotConfigured(Exception):
    """Raised when the R2 backend is used without full credentials.

    503, not 500: the request is valid and the operator action (set the
    four MT_R2_* vars) is known and recoverable."""


class StorageUnavailableError(Exception):
    """Raised when R2 IS configured but the operation failed (network,
    auth revoked, bucket gone). Also a 503: the request is valid and the
    system is temporarily unable to hold evidence — retry or alert the
    operator. Never silently swallowed: evidence lost to a swallowed
    error is evidence that never existed."""


# ─── Configuration ──────────────────────────────────────────────────────────

_REQUIRED_VARS = (
    "MT_R2_ACCOUNT_ID",
    "MT_R2_ACCESS_KEY_ID",
    "MT_R2_SECRET_ACCESS_KEY",
    "MT_R2_BUCKET",
)


def is_configured() -> bool:
    """True when all four required R2 variables are set AND non-empty.

    A partially-configured backend (three of four vars) must not pass:
    boto3 would raise 503 deep inside a request path where the evidence
    bytes are already decoded and attached to nothing."""
    return all(os.environ.get(var, "").strip() for var in _REQUIRED_VARS)


def _bucket() -> str:
    return os.environ["MT_R2_BUCKET"].strip()


def _prefix() -> str:
    return os.environ.get("MT_R2_PREFIX", "media").strip().strip("/") or "media"


def _endpoint() -> str:
    explicit = os.environ.get("MT_R2_ENDPOINT_URL", "").strip()
    if explicit:
        return explicit
    account = os.environ["MT_R2_ACCOUNT_ID"].strip()
    return f"https://{account}.r2.cloudflarestorage.com"


def _client():
    """Build a boto3 S3 client pointed at R2.

    Imported lazily so the module stays importable (and every test suite
    runs) in environments where boto3 is not installed; the import error
    surfaces as R2NotConfigured with an actionable message."""
    try:
        import boto3
    except ImportError as exc:  # pragma: no cover - depends on env
        raise R2NotConfigured(
            "boto3 is not installed — R2 evidence storage is unavailable " "(add boto3 to server/requirements.txt)"
        ) from exc

    return boto3.client(
        "s3",
        endpoint_url=_endpoint(),
        aws_access_key_id=os.environ["MT_R2_ACCESS_KEY_ID"].strip(),
        aws_secret_access_key=os.environ["MT_R2_SECRET_ACCESS_KEY"].strip(),
        region_name="auto",  # R2 requires the literal string "auto"
    )


def _require_configured() -> None:
    if not is_configured():
        raise R2NotConfigured(
            "R2 evidence storage is not configured — set MT_R2_ACCOUNT_ID, "
            "MT_R2_ACCESS_KEY_ID, MT_R2_SECRET_ACCESS_KEY and MT_R2_BUCKET"
        )


def _key(rel_path: str) -> str:
    """Object key for a stored relative path. rel_path is the same
    backend-agnostic string the DB stores (e.g. "mt-abc123/uuid.jpg")."""
    return f"{_prefix()}/{rel_path.lstrip('/')}"


# ─── Object operations (fail-closed) ────────────────────────────────────────


def put_object(rel_path: str, data: bytes, content_type: str = "application/octet-stream") -> dict:
    """Upload evidence bytes to R2. Raises R2NotConfigured when unconfigured
    and StorageUnavailableError when the write itself fails."""
    _require_configured()
    key = _key(rel_path)
    try:
        _client().put_object(Bucket=_bucket(), Key=key, Body=data, ContentType=content_type)
    except R2NotConfigured:
        raise
    except Exception as exc:
        logger.error("r2_put_failed", extra={"extra_data": {"key": key, "error": str(exc)}})
        raise StorageUnavailableError(f"Evidence storage write failed: {exc}") from exc
    logger.info("r2_put_object", extra={"extra_data": {"key": key, "size": len(data)}})
    return {"backend": "r2", "bucket": _bucket(), "key": key, "size": len(data)}


def get_object(rel_path: str) -> bytes:
    """Download evidence bytes from R2. Raises R2NotConfigured when
    unconfigured, FileNotFoundError when the object does not exist — the
    same contract as media_store.load_media, so callers need no branching."""
    _require_configured()
    key = _key(rel_path)
    client = _client()
    try:
        response = client.get_object(Bucket=_bucket(), Key=key)
        return response["Body"].read()
    except client.exceptions.NoSuchKey:
        raise FileNotFoundError(rel_path) from None
    except client.exceptions.ClientError as exc:
        # Head-style 404s surface as ClientError with a 404 code rather than
        # NoSuchKey in some R2/boto3 combinations — normalize both.
        code = ""
        try:
            code = exc.response.get("Error", {}).get("Code", "")
        except AttributeError:
            pass
        if code in ("NoSuchKey", "404", "NotFound"):
            raise FileNotFoundError(rel_path) from None
        logger.error("r2_get_failed", extra={"extra_data": {"key": key, "error": str(exc)}})
        raise StorageUnavailableError(f"Evidence storage read failed: {exc}") from exc
    except Exception as exc:
        logger.error("r2_get_failed", extra={"extra_data": {"key": key, "error": str(exc)}})
        raise StorageUnavailableError(f"Evidence storage read failed: {exc}") from exc


def delete_object(rel_path: str) -> None:
    """Delete evidence bytes from R2. Missing objects are fine (the DB row
    is the source of truth), mirroring delete_media_file's tolerance."""
    _require_configured()
    key = _key(rel_path)
    try:
        _client().delete_object(Bucket=_bucket(), Key=key)
    except R2NotConfigured:
        raise
    except Exception as exc:
        logger.error("r2_delete_failed", extra={"extra_data": {"key": key, "error": str(exc)}})
        raise StorageUnavailableError(f"Evidence storage delete failed: {exc}") from exc
    logger.info("r2_delete_object", extra={"extra_data": {"key": key}})


def head_object(rel_path: str) -> Optional[dict]:
    """Metadata for a stored object (used by the deploy verification drill).
    Returns None when the object does not exist."""
    _require_configured()
    key = _key(rel_path)
    try:
        response = _client().head_object(Bucket=_bucket(), Key=key)
        return {"size": response["ContentLength"], "content_type": response["ContentType"]}
    except Exception:
        return None
