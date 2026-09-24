"""
Waari Stage B — behavioral baseline tests

Pins the properties that make the baseline safe to learn with:

1. The poisoning cap: a feature can move at most MAX_DAILY_DRIFT per UTC
   day no matter how many pings arrive, and a new day resumes convergence.
2. Envelope asymmetry: widening toward observed truth is instant; narrowing
   is capped (narrowing is what could hide a thief's hours).
3. Fail-open: broken input never raises and never changes state.
4. Privacy: the persisted blob never contains plaintext feature names, and
   round-trips through the real per-device HKDF encryption.
5. The ingest hook: flag off = no row; flag on = one encrypted row, frozen
   while the device is stolen.
6. The transparency endpoint: RBAC + no raw coordinates/fingerprints.

P1.7 NOTE — lazy `database` resolution: several test files (test_e2e,
test_sim_change, …) evict config/database/main from sys.modules at collection
and RESTORE the pre-eviction generation via a module fixture. This file's
module-level `import database` therefore binds the collection-time generation,
while its TestClient lazily resolves the run-time app world — a split-brain
where device rows registered through the API land in a DIFFERENT temp DB than
this file's reads (FK violations / row-None / 404s that only appear in full-
suite order). Every DB access here goes through `_live_database()`, which
resolves whichever `database` module is CURRENTLY in sys.modules — the same
convention as test_waari_feedback.py / test_sim_change.py. For the same
reason, seeded device ids are unique per test: the restored shared world's
DB outlives this file and leaks rows into files that run later.
"""

import os
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# File-scoped temp DB (same preamble pattern as test_waari_feedback.py).
_test_db_fd, _test_db_path = tempfile.mkstemp(suffix=".db")
os.close(_test_db_fd)
os.environ["MT_DB_PATH"] = _test_db_path

os.environ.setdefault("MT_API_KEY", "test-api-key-" + "a" * 32)
os.environ.setdefault("MT_DEVICE_KEY", "test-device-key-" + "c" * 32)
os.environ.setdefault("MT_JWT_SECRET", "test-jwt-secret-" + "b" * 64)
os.environ.setdefault("MT_ENCRYPTION_KEY", "e" * 64)

# The per-IP registration limiter is unbounded suite-wide via conftest.py
# (set before ANY config generation is imported — see the note there). The
# re-assertion below is a harmless no-op kept for the file preamble
# convention (each file pins its own auth/limiter env explicitly).
os.environ["MT_RATE_REGISTER_ATTEMPTS"] = "100000"
os.environ["MT_RATE_REGISTER_WINDOW_MINUTES"] = "10"

import config  # noqa: E402

config.settings.DB_PATH = _test_db_path

import database  # noqa: E402

database.DB_PATH = _test_db_path

from database import init_db  # noqa: E402

init_db(_test_db_path)


def _live_database():
    """The `database` module CURRENTLY in sys.modules.

    See the P1.7 note in the module docstring: a module-level binding made at
    collection time goes stale once an evictor file's restore fixture swaps
    generations back, so every DB access must resolve lazily. (The collection-
    time generation still gets this file's DB_PATH below — that keeps the
    isolated `pytest tests/test_waari_baseline.py` run self-consistent.)
    """
    import database as live_db

    return live_db


from datetime import datetime, timedelta, timezone  # noqa: E402

import pytest  # noqa: E402
import waari_baseline as wb  # noqa: E402

TEST_API_KEY = "test-api-key-" + "a" * 32
TEST_DEVICE_KEY = "test-device-key-" + "c" * 32


# ─── Helpers ──────────────────────────────────────────────────────────────────


def make_ping(
    hour: int = 9,
    lat: float = 6.52,
    lng: float = 3.37,
    speed: float = 0.0,
    charging: bool = False,
    wifi: list = None,
    day_offset_days: int = 0,
) -> "wb.TelemetryPing":
    """A ping at a deterministic UTC time so drift-book days are testable."""
    ts = datetime(2026, 9, 20, hour, 0, 0, tzinfo=timezone.utc) + timedelta(days=day_offset_days)
    return wb.TelemetryPing(
        device_id="d1",
        lat=lat,
        lng=lng,
        speed=speed,
        is_charging=charging,
        wifi_bssids=wifi or ["aa:bb:cc:dd:ee:ff"],
        device_timestamp=ts.isoformat(),
    )


