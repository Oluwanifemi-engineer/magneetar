"""
Magneetar SIM-Change Detection Tests

The Android app detects a SIM swap permission-free (ACTION_SIM_STATE_CHANGED +
TelephonyManager.getSimOperator()/getSimOperatorName() — no READ_PHONE_STATE,
so it works identically on the Play and sideload flavors) and reports it
exactly once on the telemetry or heartbeat path. The server must:

  1. fire the always-deliver `sim_changed` alert IMMEDIATELY — not only when
     the theft score accumulates to the confirmation threshold (sim_changed
     alone scores 35/80, so without the direct alert an owner would never be
     told about a SIM swap);
  2. dedupe repeated/queued replays so one incident = one alert;
  3. keep scoring the signal through Waari (existing behavior);
  4. not alert on normal pings (sim_changed=false).

ROBUSTNESS NOTE — lazy imports: several test files (test_e2e and this one)
set env vars + evict config/database/main from sys.modules at IMPORT time.
Module-level bindings made before a later file's eviction go stale (a dead
database module instance), and the alert engine's `_log_alert` deliberately
does `from database import get_db_context` AT CALL TIME so it follows the
CURRENT module. Every helper here therefore resolves app/auth/database
lazily inside the function — the exact convention documented in
server/alerts.py / test_e2e.py — so this suite passes regardless of whether
it is collected before or after test_e2e in the same pytest process.
"""

import os
import sys
import tempfile

# Set test environment BEFORE any imports
_test_db_fd, test_db_path = tempfile.mkstemp(suffix=".db")
os.close(_test_db_fd)

os.environ["MT_API_KEY"] = "test-api-key-" + "a" * 32
os.environ["MT_JWT_SECRET"] = "test-jwt-secret-" + "b" * 64
os.environ["MT_ENCRYPTION_KEY"] = "e" * 64  # fixed: cross-generation decryption (see conftest.py)
os.environ["MT_DB_PATH"] = test_db_path

# Clear cached modules so they re-import with new env vars (same list as
# test_e2e.py — anything binding config/database at module level).
for mod_name in list(sys.modules.keys()):
    if (
        mod_name.startswith("config")
        or mod_name.startswith("database")
        or mod_name == "main"
        or mod_name == "auth"
        or mod_name == "models"
        or mod_name.startswith("logging_config")
        or mod_name == "waari"
        or mod_name == "alerts"
        or mod_name == "evidence"
        or mod_name == "encryption"
        or mod_name.startswith("routes")
        or mod_name == "websocket_manager"
        or mod_name == "user_auth"
        or mod_name == "evidence_pdf"
        or mod_name == "database_postgres"
        or mod_name == "data_export"
        or mod_name == "archive_monitor"
        or mod_name == "offline_monitor"
        or mod_name == "user_security"
        or mod_name == "media_store"
    ):
        del sys.modules[mod_name]

# Imported ONLY to establish the isolation baseline (init the temp DB). All
# per-test access goes through the lazy helpers below.
import database  # noqa: E402  (env set above)

database.init_db(test_db_path)


# ─── Lazy helpers (see module docstring — robust to test_e2e eviction) ───────


def _current_api_key() -> str:
    """The API key the CURRENT config was built with.

    Reading os.environ at call time is NOT safe: some test files (e.g.
    test_waari.py) overwrite env vars at import WITHOUT evicting modules,
    so the live env can diverge from the key baked into the imported app's
    config. Resolving the current config module keeps register/validate
    consistent regardless of collection order.
    """
    import config  # noqa: F401

    return config.settings.API_KEY


def _client():
    """A TestClient bound to the CURRENT main app (re-import resolves the
    post-eviction module, keeping registrations + alert logging in one DB)."""
    import main  # noqa: F401
    from fastapi.testclient import TestClient

    return TestClient(main.app)


def get_device_headers(device_id: str):
    import auth  # noqa: F401

    tokens = auth.create_device_tokens(device_id)
    return {"Authorization": f"Bearer {tokens['token']}"}


def ensure_device(device_id: str) -> bool:
    resp = _client().post(
        "/api/device/register",
        json={
            "device_id": device_id,
            "fingerprint": "sim-fingerprint",
            "model": "SIM Test",
            "os_version": "Android 14",
            "app_version": "1.4.1",
        },
        headers={"x-api-key": _current_api_key()},
    )
    return resp.status_code == 200


