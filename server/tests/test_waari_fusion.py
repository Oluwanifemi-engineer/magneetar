"""
Waari Stage C — learned-deviation fusion tests

Fusion translates a warmed behavioral baseline into a BOUNDED bonus on the
rule-based theft score. These tests pin the safety contract:

1. Gates: flag off / no row / not warmed / corrupt state → zero bonus,
   always (the learned layer is an amplifier, not a new way to fail).
2. Channels: quiet-hour, speed 3σ, far-from-places, unfamiliar Wi-Fi —
   each +5, independent, and silent when the baseline has no data to judge.
3. Bonus shape: hard-capped at FUSION_MAX_BONUS (15) — below ELEVATED_BAR,
   so fusion alone can never create an alert on a clean device.
4. Scoring integration: the bonus lands inside waari.compute_score before
   cap/level/gate, only when BOTH the baseline and fusion flags are on,
   and its reasons ride the anomaly list.

P1.7 NOTE: DB access resolves `database` lazily via _live_database() —
module-level bindings go stale once evictor files restore the pre-eviction
generation (see test_waari_baseline.py's docstring). These tests exercise
the engine functions directly (no TestClient), so no device/user fixtures
or register-limiter env are needed; each test uses its own in-memory state
written through the real serializer.
"""

import os
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_test_db_fd, _test_db_path = tempfile.mkstemp(suffix=".db")
os.close(_test_db_fd)
os.environ["MT_DB_PATH"] = _test_db_path

os.environ.setdefault("MT_API_KEY", "test-api-key-" + "a" * 32)
os.environ.setdefault("MT_DEVICE_KEY", "test-device-key-" + "c" * 32)
os.environ.setdefault("MT_JWT_SECRET", "test-jwt-secret-" + "b" * 64)
os.environ.setdefault("MT_ENCRYPTION_KEY", "e" * 64)

import config  # noqa: E402

config.settings.DB_PATH = _test_db_path

import database  # noqa: E402

database.DB_PATH = _test_db_path

from database import init_db  # noqa: E402

init_db(_test_db_path)

from datetime import datetime, timedelta, timezone  # noqa: E402

import pytest  # noqa: E402
import waari as waari_mod  # noqa: E402
import waari_baseline as wb  # noqa: E402
from waari import WaariEngine  # noqa: E402


def _live_database():
    """The `database` module CURRENTLY in sys.modules (P1.7 split-brain
    defense — see module docstring)."""
    import database as live_db

    return live_db


def make_ping(
    hour: int = 9,
    lat: float = 6.52,
    lng: float = 3.37,
    speed: float = 0.0,
    wifi: list = None,
    device_id: str = "d1",
    day_offset_days: int = 0,
) -> "wb.TelemetryPing":
    """A ping at a deterministic UTC time (same convention as the Stage B
    suite) so hour-bucket assertions are exact."""
    ts = datetime(2026, 9, 20, hour, 0, 0, tzinfo=timezone.utc) + timedelta(days=day_offset_days)
    return wb.TelemetryPing(
        device_id=device_id,
        lat=lat,
        lng=lng,
        speed=speed,
        wifi_bssids=wifi if wifi is not None else ["aa:bb:cc:dd:ee:ff"],
        device_timestamp=ts.isoformat(),
    )


# A quiet hour (09:00 = 0% of peak) inside a mostly-evening routine: the
# quiet-hour channel fires at 09:00 (ha[9]=0 < 0.15×0.4) and stays silent
# at 21:00 (the peak itself).
QUIET_HOUR = 9
PEAK_HOUR = 21


def warm_state(
    hour_activity: list = None,
    speed_mean: float = None,
    speed_var: float = None,
    clusters: list = None,
    wifi_known: dict = None,
) -> dict:
    """A warmed, valid state blob for fusion tests. Channels the caller
    leaves unset carry no data and stay silent."""
    state = wb._default_state()
    state["sample_count"] = wb.WARM_MIN_SAMPLES
    if hour_activity is not None:
        state["hour_activity"] = hour_activity
    if speed_mean is not None:
        state["speed_mean"] = speed_mean
        state["speed_var"] = speed_var if speed_var is not None else 0.0
    if clusters is not None:
        state["clusters"] = clusters
    if wifi_known is not None:
        state["wifi_known"] = wifi_known
    return state


