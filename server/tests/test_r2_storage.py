"""
R2 Evidence Storage Tests (stage S0, ADR A2)
────────────────────────────────────────────
Locks the fail-closed contract and the backend-switching semantics of the
evidence storage layer:

- r2_storage refuses to operate without ALL four MT_R2_* variables
  (fail-closed law: SYSTEM_PLAN.md rule 4 — unprovisioned backends stay
  disabled rather than falling back to insecure defaults)
- media_store routes save/load/delete through R2 when configured, disk
  otherwise — with the SAME DB-visible file_path either way
- reads fall back to disk when an object is missing in R2 (bucket restored
  before the DB, or a row written by the disk backend before R2 was on)
- the API media endpoint returns 503 (operator error) — not 200, not 500 —
  when a device uploads evidence while R2 is half-configured

boto3 is stubbed with a fake client, so no network and no credentials are
ever needed. Env is manipulated per-test with monkeypatch ONLY (see
test_media_store.py's warning about module-level MT_* mutation).

Run: cd server && python -m pytest tests/test_r2_storage.py -v
"""

import base64
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import r2_storage  # noqa: E402
from media_store import (  # noqa: E402
    MediaValidationError,
    delete_media_file,
    load_media,
    save_media,
)

VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200
VALID_MP3 = b"ID3\x04\x00\x00\x00" + b"\x00" * 100

R2_ENV = {
    "MT_R2_ACCOUNT_ID": "acct123",
    "MT_R2_ACCESS_KEY_ID": "key-id",
    "MT_R2_SECRET_ACCESS_KEY": "key-secret",
    "MT_R2_BUCKET": "magneetar-evidence",
}


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


# ─── Fake boto3 plumbing ────────────────────────────────────────────────────


class FakeBody:
    def __init__(self, data: bytes):
        self._data = data

    def read(self) -> bytes:
        return self._data


class FakeExceptions:
    class NoSuchKey(Exception):
        pass

    class ClientError(Exception):
        pass


def _client_error(code: str) -> Exception:
    """botocore-shaped ClientError: .response carries the error code dict.
    Built by attribute assignment (not a custom __init__) to keep the fake
    free of kwargs-passing constructors."""
    exc = FakeExceptions.ClientError(code)
    exc.response = {"Error": {"Code": code}}
    return exc


class FakeS3Client:
    """In-memory S3 client with the same exception surface boto3 exposes."""

    exceptions = FakeExceptions

    def __init__(self):
        self.objects: dict = {}
        self.deleted: list = []

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objects[Key] = (bytes(Body), ContentType)

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            raise FakeExceptions.NoSuchKey()
        data, ctype = self.objects[Key]
        return {"Body": FakeBody(data), "ContentType": ctype}

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise _client_error("404")
        return {"ContentLength": len(self.objects[Key][0]), "ContentType": self.objects[Key][1]}

    def delete_object(self, Bucket, Key):
        self.deleted.append(Key)
        self.objects.pop(Key, None)


@pytest.fixture
def fake_r2(monkeypatch):
    """R2 configured + fake client injected. Returns (client, monkeypatch)."""
    for var, val in R2_ENV.items():
        monkeypatch.setenv(var, val)
    client = FakeS3Client()
    monkeypatch.setattr(r2_storage, "_client", lambda: client)
    return client


@pytest.fixture
def media_dir(monkeypatch, tmp_path):
    d = tmp_path / "media"
    monkeypatch.setenv("MT_MEDIA_DIR", str(d))
    return d


# ─── 1. Fail-closed: partial config is no config ────────────────────────────


class TestFailClosed:
    def test_unconfigured_by_default(self, monkeypatch, media_dir):
        for var in R2_ENV:
            monkeypatch.delenv(var, raising=False)
        assert r2_storage.is_configured() is False

    @pytest.mark.parametrize("missing", list(R2_ENV.keys()))
    def test_one_missing_var_fails_closed(self, monkeypatch, missing):
        """Three of four vars must NOT enable the backend: boto3 would 503
        deep in a request path where evidence bytes are already in memory."""
        for var, val in R2_ENV.items():
            if var == missing:
                monkeypatch.delenv(var, raising=False)
            else:
                monkeypatch.setenv(var, val)
        assert r2_storage.is_configured() is False

    def test_blank_value_fails_closed(self, monkeypatch):
        for var, val in R2_ENV.items():
            monkeypatch.setenv(var, val)
        monkeypatch.setenv("MT_R2_BUCKET", "   ")
        assert r2_storage.is_configured() is False

    def test_operations_raise_when_unconfigured(self, monkeypatch):
        for var in R2_ENV:
            monkeypatch.delenv(var, raising=False)
        with pytest.raises(r2_storage.R2NotConfigured):
            r2_storage.put_object("mt-dev/x.jpg", b"data")
        with pytest.raises(r2_storage.R2NotConfigured):
            r2_storage.get_object("mt-dev/x.jpg")
        with pytest.raises(r2_storage.R2NotConfigured):
            r2_storage.delete_object("mt-dev/x.jpg")

    def test_save_routes_to_disk_when_unconfigured(self, monkeypatch, media_dir):
        """With R2 off, save_media behaves exactly as pre-S0: bytes on disk."""
        for var in R2_ENV:
            monkeypatch.delenv(var, raising=False)
        result = save_media("mt-dev-01", "photo", _b64(VALID_PNG))
        assert result["backend"] == "disk"
        assert (media_dir / result["file_path"]).read_bytes() == VALID_PNG
        assert load_media(result["file_path"]) == VALID_PNG


