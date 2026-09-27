"""
Waari Stage B — per-device behavioral baseline.

The principle: **observe, don't impose.** A universal rule ("2am movement is
suspicious") imposes one owner's schedule on every device. The baseline does
the opposite — it learns what THIS phone's normal is, and Stage C will score
deviation from that personal normal instead of from a global average.

Design constraints (docs/SYSTEM_PLAN.md + the Stage B plan):

- **O(1) per ping.** Scoring runs on every telemetry ping; the update is a
  handful of dict writes + one row UPSERT. No history scans, no model calls.
- **Fail-open.** No baseline, no flag, or any error ⇒ the pipeline behaves
  exactly as it did before Stage B. Learning must never be able to break
  tracking, and a half-learned baseline must never change a score.
- **Poisoning resistance (honest version).** The cap bounds how fast any
  single feature can move: MAX_DAILY_DRIFT per feature per UTC day. A thief
  holding a phone for a few days therefore cannot fully rewrite "3am is
  this phone's quiet hour" — and the *real* defenses are faster than the
  cap: learning FREEZES the moment a device flips to stolen mode, and a
  theft verdict (Stage A) lets Stage C discard the poisoned window. The cap
  is defense-in-depth, not the primary defense; a week-long undetected
  thief remains a limit of this design (documented, not hidden).
- **Privacy.** The state blob is behavioral data. It is AES-256-GCM
  encrypted with the device's HKDF-derived key (encryption.encrypt_field —
  the same per-device pattern as location rows) before it touches the DB,
  and the transparency endpoint never exposes raw coordinates or
  fingerprint identifiers.
- **Zero authority.** Stage B persists baselines and exposes them for
  transparency. It never reads them back into scoring (Stage C) and never
  escalates anything.

Feature set (v1, versioned inside the state blob so the schema can evolve
without a migration):

- hour activity   — 24 EMA buckets of ping activity per UTC hour, plus the
                    owner's active-hours envelope (earliest/latest active
                    hour). Personalizes the old `unusual_time` signal.
- speed           — EMA mean/variance of reported m/s (movement band).
- displacement    — EMA of per-ping great-circle distance from the previous
                    fix (how far from "home area" the phone roams).
- place clusters  — incremental grid clusters around the phone's habitual
                    places, EMA-weighted visit counts, ranked. Top-1 is
                    effectively "home", top-2 "work".
- charging rhythm — EMA probability of is_charging per hour bucket (a phone
                    that always charges 1am-6am being awake and unplugged at
                    3am is a Stage C feature).
- wifi/cell fam.  — EMA familiarity sets over wifi_bssids / cell_tower_ids
                    (bounded, decayed, capped). Unfamiliar fingerprint +
                    movement is the classic snatch signature.
"""

from __future__ import annotations

import copy
import json
import math
from datetime import datetime, timezone
from typing import Optional

from database import get_db_context  # noqa: F401 — re-exported for callers/tests
from encryption import get_encryption
from feature_flags import flags
from logging_config import get_logger
from models import TelemetryPing

logger = get_logger("magneetar.waari_baseline")

# ─── Tunables ─────────────────────────────────────────────────────────────────

BASELINE_FLAG = "waari_baseline"
STATE_VERSION = 1
EMA_ALPHA = 0.02  # ~35 samples to move a feature's weight by ~50%
DEFAULT_GRID_MIN = 2.0  # km — cluster grid resolution
MAX_CLUSTERS = 8
MAX_FINGERPRINTS = 24
# Poisoning cap: the largest total drift any single UTC day may impose on ONE
# feature key (each hour bucket, each distribution, each cluster is budgeted
# separately — a shared budget would let the 24-hour histogram starve the
# speed band, or vice versa). 0.15 ≈ seven days to fully rewrite a feature,
# while freeze-on-theft + verdict-driven resets are the fast defenses.
MAX_DAILY_DRIFT = 0.15
CLUSTER_HALF_LIFE_DAYS = 45.0  # visit-count decay so stale places fade
# Samples before the baseline is considered "warmed" — the transparency UI
# and Stage C both treat an un-warmed baseline as absent (fail-open).
WARM_MIN_SAMPLES = 50
# Distance (km) beyond which a ping does not feed the place clusters at all:
# the phone is away from its habitual area (travel); those fixes still update
# the displacement EMA but must not seed or evict habitual places.
CLUSTER_FEED_CAP_KM = 25.0