def count_alerts(device_id: str, alert_type: str = "sim_changed") -> int:
    """Incident count = rows for one canonical channel.

    alert_engine.send_all logs one row PER channel (email/sms/whatsapp/push),
    so a single incident produces 4 rows. Counting one canonical channel
    (sms — always in the default channel set in tests) counts INCIDENTS,
    which is what the dedup guarantees: one incident = one row here.
    """
    from database import get_db_context  # lazy: follows the current module

    with get_db_context() as conn:
        return conn.execute(
            "SELECT COUNT(*) AS cnt FROM alerts " "WHERE device_id=? AND alert_type=? AND channel='sms'",
            (device_id, alert_type),
        ).fetchone()["cnt"]


def alert_rows(device_id: str, alert_type: str = "sim_changed") -> list[dict]:
    """Every alert row (one per channel) for a device, oldest first."""
    from database import get_db_context  # lazy: follows the current module

    with get_db_context() as conn:
        rows = conn.execute(
            "SELECT channel, recipient, message, delivered, sent_at FROM alerts "
            "WHERE device_id=? AND alert_type=? ORDER BY id",
            (device_id, alert_type),
        ).fetchall()
    return [dict(r) for r in rows]


def post_location(
    device_id: str,
    *,
    sim_changed: bool,
    seq: int = 1,
    lat: float = 6.5244,
    lng: float = 3.3792,
    speed: float = 1.0,
    is_location_enabled: bool = True,
    is_airplane_mode: bool = False,
) -> None:
    resp = _client().post(
        "/api/device/location",
        json={
            "device_id": device_id,
            "lat": lat,
            "lng": lng,
            "accuracy_horizontal": 12.0,
            "speed": speed,
            "provider": "gps",
            "confidence_level": "HIGH",
            "is_location_enabled": is_location_enabled,
            "is_airplane_mode": is_airplane_mode,
            "sim_changed": sim_changed,
            "ping_sequence": seq,
        },
        headers=get_device_headers(device_id),
    )
    assert resp.status_code == 200, f"Location post failed: {resp.text}"


# ─── Location path ──────────────────────────────────────────────────────────


class TestSimChangeLocationAlert:
    def test_sim_changed_fires_alert_immediately(self):
        """A SIM swap alerts the owner even though the score (35) is far below
        the theft-confirmation threshold (80)."""
        did = "sim-loc-alert"
        assert ensure_device(did)

        post_location(did, sim_changed=True)

        assert count_alerts(did) == 1, "sim_changed alert must fire on the flag"

    def test_sim_changed_dedupes_replays(self):
        """Queued/offline replays of the same incident must not re-alert."""
        did = "sim-loc-dedup"
        assert ensure_device(did)

        post_location(did, sim_changed=True, seq=1)
        post_location(did, sim_changed=True, seq=2)  # replayed ping
        post_location(did, sim_changed=True, seq=3)

        assert count_alerts(did) == 1, "one incident = one alert"

    def test_normal_pings_never_alert(self):
        did = "sim-loc-normal"
        assert ensure_device(did)

        for seq in range(3):
            post_location(did, sim_changed=False, seq=seq + 1)

        assert count_alerts(did) == 0

    def test_waari_still_scores_sim_change(self):
        """The signal keeps feeding Waari scoring on top of the direct alert."""
        did = "sim-loc-score"
        assert ensure_device(did)

        post_location(did, sim_changed=True)
        from database import get_db_context  # lazy: follows the current module

        with get_db_context() as conn:
            score = conn.execute(
                "SELECT waari_score FROM locations " "WHERE device_id=? ORDER BY id DESC LIMIT 1",
                (did,),
            ).fetchone()["waari_score"]
        assert score >= 35, f"sim_changed must score >=35, got {score}"

    def test_sim_changed_alerts_again_after_the_dedupe_window(self):
        """The 10-minute window coalesces replays, not distinct incidents.

        Without this, a dedupe check that always returns True would still pass
        every other test in the file while silencing every later SIM swap.
        """
        did = "sim-loc-window"
        assert ensure_device(did)

        post_location(did, sim_changed=True, seq=1)
        assert count_alerts(did) == 1

        from database import get_db_context  # lazy: follows the current module

        # Age the incident past the window (11 min > the 10-minute dedupe).
        with get_db_context() as conn:
            conn.execute(
                "UPDATE alerts SET sent_at = datetime('now', '-11 minutes') "
                "WHERE device_id=? AND alert_type='sim_changed'",
                (did,),
            )
            conn.commit()

        post_location(did, sim_changed=True, seq=2)

        assert count_alerts(did) == 2, "a new incident outside the window must alert"

    def test_incident_reaches_every_channel_with_a_complete_message(self):
        """One incident = one row per channel, each carrying the SIM location.

        Counting only the sms rows elsewhere would let a regression that drops
        push (the channel the owner actually sees) pass unnoticed.
        """
        did = "sim-loc-channels"
        assert ensure_device(did)

        post_location(did, sim_changed=True)

        rows = alert_rows(did)
        assert {r["channel"] for r in rows} == {"email", "sms", "whatsapp", "push"}
        for row in rows:
            assert "SIM changed" in row["message"], row["message"]
            assert "6.5244,3.3792" in row["message"], f"missing location on {row['channel']}"
            assert "{" not in row["message"], f"unformatted template on {row['channel']}"

    def test_invalid_coordinates_still_deliver_the_sim_alert(self):
        """A 0,0 fix (location services off) must not swallow the swap alert.

        The location path returns success early for unusable coordinates; the
        SIM change is location-independent and has to fire before that return.
        The dedupe still applies, so a replayed bad ping alerts only once.
        """
        did = "sim-loc-bad-gps"
        assert ensure_device(did)

        post_location(did, sim_changed=True, lat=0.0, lng=0.0)
        post_location(did, sim_changed=True, lat=0.0, lng=0.0, seq=2)

        assert count_alerts(did) == 1, "invalid coordinates must not suppress the SIM alert"
        assert all("unknown" in r["message"] for r in alert_rows(did))

    def test_sim_changed_at_theft_threshold_alerts_both_types(self):
        """A swap that also clears 80 fires theft_detected AND sim_changed,
        each exactly once — the confirmation alert must not replace the swap."""
        did = "sim-loc-threshold"
        assert ensure_device(did)

        # 35 (sim) + 20 (location off) + 15 (airplane) + 25 (72 km/h) = 95.
        post_location(
            did,
            sim_changed=True,
            speed=20.0,
            is_location_enabled=False,
            is_airplane_mode=True,
        )

        assert count_alerts(did, "theft_detected") == 1
        assert count_alerts(did, "sim_changed") == 1