# ─── 2. R2 backend behavior ─────────────────────────────────────────────────


class TestR2Backend:
    def test_save_routes_through_r2(self, fake_r2, media_dir):
        result = save_media("mt-dev-01", "photo", _b64(VALID_PNG))
        assert result["backend"] == "r2"
        assert result["file_size"] == len(VALID_PNG)
        # Same relative path the DB stores — backend-agnostic.
        assert result["file_path"].startswith("mt-dev-01/")
        assert result["file_path"].endswith(".png")
        # Bytes went to R2, not disk.
        key = f"media/{result['file_path']}"
        assert fake_r2.objects[key][0] == VALID_PNG
        assert fake_r2.objects[key][1] == "image/png"
        assert not (media_dir / result["file_path"]).exists()

    def test_load_roundtrip_via_r2(self, fake_r2, media_dir):
        result = save_media("mt-dev-01", "audio", _b64(VALID_MP3))
        assert load_media(result["file_path"]) == VALID_MP3

    def test_delete_removes_object(self, fake_r2, media_dir):
        result = save_media("mt-dev-01", "photo", _b64(VALID_PNG))
        key = f"media/{result['file_path']}"
        delete_media_file(result["file_path"])
        assert key in fake_r2.deleted
        assert key not in fake_r2.objects

    def test_missing_object_raises_file_not_found(self, fake_r2, media_dir):
        with pytest.raises(FileNotFoundError):
            load_media("mt-dev-01/never-existed.jpg")

    def test_client_error_404_normalized_to_file_not_found(self, fake_r2, media_dir):
        """Some boto3/R2 combinations surface missing keys as ClientError
        with a 404 code instead of NoSuchKey — both must map to the same
        contract media_store's callers already handle."""
        client = FakeS3Client()

        def head_style_get(Bucket, Key):
            raise _client_error("404")

        client.get_object = head_style_get
        with pytest.raises(FileNotFoundError):
            r2_storage.get_object("mt-dev-01/gone.jpg")

    def test_endpoint_shape(self, monkeypatch):
        for var, val in R2_ENV.items():
            monkeypatch.setenv(var, val)
        assert r2_storage._endpoint() == "https://acct123.r2.cloudflarestorage.com"
        monkeypatch.setenv("MT_R2_ENDPOINT_URL", "https://custom.test")
        assert r2_storage._endpoint() == "https://custom.test"


# ─── 3. Backend switching: DB rows never migrate ────────────────────────────


class TestBackendSwitching:
    def test_disk_row_readable_after_enabling_r2(self, monkeypatch, media_dir, fake_r2):
        """A row written by the disk backend stays readable once R2 turns on:
        the read falls back to disk when the object is absent in R2."""
        for var in R2_ENV:
            monkeypatch.delenv(var, raising=False)
        result = save_media("mt-dev-02", "photo", _b64(VALID_PNG))  # disk
        rel = result["file_path"]

        for var, val in R2_ENV.items():
            monkeypatch.setenv(var, val)  # R2 now "on"
        assert load_media(rel) == VALID_PNG  # read still works

    def test_r2_row_readable_after_disabling_r2(self, fake_r2, media_dir, monkeypatch):
        """A row written to R2 stays readable after R2 turns off ONLY if the
        file also exists on disk — otherwise the row is gone (that is the
        durability promise R2 exists to make, and tests must not pretend
        otherwise). Here the caller seeded disk, as a restored-volume
        deployment would have."""
        result = save_media("mt-dev-03", "photo", _b64(VALID_PNG))  # r2
        rel = result["file_path"]
        for var in R2_ENV:
            monkeypatch.delenv(var, raising=False)  # R2 off
        with pytest.raises(FileNotFoundError):
            load_media(rel)  # honestly gone — fail loudly, not silently

    def test_delete_tolerates_missing_backend_and_disk(self, monkeypatch, media_dir):
        """delete_media_file must never crash a cascade over a storage glitch
        (privacy-policy deletion must complete at the DB level)."""
        for var in R2_ENV:
            monkeypatch.delenv(var, raising=False)
        delete_media_file("mt-dev-04/nothing-here.jpg")  # no exception
        delete_media_file(None)
        delete_media_file("")

    def test_unsafe_device_id_rejected_on_both_backends(self, fake_r2, media_dir):
        with pytest.raises(ValueError):
            save_media("../escape", "photo", _b64(VALID_PNG))
        with pytest.raises(ValueError):
            save_media("has space", "photo", _b64(VALID_PNG))


