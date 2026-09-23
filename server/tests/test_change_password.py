"""
Change Password Tests (P1.3 / D6)
─────────────────────────────────
Locks the contract of POST /api/auth/change-password:

- happy path: rotate + fresh tokens + new password logs in
- step-up: wrong/missing current password rejected (401/400)
- strength: weak new password rejected (422/400)
- same-as-current rejected (400)
- operator/API-key actors rejected (403) — no password to rotate
- unauthenticated rejected (401)
- rate limit: 5 step-up failures / 15 min → 429 (bucket shared with 2FA)
- login still works after rotation (old hash replaced, not duplicated)

Runs with the same module-eviction harness as test_auth_flow_integration.py,
because user_security's get_db_context binding must point at THIS file's DB.
"""

import os
import secrets
import sys
import tempfile

import pytest

# ─── Generation policy (P1.7 interference discipline) ────────────────────────
# The older auth suites evict + re-import config/database/main at collection,
# so by the time ANY module body runs, sys.modules holds ONE internally-
# consistent "generation" (same DB, same app). Evicting AGAIN here would
# re-point sys.modules at a third generation and silently break the other
# suites' sys.modules-based fixtures (their fixtures would clear rate_limits
# in a DB their app doesn't use → order-dependent 429s). So this file
# JOINS the running generation when one exists, and only mints its own env
# + DB when imported first (solo runs).
_JOINED_EXISTING_GENERATION = "database" in sys.modules and "main" in sys.modules

if not _JOINED_EXISTING_GENERATION:
    _test_db_fd, _test_db_path = tempfile.mkstemp(suffix=".db")
    os.close(_test_db_fd)
    os.environ["MT_API_KEY"] = "test-api-key-" + "a" * 32
    os.environ["MT_JWT_SECRET"] = "test-jwt-secret-" + "b" * 64
    os.environ["MT_ENCRYPTION_KEY"] = "e" * 64
    os.environ["MT_DB_PATH"] = _test_db_path

import database  # noqa: E402

if not _JOINED_EXISTING_GENERATION:
    from database import init_db  # noqa: E402

    init_db(database.DB_PATH)

from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402

client = TestClient(app)

STRONG_PASSWORD = "SecurePass123!"
ROTATED_PASSWORD = "RotatedPass456!"


@pytest.fixture(autouse=True)
def _clear_rate_buckets():
    """Clear rate limits before each test.

    Uses THIS module's `database` binding — the same generation as the
    `main.app` imported right next to it — never sys.modules.get("database"),
    which other files' evictions can re-point elsewhere between collection
    and execution.
    """
    with database.get_db_context() as conn:
        conn.execute("DELETE FROM rate_limits")
        conn.commit()
    yield


def _register_and_login(email: str) -> dict:
    """Register a fresh user and return the login response's token dict."""
    reg = client.post(
        "/api/auth/register",
        json={"email": email, "password": STRONG_PASSWORD, "display_name": "Rotator"},
    )
    assert reg.status_code == 200, reg.text
    login = client.post("/api/auth/user/login", json={"email": email, "password": STRONG_PASSWORD})
    assert login.status_code == 200, login.text
    return login.json()


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