@pytest.fixture()
def flag_on(monkeypatch):
    """Enable the waari_baseline flag for the test (env override path)."""
    monkeypatch.setenv("MT_FEATURE_WAARI_BASELINE", "true")
    wb.flags._cache = {}  # force a reload past the 5s cache
    wb.flags._cache_mtime = 0
    yield
    wb.flags._cache = {}
    wb.flags._cache_mtime = 0


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    from main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture()
def user_headers(client):
    email = f"waari-bl-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/register", json={"email": email, "password": "Passw0rd!"})
    assert r.status_code == 200, r.text
    data = r.json()
    return {"Authorization": f"Bearer {data['token']}"}


def api_key_headers() -> dict:
    return {"x-api-key": TEST_API_KEY}


def register_device(client, device_id: str, headers: dict) -> None:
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
    # ≤399 (200/409 …) is fine: a 409 just means a previous full-suite run
    # left this device in the SHARED restored world's DB — the row exists,
    # which is all these FK fixtures need. A hard ==200 broke here whenever
    # another file's generation owned the DB; a 429 (limiter) is still fatal.
    assert r.status_code < 400, r.text


# ─── 1. The poisoning cap ─────────────────────────────────────────────────────


class TestPoisoningCap:
    def test_same_day_pings_cannot_exceed_budget(self):
        """50 pings in ONE day move the 9am bucket exactly to the cap — a
        thief spamming pings buys nothing once the budget is spent."""
        state = None
        for _ in range(50):
            state = wb.update_baseline(make_ping(hour=9), state)
        assert abs(state["hour_activity"][9] - wb.MAX_DAILY_DRIFT) < 1e-9

    def test_new_day_resumes_convergence(self):
        """A new UTC day gets a fresh budget: real routines still converge."""
        state = None
        for _ in range(50):
            state = wb.update_baseline(make_ping(hour=9), state)
        v_day1 = state["hour_activity"][9]
        # Next calendar day (fresh book) — same routine.
        for _ in range(50):
            state = wb.update_baseline(make_ping(hour=9, day_offset_days=1), state)
        assert state["hour_activity"][9] > v_day1 + 0.1

    def test_budgets_are_per_feature(self):
        """Spending the hour_9 budget must not touch the speed budget.
        Speeds vary sample-to-sample so the speed_mean EMA has real drift
        to spend (a constant speed would spend nothing, proving nothing)."""
        state = None
        for i in range(50):
            state = wb.update_baseline(make_ping(hour=9, speed=float(i % 7)), state)
        book = state["_drift"]["2026-09-20"]  # make_ping's default sample day
        assert book.get("hour_9", 0.0) > 0.1
        assert book.get("speed_mean", 0.0) > 0.1  # independently spent

    def test_drift_book_stays_bounded(self):
        """Only the current sample-day's book is retained — state cannot
        grow unboundedly across days."""
        state = None
        for d in range(5):
            for _ in range(10):
                state = wb.update_baseline(make_ping(hour=9, day_offset_days=d), state)
        last_day = "2026-09-24"  # 2026-09-20 + 4 days (day_offset_days=4)
        assert set(state["_drift"].keys()) == {last_day}


# ─── 2. Envelope asymmetry ────────────────────────────────────────────────────


class TestEnvelope:
    def test_widening_is_instant(self):
        state = None
        for _ in range(10):
            state = wb.update_baseline(make_ping(hour=9), state)
        state = wb.update_baseline(make_ping(hour=3), state)
        assert state["active_envelope"][0] <= 3.0

    def test_contraction_is_capped(self):
        """After a 3am outlier, a full day of 9am pings may pull the lower
        endpoint up by at most MAX_DAILY_DRIFT hours."""
        state = None
        for _ in range(10):
            state = wb.update_baseline(make_ping(hour=9), state)
        state = wb.update_baseline(make_ping(hour=3), state)
        lo0 = state["active_envelope"][0]
        for _ in range(60):
            state = wb.update_baseline(make_ping(hour=9), state)
        assert state["active_envelope"][0] <= lo0 + wb.MAX_DAILY_DRIFT + 1e-9