# ─── Stage C: learned-deviation fusion ────────────────────────────────────────
# Translates a warmed baseline's deviations into a BOUNDED bonus on the
# rule-based theft score (waari.compute_score). Design invariants:
#   • Zero authority alone: FUSION_MAX_BONUS (15) < ELEVATED_BAR (30), so a
#     fully-deviant ping on an otherwise clean device stays SAFE. Fusion
#     amplifies devices that already trip rule-based signals; it never
#     creates an alert out of nothing.
#   • Warm-gated: below WARM_MIN_SAMPLES the baseline is an opinion, not
#     evidence — no bonus (same gate as the transparency UI).
#   • Fail-open: any error → (0, []). Fusion must never break scoring.
#   • The bonus is added BEFORE the cap/threat-level/confirmation-gate math
#     in compute_score, so the false-positive gate still governs any
#     escalation to stolen mode. Fusion participates; it never bypasses.
FUSION_FLAG = "waari_fusion"
FUSION_CHANNEL_WEIGHT = 5
FUSION_MAX_BONUS = 15
# Wi-Fi unfamiliarity above which the fingerprint channel fires (same bar as
# deviation_summary's transparency wording).
FUSION_WIFI_UNFAMILIAR = 0.8

HOURS = tuple(range(24))


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _day_bucket(ts: datetime) -> str:
    return ts.strftime("%Y-%m-%d")


def _hour_bucket(ts: datetime) -> int:
    return ts.hour


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in km — mirrors waari.py's haversine (6371 km)."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dlat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlng / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


# ─── Capped EMA (the poisoning defense) ───────────────────────────────────────


def _capped_ema(
    current: float,
    target: float,
    key: str,
    state: dict,
    sample_day: str,
    alpha: float = EMA_ALPHA,
) -> float:
    """EMA step toward `target`, throttled by the per-day, per-feature cap.

    Each feature key gets its own budget of MAX_DAILY_DRIFT per day (tracked
    in state["_drift"][day][key]). When a feature's budget is exhausted it
    stops moving until the next day. Legitimate routines still converge
    because real behavior re-applies its direction every day; an adversary's
    extra pings buy nothing once the day's budget is spent.

    The book is keyed by the SAMPLE's day (device_timestamp), not wall
    clock: a backlog of queued pings replayed after offline time must spend
    the budget of the day the device actually produced them, not silently
    starve today's learning. Timestamp spoofing forward is self-DoS only;
    backward is bounded by the same staleness guards the scorer uses.

    Mutates state["_drift"] and keeps only this sample day's book (bounds
    state size).
    """
    raw_delta = alpha * (target - current)
    book = state.setdefault("_drift", {}).setdefault(sample_day, {})
    used = book.get(key, 0.0)
    remaining = max(0.0, MAX_DAILY_DRIFT - used)
    applied = max(-remaining, min(remaining, raw_delta))
    book[key] = used + abs(applied)
    # Keep only this day's book.
    drift = state["_drift"]
    for d in list(drift.keys()):
        if d != sample_day:
            del drift[d]
    return current + applied


def _ema(value: float, target: float, alpha: float = EMA_ALPHA) -> float:
    """Plain EMA step (no cap) — used where drift is self-limiting or
    truth-directed only (cluster visit strengthening, fingerprint growth)."""
    return value + alpha * (target - value)


