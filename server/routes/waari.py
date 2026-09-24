"""
Waari Feedback Routes (Stage A — label capture)

Every theft-class alert (theft_detected / factory_reset / sim_changed)
should eventually resolve to an owner response: was this actually theft?
These labels are the fuel for the learned scoring layers — without them the
engine can never know its own false-alarm rate.

Endpoints (dashboard-facing):
- POST /api/dashboard/devices/{device_id}/waari-feedback   record a response
- GET  /api/dashboard/devices/{device_id}/waari-feedback   feedback history
- GET  /api/dashboard/waari/asks                           pending asks (theft-class
                                                           incidents without a verdict)
- GET  /api/dashboard/devices/{device_id}/waari-baseline   what Waari learned
                                                           (Stage B transparency)

Conversational channels:
- SMS YES/NO replies are parsed in routes/sms.py and recorded here via
  record_waari_feedback() — the ask text tells the owner which is which
  ("Reply YES if this was you, NO if your device was stolen").
- The recover endpoint (dashboard_devices.mark_device_recovered) records a
  confirmed_theft label with the closed case context.

Labels:
  confirmed_theft  — owner says the device was really stolen
  false_alarm      — owner says it was them (normal use misread as theft)
  not_me           — someone else had the device, but it was not a theft
  legit_travel     — real movement/travel, not suspicious
  auto_recovered   — reserved for Stage B: once the per-device baseline
                     exists, an un-answered ask on a device whose telemetry
                     provably resumed ITS OWN normal can be closed with this
                     label. A thief who knows the PIN also "resumes normal
                     use", so Stage A deliberately records human verdicts
                     only — a weak proxy here would poison the labels this
                     whole system exists to collect.
"""

import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from auth import require_dashboard_auth
from database import get_db
from fastapi import APIRouter, Depends, HTTPException
from logging_config import get_logger
from routes.dashboard_helpers import _assert_device_access

logger = get_logger("magneetar.waari")

router = APIRouter(tags=["Waari"])

# The labels an owner (or an automated sweep) may record. Kept as a frozenset
# so the API validator and the SMS parser validate against exactly one
# vocabulary — a typo'd label would silently poison the training data.
VALID_LABELS = frozenset(
    {
        "confirmed_theft",
        "false_alarm",
        "not_me",
        "legit_travel",
        "auto_recovered",
    }
)

VALID_SOURCES = frozenset({"dashboard", "sms_reply", "whatsapp", "auto_recovered"})

# Human-submittable labels — auto_recovered is system-recorded only: a human
# claiming it would be indistinguishable from the sweep's own label.
HUMAN_LABELS = VALID_LABELS - {"auto_recovered"}

# Alert types that constitute a "theft-class ask" — the ones an owner must be
# able to confirm or dismiss. These are exactly the emergency alerts
# (alerts.ALWAYS_DELIVER_TYPES) that always deliver and so can always be
# answered.
THEFT_CLASS_ALERT_TYPES = ("theft_detected", "factory_reset", "sim_changed")

# How long after an alert an owner response is still surfaced as pending.
ASK_WINDOW_DAYS = 7

# How long after an alert a SMS YES/NO reply is still accepted. Deliberately
# longer than the ask window: an owner checking a stranded phone may only
# reach their SMS app hours later, and a late verdict still beats no verdict.
WAARI_REPLY_WINDOW_DAYS = 14