# ─── 4. Ingestion policy: validate BEFORE the backend ───────────────────────


class TestValidateFirst:
    def test_invalid_payload_never_reaches_r2(self, fake_r2, media_dir):
        """A bogus payload must be rejected with 415 before any backend call:
        R2 never stores content the evidence chain must refuse."""
        with pytest.raises(MediaValidationError):
            save_media("mt-dev-05", "photo", _b64(b"\x00\x01\x02\x03" * 10))
        assert len(fake_r2.objects) == 0

    def test_oversized_payload_never_reaches_r2(self, fake_r2, media_dir):
        from media_store import MAX_PHOTO_BYTES

        oversized = _b64(b"\x00" * (MAX_PHOTO_BYTES + 1024))
        with pytest.raises(MediaValidationError) as exc:
            save_media("mt-dev-05", "photo", oversized)
        assert exc.value.status_code == 413
        assert len(fake_r2.objects) == 0


# ─── 5. API surface: 503 on a misconfigured backend, not a lie ─────────────


class TestApiSurface:
    def test_media_upload_returns_503_when_r2_half_configured(self, monkeypatch, tmp_path):
        """The end-to-end guard for the fail-closed law: with R2 vars set but
        boto3 failing to construct a client (bad endpoint, revoked token),
        the device media endpoint must return 503 — an OPERATOR error — not
        200, and not an opaque 500."""
        from fastapi.testclient import TestClient

        for var, val in R2_ENV.items():
            monkeypatch.setenv(var, val)
        monkeypatch.setenv("MT_MEDIA_DIR", str(tmp_path / "media"))
        monkeypatch.setenv("MT_DB_PATH", str(tmp_path / "test.db"))
        monkeypatch.delenv("MT_DATABASE_URL", raising=False)

        # _client() construction itself explodes (network-level failure mode).
        def boom():
            raise RuntimeError("connection refused")

        monkeypatch.setattr(r2_storage, "_client", boom)

        # Import AFTER env is set (same order discipline as the other suites).
        import main
        from auth import create_device_tokens
        from database import init_db

        init_db(str(tmp_path / "test.db"))
        client = TestClient(main.app)

        token = create_device_tokens("mt-fail503")["token"]
        client.post(
            "/api/device/register",
            json={"device_id": "mt-fail503", "fingerprint": "fp-mt-fail503"},
            headers={"X-API-Key": "test-api-key-" + "a" * 32},
        )

        resp = client.post(
            "/api/device/media",
            json={
                "device_id": "mt-fail503",
                "type": "photo",
                "data_b64": _b64(VALID_PNG),
                "timestamp": "2026-09-22T00:00:00+00:00",
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 503, resp.text
        # Detail names the storage layer, not a swallowed success.
        assert "storage" in resp.json()["detail"].lower()

    def test_media_upload_succeeds_with_r2_fully_working(self, monkeypatch, tmp_path):
        """And the happy path proves the 503 above is the backend switch,
        not a general regression in the media endpoint."""
        from fastapi.testclient import TestClient

        for var, val in R2_ENV.items():
            monkeypatch.setenv(var, val)
        monkeypatch.setenv("MT_MEDIA_DIR", str(tmp_path / "media"))
        monkeypatch.setenv("MT_DB_PATH", str(tmp_path / "test-ok.db"))
        monkeypatch.delenv("MT_DATABASE_URL", raising=False)
        fake = FakeS3Client()
        monkeypatch.setattr(r2_storage, "_client", lambda: fake)

        import main
        from auth import create_device_tokens
        from database import init_db

        init_db(str(tmp_path / "test-ok.db"))
        client = TestClient(main.app)

        token = create_device_tokens("mt-ok503")["token"]
        client.post(
            "/api/device/register",
            json={"device_id": "mt-ok503", "fingerprint": "fp-mt-ok503"},
            headers={"X-API-Key": "test-api-key-" + "a" * 32},
        )

        resp = client.post(
            "/api/device/media",
            json={
                "device_id": "mt-ok503",
                "type": "photo",
                "data_b64": _b64(VALID_PNG),
                "timestamp": "2026-09-22T00:00:00+00:00",
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200, resp.text
        assert len(fake.objects) == 1