def _default_state() -> dict:
    return {
        "v": STATE_VERSION,
        "hour_activity": [0.0] * 24,
        "active_envelope": None,  # [earliest_active_hour, latest_active_hour]
        "speed_mean": None,
        "speed_var": None,
        "disp_mean": None,
        "disp_var": None,
        "clusters": [],  # [{lat, lng, weight, first_seen_day}] ranked by weight
        "charge_prob": [None] * 24,
        "wifi_known": {},  # bssid -> familiarity 0..1
        "cell_known": {},  # tower_id -> familiarity 0..1
        "last_fix": None,  # {lat, lng} for displacement chaining
        "_drift": {},  # {"YYYY-MM-DD": {feature_key: used}}
    }


# ─── State (de)serialization with encryption at rest ─────────────────────────


def _serialize_state(state: dict, device_id: str) -> str:
    enc = get_encryption()
    payload = json.dumps(state, separators=(",", ":"))
    return enc.encrypt_field(payload, device_id)


def _deserialize_state(raw: Optional[str], device_id: str) -> Optional[dict]:
    if not raw:
        return None
    try:
        enc = get_encryption()
        payload = enc.decrypt_field(raw, device_id)
        state = json.loads(payload)
        if not isinstance(state, dict) or state.get("v") != STATE_VERSION:
            return None
        return state
    except Exception:
        # Undecryptable (key rotation) or corrupt: fail-open to a fresh
        # baseline rather than breaking ingest. The learning restarts.
        logger.warning("waari_baseline state undecryptable — starting fresh", exc_info=True)
        return None


# ─── The update (pure state→state, unit-testable) ─────────────────────────────