# ─── Heartbeat path ─────────────────────────────────────────────────────────


class TestSimChangeHeartbeatAlert:
    def test_sim_changed_on_heartbeat_alerts(self):
        """Belt-and-braces: a device whose location stream is quiet still
        reports the change on its 60s heartbeat."""
        did = "sim-hb-alert"
        assert ensure_device(did)

        resp = _client().post(
            "/api/device/heartbeat",
            json={
                "device_id": did,
                "battery_percent": 80,
                "is_charging": False,
                "network_type": "wifi",
                "device_admin_active": True,
                "sim_changed": True,
            },
            headers=get_device_headers(did),
        )
        assert resp.status_code == 200, f"Heartbeat failed: {resp.text}"

        assert count_alerts(did) == 1

    def test_heartbeat_dedupes_with_location_alert(self):
        """Location and heartbeat both flag the change → still exactly one alert."""
        did = "sim-hb-dedup"
        assert ensure_device(did)

        post_location(did, sim_changed=True)
        _client().post(
            "/api/device/heartbeat",
            json={"device_id": did, "sim_changed": True},
            headers=get_device_headers(did),
        )

        assert count_alerts(did) == 1

    def test_heartbeat_without_location_reports_unknown(self):
        """No stored fix yet: the alert still fires, with an honest location."""
        did = "sim-hb-no-location"
        assert ensure_device(did)

        resp = _client().post(
            "/api/device/heartbeat",
            json={"device_id": did, "sim_changed": True},
            headers=get_device_headers(did),
        )
        assert resp.status_code == 200, f"Heartbeat failed: {resp.text}"

        rows = alert_rows(did)
        assert rows, "heartbeat SIM change must alert without any location history"
        assert all("unknown" in r["message"] for r in rows)

    def test_location_dedupes_with_heartbeat_alert(self):
        """Symmetric order: heartbeat fires first, a later location replay
        must not re-alert."""
        did = "sim-loc-after-hb"
        assert ensure_device(did)

        resp = _client().post(
            "/api/device/heartbeat",
            json={"device_id": did, "sim_changed": True},
            headers=get_device_headers(did),
        )
        assert resp.status_code == 200
        post_location(did, sim_changed=True, seq=1)

        assert count_alerts(did) == 1