def seed_baseline(device_id: str, state: dict) -> None:
    """Write a state blob through the real (encrypted) serializer.

    Creates the devices row first: waari_baselines.device_id carries an FK
    to devices (these engine-level tests skip the HTTP registration the
    Stage B suite uses).
    """
    with _live_database().get_db_context() as conn:
        conn.execute("INSERT OR IGNORE INTO devices (id) VALUES (?)", (device_id,))
        conn.execute(
            "INSERT INTO waari_baselines (device_id, state, sample_count) VALUES (?,?,?) "
            "ON CONFLICT(device_id) DO UPDATE SET state=excluded.state, sample_count=excluded.sample_count",
            (device_id, wb._serialize_state(state, device_id), state["sample_count"]),
        )
        conn.commit()


@pytest.fixture()
def flags_on(monkeypatch):
    """Enable BOTH stages for the test (env override path), resetting the
    flags cache past its 5s TTL."""
    monkeypatch.setenv("MT_FEATURE_WAARI_BASELINE", "true")
    monkeypatch.setenv("MT_FEATURE_WAARI_FUSION", "true")
    wb.flags._cache = {}
    wb.flags._cache_mtime = 0
    yield
    wb.flags._cache = {}
    wb.flags._cache_mtime = 0


# ─── 1. Gates ─────────────────────────────────────────────────────────────────


class TestGates:
    def test_flag_off_means_zero(self, monkeypatch):
        monkeypatch.setenv("MT_FEATURE_WAARI_FUSION", "false")
        wb.flags._cache = {}
        wb.flags._cache_mtime = 0
        try:
            seed_baseline("d-gate-flag", warm_state())
            with _live_database().get_db_context() as conn:
                bonus, reasons = wb.fusion_bonus(conn, "d-gate-flag", make_ping(hour=QUIET_HOUR))
            assert (bonus, reasons) == (0, [])
        finally:
            wb.flags._cache = {}
            wb.flags._cache_mtime = 0

    def test_no_baseline_row_means_zero(self, flags_on):
        with _live_database().get_db_context() as conn:
            bonus, reasons = wb.fusion_bonus(conn, "d-never-seen", make_ping())
        assert (bonus, reasons) == (0, [])

    def test_cold_baseline_means_zero(self, flags_on):
        """Below WARM_MIN_SAMPLES the baseline is an opinion, not evidence."""
        state = warm_state()
        state["sample_count"] = wb.WARM_MIN_SAMPLES - 1
        seed_baseline("d-gate-cold", state)
        with _live_database().get_db_context() as conn:
            bonus, reasons = wb.fusion_bonus(conn, "d-gate-cold", make_ping(hour=QUIET_HOUR))
        assert (bonus, reasons) == (0, [])

    def test_corrupt_state_means_zero(self, flags_on):
        device_id = f"d-gate-corrupt-{uuid.uuid4().hex[:8]}"
        with _live_database().get_db_context() as conn:
            conn.execute("INSERT OR IGNORE INTO devices (id) VALUES (?)", (device_id,))
            conn.execute(
                "INSERT INTO waari_baselines (device_id, state, sample_count) VALUES (?,?,?)",
                (device_id, "not-a-valid-encryption-payload", 999),
            )
            conn.commit()
            bonus, reasons = wb.fusion_bonus(conn, device_id, make_ping(hour=QUIET_HOUR))
        assert (bonus, reasons) == (0, [])


# ─── 2. Channels ──────────────────────────────────────────────────────────────