def update_baseline(ping: TelemetryPing, prev_state: Optional[dict]) -> Optional[dict]:
    """Fold one ping into the device's baseline.

    No DB access here (the caller owns reading/writing the row) so the
    function is unit-testable and the write stays on the caller's
    connection/transaction. `prev_state=None` starts a fresh baseline.
    Returns the new state dict, or `prev_state` unchanged on any error
    (fail-open: learning must never break tracking).
    """
    try:
        prev = prev_state if isinstance(prev_state, dict) else None
        if prev is not None and prev.get("v") != STATE_VERSION:
            # Schema bump: re-seed rather than guess-migrate; the EMA
            # re-warms within days and the alternative is trusting stale keys.
            prev = None
        # Work on a copy: on success the caller gets a NEW object (distinct
        # from prev_state, which record_observation uses to decide whether
        # to persist); on error the original is returned untouched. The
        # state is a small JSON blob (~KB), so the copy is cheap next to
        # the row write.
        state = copy.deepcopy(prev) if prev is not None else _default_state()

        ts = _parse_ts(ping.device_timestamp) or _now()
        day = _day_bucket(ts)
        hour = _hour_bucket(ts)

        # ── Hour-of-day activity (per-bucket budgets) ──
        hour_activity = state["hour_activity"]
        for h in HOURS:
            target = 1.0 if h == hour else 0.0
            hour_activity[h] = _capped_ema(hour_activity[h], target, f"hour_{h}", state, day)
        # Active-hours envelope: widens instantly toward observed truth (a
        # 2am ping must be believed the first time — widening toward what
        # the phone actually does is safe) and narrows only through the
        # capped path — narrowing is what could hide a thief's hours, so it
        # gets a per-day budget like every other feature.
        env = state["active_envelope"]
        if env is None:
            state["active_envelope"] = [float(hour), float(hour)]
        else:
            lo, hi = env
            if hour < lo:
                state["active_envelope"] = [float(hour), hi]
            elif hour > hi:
                state["active_envelope"] = [lo, float(hour)]
            else:
                # Inside the envelope: quiet-hour evidence contracts the
                # endpoints toward the current hour, at most
                # MAX_DAILY_DRIFT hours per day (per-endpoint budgets).
                lo2 = _capped_ema(lo, hour, "env_lo", state, day)
                hi2 = _capped_ema(hi, hour, "env_hi", state, day)
                state["active_envelope"] = [min(lo2, hi2), max(lo2, hi2)]

        # ── Speed band ──
        if ping.speed is not None:
            v = min(float(ping.speed), 70.0)  # sanity clamp: 252 km/h
            if state["speed_mean"] is None:
                state["speed_mean"], state["speed_var"] = v, 0.0
            else:
                mean, var = state["speed_mean"], state["speed_var"]
                state["speed_mean"] = _capped_ema(mean, v, "speed_mean", state, day)
                state["speed_var"] = max(0.0, _capped_ema(var, (v - mean) ** 2, "speed_var", state, day))

        # ── Displacement from previous fix ──
        last = state.get("last_fix")
        if last and last.get("lat") is not None:
            d = _haversine_km(last["lat"], last["lng"], ping.lat, ping.lng)
            d = min(d, 500.0)  # sanity clamp (teleport guard, same spirit as waari.validate_report)
            if state["disp_mean"] is None:
                state["disp_mean"], state["disp_var"] = d, 0.0
            else:
                mean, var = state["disp_mean"], state["disp_var"]
                state["disp_mean"] = _capped_ema(mean, d, "disp_mean", state, day)
                state["disp_var"] = max(0.0, _capped_ema(var, (d - mean) ** 2, "disp_var", state, day))
        state["last_fix"] = {"lat": ping.lat, "lng": ping.lng}

        # ── Place clusters (incremental grid clustering) ──
        clusters = state["clusters"]
        best = None
        best_d = None
        for c in clusters:
            d = _haversine_km(c["lat"], c["lng"], ping.lat, ping.lng)
            if best_d is None or d < best_d:
                best, best_d = c, d
        far_from_core = False
        if clusters:
            strongest = max(clusters, key=lambda c: c["weight"])
            far_from_core = _haversine_km(strongest["lat"], strongest["lng"], ping.lat, ping.lng) > CLUSTER_FEED_CAP_KM
        if best is not None and best_d <= DEFAULT_GRID_MIN:
            # Familiar place: visits re-weight toward 1. Plain EMA —
            # strengthening with observed visits is the phone learning its
            # own routine (and visits are cheap for a thief to fake, which
            # is why the freeze-on-theft + verdict reset are the real
            # defenses; see module docstring).
            best["weight"] = _ema(best["weight"], 1.0)
        elif not far_from_core:
            # Within the habitual area but no cluster within GRID_MIN: seed
            # (or replace the weakest, once the ranked set is full). A
            # one-off far trip cannot seed or evict — far_from_core guards.
            if len(clusters) < MAX_CLUSTERS:
                clusters.append(
                    {
                        "lat": ping.lat,
                        "lng": ping.lng,
                        "weight": 0.2,  # seed weight — must earn rank by visits
                        "first_seen_day": _day_bucket(ts),
                    }
                )
            else:
                weakest = min(clusters, key=lambda c: c["weight"])
                if weakest["weight"] < 0.2:
                    weakest["lat"], weakest["lng"] = ping.lat, ping.lng
                    weakest["weight"] = 0.2
                    weakest["first_seen_day"] = _day_bucket(ts)
        # Decay all cluster weights (stale places fade). Decay is bounded
        # and slow (half-life in days, scaled by ping cadence); only visits
        # push weights up.
        if clusters:
            decay = 1.0 - (math.log(2) / (CLUSTER_HALF_LIFE_DAYS * _pings_per_day_estimate(state)))
            decay = max(0.999, min(1.0, decay))
            for c in clusters:
                c["weight"] = max(0.0, c["weight"] * decay)

        # ── Charging rhythm ──
        if ping.is_charging is not None:
            probs = state["charge_prob"]
            target = 1.0 if ping.is_charging else 0.0
            cur = probs[hour]
            probs[hour] = target if cur is None else _capped_ema(cur, target, f"charge_{hour}", state, day)

        # ── Wi-Fi / cell fingerprint familiarity ──
        _update_fingerprints(state["wifi_known"], ping.wifi_bssids or [])
        _update_fingerprints(state["cell_known"], ping.cell_tower_ids or [])

        # Sample accounting (drives warmed/abandoned decisions).
        state["sample_count"] = int(state.get("sample_count", 0)) + 1
        return state
    except Exception:
        # Fail-open: learning must never break tracking.
        logger.warning("waari_baseline update failed — skipping sample", exc_info=True)
        return prev_state


