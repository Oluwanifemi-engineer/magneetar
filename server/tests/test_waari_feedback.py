"""
Waari Stage A — feedback capture tests

The label store is the foundation of the learned scoring layers: every
theft-class alert should be resolvable to a verdict, through the dashboard,
the SMS YES/NO reply channel, or the recover button. These tests pin:

1. POST feedback (validation, RBAC, alert scoping, history)
2. Pending-ask dedup (one incident across 4 channel rows = one ask)
3. SMS YES/NO conversational replies (parsing, sender matching, window)
4. The recover button records a confirmed_theft label
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# File-scoped temp DB (same preamble pattern as test_heartbeat_theft.py) so
# devices/users from other runs or files never leak into these assertions —
# the repo's magneetar.db would carry devices like waari-fb-dev-1 forever.
_test_db_fd, _test_db_path = tempfile.mkstemp(suffix=".db")
os.close(_test_db_fd)
os.environ["MT_DB_PATH"] = _test_db_path

# Set test environment BEFORE imports (same preamble pattern as test_waari.py).
# The per-IP registration rate limit must be effectively unbounded here: the
# fixtures register fresh users across many tests from the same test-client
# IP, and the DB-backed limiter (rate_limits table) persists within the file.
os.environ["MT_RATE_REGISTER_ATTEMPTS"] = "100000"
os.environ["MT_RATE_REGISTER_WINDOW_MINUTES"] = "1"
os.environ.setdefault("MT_API_KEY", "test-api-key-" + "a" * 32)
os.environ.setdefault("MT_DEVICE_KEY", "test-device-key-" + "c" * 32)
os.environ.setdefault("MT_JWT_SECRET", "test-jwt-secret-" + "b" * 64)
os.environ.setdefault("MT_ENCRYPTION_KEY", "e" * 64)

import config  # noqa: E402 (env set above)

config.settings.DB_PATH = _test_db_path

import database  # noqa: E402

database.DB_PATH = _test_db_path

from database import init_db  # noqa: E402

init_db(_test_db_path)

from datetime import datetime, timedelta, timezone  # noqa: E402

import pytest  # noqa: E402

# ─── Pure-logic: SMS reply parser ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "body,expected",
    [
        ("YES", "false_alarm"),
        ("yes", "false_alarm"),
        ("y", "false_alarm"),
        (" Yes ", "false_alarm"),
        ("NO", "confirmed_theft"),
        ("no", "confirmed_theft"),
        ("n", "confirmed_theft"),
        ("maybe", None),
        ("MT-ACK #1 executed", None),  # acks belong to the other parser
        ("", None),
    ],
)
def test_parse_waari_reply(body, expected):
    from routes.sms import _parse_waari_reply

    assert _parse_waari_reply(body) == expected


# ─── API: record + validate feedback ──────────────────────────────────────────


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    from main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture()
def user_headers(client):
    """Register a user and return Authorization headers."""
    import uuid

    email = f"waari-fb-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/register", json={"email": email, "password": "Passw0rd!"})
    assert r.status_code == 200, r.text
    data = r.json()
    return {"Authorization": f"Bearer {data['token']}"}, data


TEST_API_KEY = "test-api-key-" + "a" * 32
TEST_DEVICE_KEY = "test-device-key-" + "c" * 32


def api_key_headers() -> dict:
    return {"x-api-key": TEST_API_KEY}


def _make_alert(conn, device_id: str, alert_type: str = "theft_detected", sent_at: str = None) -> int:
    cur = conn.execute(
        "INSERT INTO alerts (device_id, alert_type, channel, recipient, message, delivered, sent_at) "
        "VALUES (?, ?, 'sms', '+2348000000000', 'test ask text', 1, ?)",
        (device_id, alert_type, sent_at or datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    return cur.lastrowid


def test_submit_feedback_requires_known_label(client, user_headers):
    headers, _ = user_headers
    r = client.post(
        "/api/dashboard/devices/nope-device/waari-feedback",
        json={"label": "sounds_fine"},
        headers=headers,
    )
    assert r.status_code in (400, 403, 404)  # 400 label validation / 403 device access


def test_submit_feedback_rejects_auto_recovered_from_humans(client, user_headers):
    headers, _ = user_headers
    r = client.post(
        "/api/dashboard/devices/any-device/waari-feedback",
        json={"label": "auto_recovered"},
        headers=headers,
    )
    assert r.status_code == 400


def _register_and_claim(client, headers: dict, device_id: str) -> dict:
    """Register a device (API-key path) and link it to the user's account.
    Registration with the user's bearer token in the same call sets owner_id
    directly (see register_device's dual-auth path)."""
    r = client.post(
        "/api/device/register",
        headers={**api_key_headers(), **headers},
        json={
            "device_id": device_id,
            "fingerprint": f"fp-{device_id}",
            "model": "Test Phone",
            "device_key": TEST_DEVICE_KEY,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_submit_feedback_full_cycle(client, user_headers):
    """Register → claim device → simulate alert → POST verdict → verify history
    and that the ask disappears."""
    headers, _ = user_headers
    from database import get_db_context

    _register_and_claim(client, headers, "waari-fb-dev-1")

    with get_db_context() as conn:
        alert_id = _make_alert(conn, "waari-fb-dev-1")

    r = client.post(
        "/api/dashboard/devices/waari-fb-dev-1/waari-feedback",
        json={"label": "false_alarm", "alert_id": alert_id, "waari_score": 65, "threat_level": "HIGH"},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["label"] == "false_alarm"

    r = client.get(
        "/api/dashboard/devices/waari-fb-dev-1/waari-feedback",
        headers=headers,
    )
    assert r.status_code == 200
    history = r.json()["feedback"]
    assert len(history) == 1
    assert history[0]["label"] == "false_alarm"
    assert history[0]["source"] == "dashboard"
    assert history[0]["waari_score"] == 65
    assert history[0]["alert_id"] == alert_id

    # The ask is now answered.
    r = client.get("/api/dashboard/waari/asks", headers=headers)
    assert r.status_code == 200
    ask_device_ids = [a["device_id"] for a in r.json()["asks"]]
    assert "waari-fb-dev-1" not in ask_device_ids


def test_pending_ask_dedup_across_channels(client, user_headers):
    """One incident = one alerts row PER channel; the ask feed must show ONE
    pending ask for it (canonical-incident convention, test_sim_change.py)."""
    headers, _ = user_headers
    from database import get_db_context

    _register_and_claim(client, headers, "waari-fb-dev-2")

    now = datetime.now(timezone.utc).isoformat()
    with get_db_context() as conn:
        for ch in ("email", "sms", "whatsapp", "push"):  # one incident, 4 channel rows
            conn.execute(
                "INSERT INTO alerts (device_id, alert_type, channel, recipient, message, delivered, sent_at) "
                "VALUES (?, 'theft_detected', ?, '+2348000000000', 'ask', 1, ?)",
                ("waari-fb-dev-2", ch, now),
            )
        conn.commit()

    r = client.get("/api/dashboard/waari/asks", headers=headers)
    assert r.status_code == 200
    matching = [a for a in r.json()["asks"] if a["device_id"] == "waari-fb-dev-2"]
    assert len(matching) == 1, f"expected 1 deduped ask, got {len(matching)}"


def test_old_alert_outside_ask_window_not_listed(client, user_headers):
    headers, _ = user_headers
    from database import get_db_context

    _register_and_claim(client, headers, "waari-fb-dev-3")

    old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    with get_db_context() as conn:
        _make_alert(conn, "waari-fb-dev-3", sent_at=old)

    r = client.get("/api/dashboard/waari/asks", headers=headers)
    assert r.status_code == 200
    assert "waari-fb-dev-3" not in [a["device_id"] for a in r.json()["asks"]]


# ─── SMS reply path ───────────────────────────────────────────────────────────


def test_sms_reply_records_verdict(client, user_headers):
    """A YES reply from the device's sms_phone records false_alarm."""
    headers, _ = user_headers
    from database import get_db_context

    _register_and_claim(client, headers, "waari-fb-dev-4")

    with get_db_context() as conn:
        alert_id = _make_alert(conn, "waari-fb-dev-4")
        conn.execute("UPDATE devices SET sms_phone='+2348081470111' WHERE id='waari-fb-dev-4'")
        conn.commit()

    from routes.sms import _handle_waari_reply

    result = _handle_waari_reply("+2348081470111", "false_alarm")
    assert result["status"] == "recorded"
    assert result["label"] == "false_alarm"

    with get_db_context() as conn:
        row = conn.execute(
            "SELECT label, source, alert_id FROM waari_feedback WHERE device_id='waari-fb-dev-4'"
        ).fetchone()
        assert row is not None
        assert row["label"] == "false_alarm"
        assert row["source"] == "sms_reply"
        assert row["alert_id"] == alert_id


def test_sms_reply_from_unknown_number_ignored():
    from routes.sms import _handle_waari_reply

    result = _handle_waari_reply("+2349990001111", "false_alarm")
    assert result["status"] == "unknown_sender"


def test_sms_reply_no_pending_ask_noop(client, user_headers):
    headers, _ = user_headers
    from database import get_db_context

    _register_and_claim(client, headers, "waari-fb-dev-5")

    with get_db_context() as conn:
        conn.execute("UPDATE devices SET sms_phone='+2348081470112' WHERE id='waari-fb-dev-5'")
        conn.commit()

    from routes.sms import _handle_waari_reply

    result = _handle_waari_reply("+2348081470112", "false_alarm")
    assert result["status"] == "no_pending_ask"


# ─── Recover button records the label ────────────────────────────────────────


def test_recover_records_confirmed_theft(client, user_headers):
    headers, _ = user_headers
    from database import get_db_context

    _register_and_claim(client, headers, "waari-fb-dev-6")
    r = client.post("/api/dashboard/devices/waari-fb-dev-6/recover", headers=headers)
    assert r.status_code == 200, r.text

    with get_db_context() as conn:
        rows = conn.execute("SELECT label, source FROM waari_feedback WHERE device_id='waari-fb-dev-6'").fetchall()
        assert any(r["label"] == "confirmed_theft" and r["source"] == "dashboard" for r in rows)


# ─── Schema parity: fresh DB has the table ───────────────────────────────────


def test_waari_feedback_table_exists():
    from database import get_db_context

    with get_db_context() as conn:
        row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='waari_feedback'").fetchone()
        assert row is not None
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(waari_feedback)").fetchall()}
        assert {
            "id",
            "device_id",
            "alert_id",
            "label",
            "source",
            "waari_score",
            "threat_level",
            "anomalies",
            "responded_by",
            "created_at",
        }.issubset(cols)