class TestChannels:
    def test_quiet_hour_channel(self, flags_on):
        seed_baseline(
            "d-ch-hour",
            warm_state(hour_activity=[0.0 if h != PEAK_HOUR else 0.4 for h in range(24)]),
        )
        with _live_database().get_db_context() as conn:
            bonus, reasons = wb.fusion_bonus(conn, "d-ch-hour", make_ping(hour=QUIET_HOUR))
        assert bonus == wb.FUSION_CHANNEL_WEIGHT
        assert reasons == [f"learned: rarely active at {QUIET_HOUR:02d}:00"]

    def test_active_hour_stays_silent(self, flags_on):
        """The phone's peak hour must never fire the quiet-hour channel."""
        seed_baseline(
            "d-ch-peak",
            warm_state(hour_activity=[0.0 if h != PEAK_HOUR else 0.4 for h in range(24)]),
        )
        with _live_database().get_db_context() as conn:
            bonus, _ = wb.fusion_bonus(conn, "d-ch-peak", make_ping(hour=PEAK_HOUR))
        assert bonus == 0

    def test_speed_channel(self, flags_on):
        """A ping more than 3σ above this phone's usual band fires."""
        seed_baseline("d-ch-speed", warm_state(speed_mean=2.0, speed_var=1.0))
        with _live_database().get_db_context() as conn:
            bonus, reasons = wb.fusion_bonus(conn, "d-ch-speed", make_ping(speed=30.0))
        assert bonus == wb.FUSION_CHANNEL_WEIGHT
        assert reasons == ["learned: speed far above this phone's usual range"]

    def test_speed_within_band_stays_silent(self, flags_on):
        seed_baseline("d-ch-speed-ok", warm_state(speed_mean=2.0, speed_var=1.0))
        with _live_database().get_db_context() as conn:
            bonus, _ = wb.fusion_bonus(conn, "d-ch-speed-ok", make_ping(speed=4.0))
        assert bonus == 0

    def test_far_from_places_channel(self, flags_on):
        seed_baseline(
            "d-ch-places",
            warm_state(
                clusters=[
                    {
                        "lat": 6.52,
                        "lng": 3.37,
                        "weight": 0.9,
                        "first_seen_day": "2026-09-01",
                    }
                ]
            ),
        )
        with _live_database().get_db_context() as conn:
            bonus, reasons = wb.fusion_bonus(conn, "d-ch-places", make_ping(lat=10.0, lng=10.0))
        assert bonus == wb.FUSION_CHANNEL_WEIGHT
        assert reasons == ["learned: far outside this phone's usual places"]

    def test_at_habitual_place_stays_silent(self, flags_on):
        seed_baseline(
            "d-ch-home",
            warm_state(
                clusters=[
                    {
                        "lat": 6.52,
                        "lng": 3.37,
                        "weight": 0.9,
                        "first_seen_day": "2026-09-01",
                    }
                ]
            ),
        )
        with _live_database().get_db_context() as conn:
            bonus, _ = wb.fusion_bonus(conn, "d-ch-home", make_ping())
        assert bonus == 0

    def test_unfamiliar_wifi_channel(self, flags_on):
        seed_baseline("d-ch-wifi", warm_state(wifi_known={"aa:bb:cc:dd:ee:ff": 0.9}))
        with _live_database().get_db_context() as conn:
            bonus, reasons = wb.fusion_bonus(conn, "d-ch-wifi", make_ping(wifi=["de:ad:be:ef:00:01"]))
        assert bonus == wb.FUSION_CHANNEL_WEIGHT
        assert reasons == ["learned: none of this phone's usual Wi-Fi nearby"]

    def test_no_wifi_data_judges_nothing(self, flags_on):
        """An empty report is absence of evidence, not deviation — neither
        an unknown-network nor a no-report ping may fire the channel."""
        seed_baseline("d-ch-wifi-none", warm_state(wifi_known={"aa:bb:cc:dd:ee:ff": 0.9}))
        with _live_database().get_db_context() as conn:
            none_bonus, _ = wb.fusion_bonus(conn, "d-ch-wifi-none", make_ping(wifi=[]))
            unknown_bonus, _ = wb.fusion_bonus(conn, "d-ch-wifi-none", make_ping(wifi=["de:ad:be:ef:00:01"]))
        assert none_bonus == 0
        assert unknown_bonus == wb.FUSION_CHANNEL_WEIGHT


# ─── 3. Bonus shape ───────────────────────────────────────────────────────────


class TestBonusShape:
    def test_all_channels_cap_at_fifteen(self, flags_on):
        """Four firing channels (20 raw) must clamp to FUSION_MAX_BONUS —
        the ceiling that keeps fusion alone below ELEVATED_BAR."""
        hour_activity = [0.0 if h != PEAK_HOUR else 0.4 for h in range(24)]
        state = warm_state(
            hour_activity=hour_activity,
            speed_mean=2.0,
            speed_var=1.0,
            clusters=[
                {
                    "lat": 6.52,
                    "lng": 3.37,
                    "weight": 0.9,
                    "first_seen_day": "2026-09-01",
                }
            ],
            wifi_known={"aa:bb:cc:dd:ee:ff": 0.9},
        )
        seed_baseline("d-cap", state)
        with _live_database().get_db_context() as conn:
            bonus, reasons = wb.fusion_bonus(
                conn,
                "d-cap",
                make_ping(
                    hour=QUIET_HOUR,
                    speed=30.0,
                    lat=10.0,
                    lng=10.0,
                    wifi=["de:ad:be:ef:00:01"],
                ),
            )
        assert bonus == wb.FUSION_MAX_BONUS
        assert len(reasons) == 4

    def test_return_types(self, flags_on):
        seed_baseline("d-types", warm_state())
        with _live_database().get_db_context() as conn:
            result = wb.fusion_bonus(conn, "d-types", make_ping())
        assert isinstance(result, tuple) and len(result) == 2
        assert isinstance(result[0], int) and isinstance(result[1], list)


# ─── 4. Scoring integration ───────────────────────────────────────────────────