# ─── 3. Fail-open ─────────────────────────────────────────────────────────────


class TestFailOpen:
    def test_broken_ping_never_raises(self):
        state = {"v": wb.STATE_VERSION, "hour_activity": [0.0] * 24, "sample_count": 1}
        bad = make_ping(hour=9)
        object.__setattr__(bad, "lat", None)  # bypass Pydantic validation
        result = wb.update_baseline(bad, state)
        assert result is state  # unchanged, no exception

    def test_warmup_gates_deviation_summary(self):
        state = wb._default_state()
        state["sample_count"] = 10
        d = wb.deviation_summary(state, make_ping(hour=3))
        assert d["available"] is False
        assert d["reason"] == "warming_up"

    def test_corrupt_state_fails_open(self, client, flag_on):
        """An undecryptable blob restarts learning instead of breaking."""
        device_id = f"d-corrupt-{uuid.uuid4().hex[:8]}"
        register_device(client, device_id, {})  # satisfy the devices FK
        with _live_database().get_db_context() as conn:
            conn.execute(
                "UPDATE waari_baselines SET state=? WHERE device_id=?",
                ("not-a-valid-encryption-payload", device_id),
            )
            conn.execute(
                "INSERT INTO waari_baselines (device_id, state, sample_count) VALUES (?,?,?) "
                "ON CONFLICT(device_id) DO UPDATE SET state=excluded.state",
                (device_id, "not-a-valid-encryption-payload", 10),
            )
            conn.commit()
            ping = make_ping(hour=9)
            wb.record_observation(conn, device_id, ping)  # must not raise
            row = conn.execute(
                "SELECT state, sample_count FROM waari_baselines WHERE device_id=?",
                (device_id,),
            ).fetchone()
        assert row is not None
        state = wb._deserialize_state(row["state"], device_id)
        assert state is not None and state["sample_count"] >= 1


# ─── 4. Privacy: encryption at rest ──────────────────────────────────────────


class TestEncryption:
    def test_blob_is_encrypted_and_round_trips(self):
        state = None
        for _ in range(3):
            state = wb.update_baseline(make_ping(hour=9), state)
        blob = wb._serialize_state(state, "d-enc")
        # No plaintext feature names or identifiers may leak into storage.
        for needle in ("hour_activity", "clusters", "wifi_known", "aa:bb"):
            assert needle not in blob
        back = wb._deserialize_state(blob, "d-enc")
        assert back["sample_count"] == state["sample_count"]
        assert back["hour_activity"] == state["hour_activity"]

    def test_per_device_key_isolation(self):
        """A blob encrypted for one device does not decrypt under another's
        key (the HKDF per-device pattern this feature reuses)."""
        state = wb.update_baseline(make_ping(hour=9), None)
        blob = wb._serialize_state(state, "device-a")
        assert wb._deserialize_state(blob, "device-b") is None


# ─── 5. The ingest hook ───────────────────────────────────────────────────────