class TestChangePasswordHappyPath:
    def test_rotate_then_new_password_logs_in(self):
        email = f"chg-{secrets.token_hex(4)}@test.dev"
        tokens = _register_and_login(email)

        resp = client.post(
            "/api/auth/change-password",
            json={"current_password": STRONG_PASSWORD, "new_password": ROTATED_PASSWORD},
            headers=_auth(tokens["token"]),
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["token_type"] == "bearer"
        assert body["token"] and body["refresh_token"]

        # The rotated password must now log in; the old one must not.
        old_login = client.post("/api/auth/user/login", json={"email": email, "password": STRONG_PASSWORD})
        assert old_login.status_code == 401
        new_login = client.post("/api/auth/user/login", json={"email": email, "password": ROTATED_PASSWORD})
        assert new_login.status_code == 200, new_login.text

    def test_old_session_token_still_accepted_after_rotation(self):
        """Documented behavior (see route docstring): other sessions are not
        revoked until S3's cookie redesign. The rotated response's fresh
        tokens keep the current session alive either way."""
        email = f"chg-{secrets.token_hex(4)}@test.dev"
        tokens = _register_and_login(email)
        resp = client.post(
            "/api/auth/change-password",
            json={"current_password": STRONG_PASSWORD, "new_password": ROTATED_PASSWORD},
            headers=_auth(tokens["token"]),
        )
        assert resp.status_code == 200
        me = client.get("/api/auth/me", headers=_auth(tokens["token"]))
        assert me.status_code == 200, me.text


class TestChangePasswordRejections:
    def test_wrong_current_password_401(self):
        email = f"chg-{secrets.token_hex(4)}@test.dev"
        tokens = _register_and_login(email)
        resp = client.post(
            "/api/auth/change-password",
            json={"current_password": "WrongPass123!", "new_password": ROTATED_PASSWORD},
            headers=_auth(tokens["token"]),
        )
        assert resp.status_code == 401

    def test_missing_current_password_400(self):
        email = f"chg-{secrets.token_hex(4)}@test.dev"
        tokens = _register_and_login(email)
        resp = client.post(
            "/api/auth/change-password",
            json={"new_password": ROTATED_PASSWORD},
            headers=_auth(tokens["token"]),
        )
        assert resp.status_code == 422  # pydantic required field

    def test_empty_current_password_400(self):
        email = f"chg-{secrets.token_hex(4)}@test.dev"
        tokens = _register_and_login(email)
        resp = client.post(
            "/api/auth/change-password",
            json={"current_password": "", "new_password": ROTATED_PASSWORD},
            headers=_auth(tokens["token"]),
        )
        assert resp.status_code in (400, 422)

    def test_weak_new_password_rejected(self):
        email = f"chg-{secrets.token_hex(4)}@test.dev"
        tokens = _register_and_login(email)
        for weak in ("short1A", "alllowercase1", "NO-DIGITS-HERE", "SecurePass123!"):
            resp = client.post(
                "/api/auth/change-password",
                json={"current_password": STRONG_PASSWORD, "new_password": weak},
                headers=_auth(tokens["token"]),
            )
            assert resp.status_code in (400, 422), f"{weak} should be rejected: {resp.text}"
        # The password must be unchanged after all the failed attempts.
        still_old = client.post("/api/auth/user/login", json={"email": email, "password": STRONG_PASSWORD})
        assert still_old.status_code == 200

    def test_same_as_current_rejected_400(self):
        email = f"chg-{secrets.token_hex(4)}@test.dev"
        tokens = _register_and_login(email)
        resp = client.post(
            "/api/auth/change-password",
            json={"current_password": STRONG_PASSWORD, "new_password": STRONG_PASSWORD},
            headers=_auth(tokens["token"]),
        )
        assert resp.status_code == 400
        assert "different" in resp.json()["detail"].lower()


class TestChangePasswordAuthBoundary:
    def test_unauthenticated_401(self):
        resp = client.post(
            "/api/auth/change-password",
            json={"current_password": STRONG_PASSWORD, "new_password": ROTATED_PASSWORD},
        )
        assert resp.status_code == 401

    def test_api_key_actor_rejected(self):
        """Operator/API-key sessions have no account password — the endpoint
        must refuse them rather than rotate some nonexistent credential.
        X-API-Key no longer authenticates user routes (F-02), so this is 401."""
        import config

        resp = client.post(
            "/api/auth/change-password",
            json={"current_password": STRONG_PASSWORD, "new_password": ROTATED_PASSWORD},
            headers={"X-API-Key": config.settings.API_KEY},
        )
        assert resp.status_code == 401


class TestChangePasswordRateLimit:
    def test_repeated_wrong_current_password_hits_429(self):
        """Step-up bucket is 10 attempts / minute per actor
        (check_password_verify_rate_limit) — shared with media/account
        deletion. The 11th step-up must be refused outright."""
        email = f"chg-{secrets.token_hex(4)}@test.dev"
        tokens = _register_and_login(email)
        codes = []
        for _ in range(12):
            resp = client.post(
                "/api/auth/change-password",
                json={"current_password": "WrongPass123!", "new_password": ROTATED_PASSWORD},
                headers=_auth(tokens["token"]),
            )
            codes.append(resp.status_code)
        assert 429 in codes, f"expected a 429 in {codes}"