def record_waari_feedback(
    conn,
    device_id: str,
    label: str,
    source: str,
    alert_id: int = None,
    responded_by: str = None,
    waari_score: int = None,
    threat_level: str = None,
    anomalies: list = None,
) -> str:
    """Persist one feedback label and return its id.

    Shared by the dashboard endpoint, the SMS YES/NO parser, and the
    auto-recovery sweep so every path records the same shape.

    `conn` is the caller's open connection — the caller commits (route
    handlers commit once per request), matching how enqueue_command() and
    persist_location() receive their connections.
    """
    if label not in VALID_LABELS:
        raise ValueError(f"Invalid waari feedback label: {label!r}")
    if source not in VALID_SOURCES:
        raise ValueError(f"Invalid waari feedback source: {source!r}")

    feedback_id = uuid4().hex
    conn.execute(
        """INSERT INTO waari_feedback
           (id, device_id, alert_id, label, source, waari_score, threat_level, anomalies, responded_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            feedback_id,
            device_id,
            alert_id,
            label,
            source,
            waari_score,
            threat_level,
            json.dumps(anomalies) if anomalies else None,
            responded_by,
        ),
    )
    return feedback_id


def _feedback_history(conn, device_id: str, limit: int = 50) -> list[dict]:
    """Newest-first feedback rows for one device."""
    rows = conn.execute(
        """SELECT id, alert_id, label, source, waari_score, threat_level,
                  anomalies, responded_by, created_at
           FROM waari_feedback WHERE device_id=?
           ORDER BY created_at DESC LIMIT ?""",
        (device_id, limit),
    ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["anomalies"] = json.loads(d["anomalies"]) if d["anomalies"] else None
        result.append(d)
    return result


@router.post("/api/dashboard/devices/{device_id}/waari-feedback")
async def submit_waari_feedback(
    device_id: str,
    body: dict,
    db=Depends(get_db),
    auth: str = Depends(require_dashboard_auth),
):
    """Record the owner's response to a theft-class alert.

    Body: {"label": "confirmed_theft|false_alarm|not_me|legit_travel",
           "alert_id"?: int, "waari_score"?: int, "threat_level"?: str,
           "anomalies"?: [str]}
    """
    label = (body or {}).get("label", "")
    if label not in HUMAN_LABELS:
        raise HTTPException(
            status_code=400,
            detail="label must be one of: confirmed_theft, false_alarm, not_me, legit_travel",
        )

    alert_id = (body or {}).get("alert_id")
    if alert_id is not None and not isinstance(alert_id, int):
        raise HTTPException(status_code=400, detail="alert_id must be an integer alerts.id")

    _assert_device_access(db, device_id, auth, min_role="admin")
    device = db.execute("SELECT id FROM devices WHERE id=?", (device_id,)).fetchone()
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")

    if alert_id is not None:
        alert = db.execute(
            "SELECT id FROM alerts WHERE id=? AND device_id=?",
            (alert_id, device_id),
        ).fetchone()
        if not alert:
            raise HTTPException(status_code=404, detail="Alert not found for this device")

    feedback_id = record_waari_feedback(
        db,
        device_id,
        label=label,
        source="dashboard",
        alert_id=alert_id,
        responded_by=auth,
        waari_score=(body or {}).get("waari_score"),
        threat_level=(body or {}).get("threat_level"),
        anomalies=(body or {}).get("anomalies"),
    )
    db.commit()

    log_label = label
    logger.info(
        "waari_feedback_recorded",
        extra={"extra_data": {"device_id": device_id, "label": log_label, "alert_id": alert_id}},
    )
    return {"status": "ok", "feedback_id": feedback_id, "label": label}


@router.get("/api/dashboard/waari/asks")
async def list_waari_asks(
    db=Depends(get_db),
    auth: str = Depends(require_dashboard_auth),
):
    """Theft-class incidents still awaiting an owner verdict, newest first.

    Dedup: send_all logs one alerts row PER CHANNEL, so one incident produces
    up to 4 rows — incidents are grouped by (device, type, minute-of-sent)
    per the canonical-incident convention in test_sim_change.py. An incident
    is pending when NO feedback exists for the device recorded at or after
    the incident started (any later verdict answers the ask).
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=ASK_WINDOW_DAYS)).isoformat()
    types = ",".join("?" for _ in THEFT_CLASS_ALERT_TYPES)

    rows = db.execute(
        f"""SELECT a.device_id,
                   a.alert_type,
                   MIN(a.id) AS alert_id,
                   MAX(a.delivered) AS delivered,
                   MIN(a.sent_at) AS first_sent_at,
                   MAX(a.message) AS message,
                   d.alias AS device_alias,
                   d.model AS device_model,
                   d.is_stolen
            FROM alerts a
            JOIN devices d ON d.id = a.device_id
            WHERE a.alert_type IN ({types})
              AND datetime(a.sent_at) >= datetime(?)
            GROUP BY a.device_id, a.alert_type, substr(datetime(a.sent_at), 1, 16)
            ORDER BY first_sent_at DESC
            LIMIT 200""",
        (*THEFT_CLASS_ALERT_TYPES, cutoff),
    ).fetchall()

    asks = []
    for r in rows:
        # datetime() on both sides normalizes the DB's mixed ISO-8601 /
        # SQLite-space timestamp formats (the drift that silently broke the
        # retention purge before — never compare raw strings here).
        answered = db.execute(
            """SELECT 1 FROM waari_feedback
               WHERE device_id=? AND datetime(created_at) >= datetime(?) LIMIT 1""",
            (r["device_id"], r["first_sent_at"]),
        ).fetchone()
        if answered:
            continue  # a verdict already exists for this (or a later) incident
        d = dict(r)
        d["delivered"] = bool(d["delivered"])
        d["is_stolen"] = bool(d["is_stolen"])
        asks.append(d)
        if len(asks) >= 100:
            break

    return {"asks": asks, "ask_window_days": ASK_WINDOW_DAYS}


@router.get("/api/dashboard/devices/{device_id}/waari-feedback")
async def get_waari_feedback(
    device_id: str,
    db=Depends(get_db),
    auth: str = Depends(require_dashboard_auth),
):
    """Feedback history for one device (newest first)."""
    _assert_device_access(db, device_id, auth, min_role="viewer")
    return {"feedback": _feedback_history(db, device_id)}


@router.get("/api/dashboard/devices/{device_id}/waari-baseline")
async def get_waari_baseline(
    device_id: str,
    db=Depends(get_db),
    auth: str = Depends(require_dashboard_auth),
):
    """What Waari has learned about this device (Stage B, shadow mode).

    Transparency, not surveillance: the response carries normalized activity
    patterns and COUNTS, never raw coordinates or Wi-Fi/cell identifiers.
    404s when the waari_baseline flag is off or no warmed baseline exists —
    the dashboard treats that as "nothing learned yet".
    """
    _assert_device_access(db, device_id, auth, min_role="viewer")
    from waari_baseline import get_baseline_snapshot

    snapshot = get_baseline_snapshot(db, device_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="No baseline available for this device")
    return snapshot