class TestScoringIntegration:
    @pytest.fixture(autouse=True)
    def _fixed_clock(self, monkeypatch):
        """compute_score's unusual_time rule reads datetime.now() — pin it to
        noon UTC so a suite run at 02:00–05:59 UTC cannot add +10 and break
        the exact-score assertions below (same determinism the Stage B
        suite gets from device_timestamp)."""

        class _FixedDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 9, 24, 12, 0, 0, tzinfo=timezone.utc)

        monkeypatch.setattr(waari_mod, "datetime", _FixedDatetime)

    def test_fusion_amplifies_within_compute_score(self, flags_on):
        """A rule-signal ping (SIM change, 35) at a learned-quiet hour gains
        the +5 learned bonus: 40 = ELEVATED. The bonus rides anomalies."""
        device_id = "d-score-1"
        hour_activity = [0.0 if h != PEAK_HOUR else 0.4 for h in range(24)]
        seed_baseline(
            device_id,
            warm_state(
                hour_activity=hour_activity,
                clusters=[
                    {
                        "lat": 6.52,
                        "lng": 3.37,
                        "weight": 0.9,
                        "first_seen_day": "2026-09-01",
                    }
                ],
                wifi_known={"aa:bb:cc:dd:ee:ff": 0.9},
            ),
        )
        ping = make_ping(hour=3, device_id=device_id)
        ping.sim_changed = True
        engine = WaariEngine()
        score, level, anomalies = engine.compute_score(ping, [])
        assert score == 35 + wb.FUSION_CHANNEL_WEIGHT
        assert level == "ELEVATED"
        assert any(r.startswith("learned:") for r in anomalies)

    def test_fusion_never_creates_an_alert_alone(self, flags_on):
        """Max bonus (15) on an otherwise-clean device stays below
        ELEVATED_BAR — the learned layer cannot invent an alert. Uses the
        three channels that do NOT overlap rule signals (quiet hour, far
        places, unfamiliar Wi-Fi): the learned speed channel needs a fast
        ping, and any ping fast enough to fire it trips the vehicle rule
        on its own — which would defeat the point being pinned here."""
        device_id = "d-score-clean"
        hour_activity = [0.0 if h != PEAK_HOUR else 0.4 for h in range(24)]
        seed_baseline(
            device_id,
            warm_state(
                hour_activity=hour_activity,
                clusters=[
                    {
                        "lat": 6.52,
                        "lng": 3.37,
                        "weight": 0.9,
                        "first_seen_day": "2026-09-01",
                    }
                ],
                wifi_known={"aa:bb:cc:dd:ee:ff": 0.9},
            ),
        )
        ping = make_ping(
            hour=QUIET_HOUR,
            lat=10.0,
            lng=10.0,
            wifi=["de:ad:be:ef:00:01"],
            device_id=device_id,
        )
        score, level, anomalies = WaariEngine().compute_score(ping, [])
        assert score == wb.FUSION_MAX_BONUS
        assert level == "SAFE"
        assert sum(r.startswith("learned:") for r in anomalies) == 3

    def test_baseline_flag_alone_does_not_amplify(self, monkeypatch):
        """Fusion requires its OWN flag — enabling the shadow learner alone
        must leave rule-based scoring untouched."""
        monkeypatch.setenv("MT_FEATURE_WAARI_BASELINE", "true")
        monkeypatch.setenv("MT_FEATURE_WAARI_FUSION", "false")
        wb.flags._cache = {}
        wb.flags._cache_mtime = 0
        try:
            hour_activity = [0.0 if h != PEAK_HOUR else 0.4 for h in range(24)]
            seed_baseline(
                "d-score-nofuse",
                warm_state(hour_activity=hour_activity),
            )
            ping = make_ping(hour=3, device_id="d-score-nofuse")
            ping.sim_changed = True
            score, level, anomalies = WaariEngine().compute_score(ping, [])
            assert score == 35
            assert level == "ELEVATED"
            assert not any(r.startswith("learned:") for r in anomalies)
        finally:
            wb.flags._cache = {}
            wb.flags._cache_mtime = 0


# ─── 5. Fail-open ─────────────────────────────────────────────────────────────


class TestFailOpen:
    def test_broken_ping_yields_zero_bonus(self, flags_on):
        seed_baseline(
            "d-fo",
            warm_state(
                clusters=[
                    {
                        "lat": 6.52,
                        "lng": 3.37,
                        "weight": 0.9,
                        "first_seen_day": "2026-09-01",
                    }
                ]
            ),
        )
        ping = make_ping(hour=QUIET_HOUR, device_id="d-fo")
        object.__setattr__(ping, "lat", None)  # bypass Pydantic validation
        with _live_database().get_db_context() as conn:
            bonus, reasons = wb.fusion_bonus(conn, "d-fo", ping)
        assert (bonus, reasons) == (0, [])