class TestIngestHook:
    def test_flag_off_means_no_row(self, monkeypatch):
        # No client/device fixture needed: the flag gate fires before any
        # devices query, so this exercises the pure fail-open return path.
        monkeypatch.setenv("MT_FEATURE_WAARI_BASELINE", "false")
        wb.flags._cache = {}
        wb.flags._cache_mtime = 0
        device_id = f"d-flagoff-{uuid.uuid4().hex[:8]}"
        try:
            with _live_database().get_db_context() as conn:
                wb.record_observation(conn, device_id, make_ping(hour=9))
                row = conn.execute("SELECT 1 FROM waari_baselines WHERE device_id=?", (device_id,)).fetchone()
            assert row is None
        finally:
            wb.flags._cache = {}
            wb.flags._cache_mtime = 0

    def test_flag_on_persists_one_encrypted_row(self, client, flag_on):
        device_id = f"d-live-{uuid.uuid4().hex[:8]}"
        register_device(client, device_id, {})  # satisfy the devices FK
        with _live_database().get_db_context() as conn:
            for _ in range(3):
                wb.record_observation(conn, device_id, make_ping(hour=9))
                conn.commit()
            row = conn.execute(
                "SELECT state, sample_count FROM waari_baselines WHERE device_id=?",
                (device_id,),
            ).fetchone()
        assert row is not None
        assert row["sample_count"] == 3
        assert "hour_activity" not in row["state"]

    def test_baseline_frozen_while_stolen(self, flag_on):
        device_id = f"d-stolen-{uuid.uuid4().hex[:8]}"
        with _live_database().get_db_context() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO devices (id, is_stolen) VALUES (?, 1)",
                (device_id,),
            )
            conn.commit()
            for _ in range(3):
                wb.record_observation(conn, device_id, make_ping(hour=9))
                conn.commit()
            row = conn.execute("SELECT 1 FROM waari_baselines WHERE device_id=?", (device_id,)).fetchone()
        assert row is None  # a thief must not retrain the profile

    def test_full_ingest_path_writes_baseline(self, client, flag_on):
        """The /api/device/location path lands a baseline row when enabled."""
        device_id = f"d-ingest-{uuid.uuid4().hex[:6]}"
        register_device(client, device_id, {})  # API-key-only registration
        from auth import create_device_tokens

        tokens = create_device_tokens(device_id)
        device_headers = {"Authorization": f"Bearer {tokens['token']}"}

        r = client.post(
            "/api/device/location",
            json={
                "device_id": device_id,
                "lat": 6.52,
                "lng": 3.37,
                "speed": 0.0,
                "battery_percent": 80,
            },
            headers=device_headers,
        )
        assert r.status_code == 200, r.text
        with _live_database().get_db_context() as conn:
            row = conn.execute(
                "SELECT sample_count FROM waari_baselines WHERE device_id=?",
                (device_id,),
            ).fetchone()
        assert row is not None and row["sample_count"] >= 1


# ─── 6. The transparency endpoint ─────────────────────────────────────────────


class TestTransparencyEndpoint:
    def _seed_baseline(self, device_id: str, samples: int = 60) -> None:
        with _live_database().get_db_context() as conn:
            for _ in range(samples):
                ping = make_ping(hour=9, lat=6.52, lng=3.37)
                wb.record_observation(conn, device_id, ping)
            conn.commit()

    def test_404_when_no_baseline(self, client, user_headers):
        device_id = f"d-t-{uuid.uuid4().hex[:6]}"
        register_device(client, device_id, user_headers)
        r = client.get(f"/api/dashboard/devices/{device_id}/waari-baseline", headers=user_headers)
        assert r.status_code == 404

    def test_snapshot_has_no_coordinates_or_fingerprints(self, client, user_headers, flag_on):
        device_id = f"d-t2-{uuid.uuid4().hex[:6]}"
        register_device(client, device_id, user_headers)
        self._seed_baseline(device_id)
        r = client.get(f"/api/dashboard/devices/{device_id}/waari-baseline", headers=user_headers)
        assert r.status_code == 200, r.text
        body = r.text
        for needle in ("6.52", "3.37", "aa:bb", "wifi_known", "clusters", "lat"):
            assert needle not in body, f"raw data leaked: {needle}"

    def test_snapshot_shape(self, client, user_headers, flag_on):
        device_id = f"d-t3-{uuid.uuid4().hex[:6]}"
        register_device(client, device_id, user_headers)
        self._seed_baseline(device_id)
        data = client.get(f"/api/dashboard/devices/{device_id}/waari-baseline", headers=user_headers).json()
        assert data["available"] is True
        assert data["warmed"] is True
        assert data["sample_count"] >= 60
        assert data["active_hours"] is not None
        assert len(data["hour_activity"]) == 24
        assert data["familiar_networks"]["wifi"] >= 1

    def test_requires_device_access(self, client, user_headers):
        stranger = {"Authorization": "Bearer not-a-real-token"}
        device_id = f"d-t4-{uuid.uuid4().hex[:6]}"
        register_device(client, device_id, user_headers)
        r = client.get(f"/api/dashboard/devices/{device_id}/waari-baseline", headers=stranger)
        assert r.status_code in (401, 403, 404)