def _update_fingerprints(known: dict, ids: list) -> None:
    """EMA familiarity for Wi-Fi/cell fingerprints, bounded + decayed.

    Observed ids nudge up (uncapped — familiarity grows with observed
    truth); ALL known ids decay a little every sample (so a phone that
    moved cities eventually forgets the old neighborhood). Set size is
    capped both per ping and in total.
    """
    for k in list(known.keys()):
        known[k] = max(0.0, known[k] - 0.005)
        if known[k] <= 0.01:
            del known[k]
    for fid in ids[:12]:
        fid = str(fid)[:64]
        known[fid] = _ema(known.get(fid, 0.0), 1.0)
    while len(known) > MAX_FINGERPRINTS:
        least = min(known, key=known.get)
        del known[least]


def _pings_per_day_estimate(state: dict) -> float:
    """Rough ping cadence estimate for the cluster decay rate, from the
    hour-activity mass. Bounded so decay never stalls or explodes."""
    ha = state.get("hour_activity") or []
    mass = sum(ha) if ha else 0.0
    est = mass * 200.0
    return max(50.0, min(est, 5000.0))


# ─── Transparency / replay helpers (NOT scoring) ──────────────────────────────


def deviation_summary(state: Optional[dict], ping: TelemetryPing) -> dict:
    """Human-readable snapshot of how a ping deviates from the baseline.

    NOT a score — Stage C owns scoring. This exists for the transparency UI
    ("what Waari has learned") and for the Stage D replay harness to assert
    against. Fail-open: any problem yields {"available": False}.
    """
    try:
        if not isinstance(state, dict) or state.get("v") != STATE_VERSION:
            return {"available": False, "reason": "no_baseline"}
        if int(state.get("sample_count", 0)) < WARM_MIN_SAMPLES:
            return {
                "available": False,
                "reason": "warming_up",
                "sample_count": int(state.get("sample_count", 0)),
            }

        ts = _parse_ts(ping.device_timestamp) or _now()
        hour = _hour_bucket(ts)
        deviations = []

        ha = state["hour_activity"]
        if sum(ha) > 0.1:
            max_activity = max(ha)
            if max_activity > 0 and ha[hour] < 0.15 * max_activity:
                deviations.append(f"rarely active at {hour:02d}:00 (this phone's quiet hours)")

        env = state.get("active_envelope")
        if env and (hour < env[0] or hour > env[1]):
            deviations.append(f"outside this phone's active hours ({int(env[0]):02d}:00–{int(env[1]):02d}:00)")

        if ping.speed is not None and state["speed_mean"] is not None:
            mean, var = state["speed_mean"], state["speed_var"] or 0.0
            sd = math.sqrt(var)
            if sd > 0.5 and abs(ping.speed - mean) > 3 * sd:
                deviations.append("speed far outside this phone's usual range")

        clusters = state.get("clusters") or []
        if clusters:
            nearest = min(_haversine_km(c["lat"], c["lng"], ping.lat, ping.lng) for c in clusters)
            if nearest > CLUSTER_FEED_CAP_KM:
                deviations.append("far outside every place this phone usually visits")

        wifi_unknown = _fingerprint_unfamiliarity(state.get("wifi_known") or {}, ping.wifi_bssids or [])
        if wifi_unknown is not None and wifi_unknown > 0.8:
            deviations.append("none of this phone's usual Wi-Fi networks nearby")

        return {
            "available": True,
            "deviations": deviations,
            "sample_count": int(state.get("sample_count", 0)),
        }
    except Exception:
        return {"available": False, "reason": "error"}


def fusion_bonus(conn, device_id: str, ping: TelemetryPing) -> tuple:
    """Stage C: translate a warmed baseline's deviations into a bounded bonus
    on the rule-based theft score.

    Reads the device's baseline row through `conn` (the caller's connection,
    same contract as record_observation) and evaluates the same deviation
    channels deviation_summary uses, each worth FUSION_CHANNEL_WEIGHT points:

      1. Quiet hour: this hour is among the phone's least-active buckets.
      2. Speed: more than 3σ above the phone's usual band.
      3. Places: farther than CLUSTER_FEED_CAP_KM from every habitual place.
      4. Wi-Fi: none of the phone's familiar networks nearby.

    Gates, in order: flag off → 0; no/stale/corrupt state → 0; not warmed →
    0 (an un-warmed baseline is an opinion, not evidence). Any error →
    (0, []) — fusion must never break scoring.

    Returns (bonus, reasons): bonus is 0..FUSION_MAX_BONUS, reasons are
    human-readable strings destined for the ping's anomaly list.
    """
    try:
        if not flags.is_enabled(FUSION_FLAG, default=False):
            return 0, []

        row = conn.execute(
            "SELECT state FROM waari_baselines WHERE device_id=?",
            (device_id,),
        ).fetchone()
        if not row:
            return 0, []
        state = _deserialize_state(row["state"], device_id)
        if not state or int(state.get("sample_count", 0)) < WARM_MIN_SAMPLES:
            return 0, []

        ts = _parse_ts(ping.device_timestamp) or _now()
        hour = _hour_bucket(ts)
        bonus = 0
        reasons = []

        # 1. Quiet hour — a burglary at 3am on a phone that is never awake
        #    at 3am is exactly the signal rules cannot see per-device.
        ha = state.get("hour_activity") or []
        if len(ha) == 24 and sum(ha) > 0.1:
            max_activity = max(ha)
            if max_activity > 0 and ha[hour] < 0.15 * max_activity:
                bonus += FUSION_CHANNEL_WEIGHT
                reasons.append(f"learned: rarely active at {hour:02d}:00")

        # 2. Speed — only when the phone's own band is tight enough to
        #    judge (a wide band has no "outside").
        if ping.speed is not None and state.get("speed_mean") is not None:
            mean, var = state["speed_mean"], state.get("speed_var") or 0.0
            sd = math.sqrt(var)
            if sd > 0.5 and (ping.speed - mean) > 3 * sd:
                bonus += FUSION_CHANNEL_WEIGHT
                reasons.append("learned: speed far above this phone's usual range")

        # 3. Places — beyond every habitual cluster (same cap the learner
        #    uses to distinguish travel from routine).
        clusters = state.get("clusters") or []
        if clusters:
            nearest = min(_haversine_km(c["lat"], c["lng"], ping.lat, ping.lng) for c in clusters)
            if nearest > CLUSTER_FEED_CAP_KM:
                bonus += FUSION_CHANNEL_WEIGHT
                reasons.append("learned: far outside this phone's usual places")

        # 4. Wi-Fi — none of the phone's familiar networks nearby (None =
        #    no data on either side: not enough signal to judge, no fire).
        wifi_unknown = _fingerprint_unfamiliarity(state.get("wifi_known") or {}, ping.wifi_bssids or [])
        if wifi_unknown is not None and wifi_unknown > FUSION_WIFI_UNFAMILIAR:
            bonus += FUSION_CHANNEL_WEIGHT
            reasons.append("learned: none of this phone's usual Wi-Fi nearby")

        return min(bonus, FUSION_MAX_BONUS), reasons
    except Exception:
        logger.warning(
            "waari_baseline: fusion failed — scoring continues without it",
            exc_info=True,
        )
        return 0, []


def _fingerprint_unfamiliarity(known: dict, ids: list) -> Optional[float]:
    """0..1 unfamiliarity of the observed fingerprint set. None = no data on
    either side (not enough signal to judge)."""
    if not ids or not known:
        return None
    familiarity = max((known.get(str(i)[:64], 0.0) for i in ids[:12]), default=0.0)
    return 1.0 - familiarity


def _parse_ts(raw) -> Optional[datetime]:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None


# ─── Persistence + ingest hook ────────────────────────────────────────────────


def record_observation(conn, device_id: str, ping: TelemetryPing) -> None:
    """The ingest hook: read-modify-write the baseline row for one ping.

    Called by the telemetry paths (routes/devices.py) when the
    waari_baseline flag is enabled. Fully fail-open: any problem — flag off,
    device stolen, DB row locked, encryption unavailable — logs and returns.
    """
    try:
        if not flags.is_enabled(BASELINE_FLAG, default=False):
            return

        # Frozen while stolen: a thief must not retrain the profile, and a
        # recovered phone's baseline should resume, not be rewritten.
        dev = conn.execute("SELECT is_stolen FROM devices WHERE id=?", (device_id,)).fetchone()
        if dev and dev["is_stolen"]:
            return

        row = conn.execute(
            "SELECT state FROM waari_baselines WHERE device_id=?",
            (device_id,),
        ).fetchone()
        prev_state = _deserialize_state(row["state"] if row else None, device_id)

        new_state = update_baseline(ping, prev_state)
        if new_state is None or new_state is prev_state:
            return

        now = _now().isoformat()
        blob = _serialize_state(new_state, device_id)
        if row:
            conn.execute(
                "UPDATE waari_baselines SET state=?, sample_count=?, updated_at=? WHERE device_id=?",
                (blob, new_state.get("sample_count", 0), now, device_id),
            )
        else:
            conn.execute(
                "INSERT INTO waari_baselines (device_id, state, sample_count, updated_at) VALUES (?,?,?,?)",
                (device_id, blob, new_state.get("sample_count", 0), now),
            )
        # NOTE: no commit here — the caller owns the transaction (same
        # contract as the telemetry write path).
    except Exception:
        logger.warning(f"waari_baseline: observation not recorded for {device_id}", exc_info=True)


def get_baseline_snapshot(conn, device_id: str) -> Optional[dict]:
    """Decrypted, UI-ready summary of a device's baseline (for the
    transparency endpoint). Returns None when no warmed baseline exists."""
    try:
        if not flags.is_enabled(BASELINE_FLAG, default=False):
            return None
        row = conn.execute(
            "SELECT state, updated_at FROM waari_baselines WHERE device_id=?",
            (device_id,),
        ).fetchone()
        if not row:
            return None
        state = _deserialize_state(row["state"], device_id)
        if not state:
            return None
        return _presentable(state, row["updated_at"])
    except Exception:
        logger.warning("waari_baseline: snapshot failed", exc_info=True)
        return None


def _presentable(state: dict, updated_at) -> dict:
    """Shape the raw state for the dashboard: no coordinates, no raw
    fingerprint identifiers — the owner sees what Waari learned, not a
    surveillance export of themselves."""
    ha = state.get("hour_activity") or [0.0] * 24
    mx = max(ha) or 1.0
    env = state.get("active_envelope")
    clusters = sorted(state.get("clusters") or [], key=lambda c: -c.get("weight", 0))
    wifi = state.get("wifi_known") or {}
    cell = state.get("cell_known") or {}
    return {
        "available": True,
        "sample_count": int(state.get("sample_count", 0)),
        "warmed": int(state.get("sample_count", 0)) >= WARM_MIN_SAMPLES,
        "updated_at": updated_at,
        "active_hours": [int(env[0]), int(env[1])] if env else None,
        "hour_activity": [round(100.0 * v / mx) for v in ha],  # 0..100 per hour
        "usual_speed_kmh": (round(state["speed_mean"] * 3.6, 1) if state.get("speed_mean") is not None else None),
        "usual_dispersion_km": (round(state["disp_mean"], 1) if state.get("disp_mean") is not None else None),
        "known_places": len([c for c in clusters if c.get("weight", 0) >= 0.2]),
        "charging_hours": [h for h, p in enumerate(state.get("charge_prob") or []) if p is not None and p >= 0.5],
        "familiar_networks": {
            "wifi": sum(1 for v in wifi.values() if v >= 0.5),
            "cell": sum(1 for v in cell.values() if v >= 0.5),
        },
    }
