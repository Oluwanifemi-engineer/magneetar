"""
Magneetar SMS Inbound Webhook (extracted from main.py — Phase 0).

Handles Twilio inbound-SMS webhook — the SMS reply return channel.
When a device executes a command delivered via SMS, it replies with an
ACK that arrives here.

Separated from main.py to:
- Reduce main.py from 738 lines to < 400
- Make the Twilio signature verification testable independently
"""

import base64
import hashlib
import hmac
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Optional

from alerts import normalize_phone_to_e164
from config import settings
from database import check_rate_limit, get_db_context
from fastapi import APIRouter, HTTPException, Request
from logging_config import get_logger
from routes.waari import THEFT_CLASS_ALERT_TYPES, WAARI_REPLY_WINDOW_DAYS
from sms_relay import parse_ack_sms

logger = get_logger("magneetar")

router = APIRouter(tags=["SMS"])

# ── Waari was-this-you replies (Stage A) ───────────────────────────────────
# Theft-class alert texts end with the question "/ Reply YES if this was you,
# NO if your device was stolen". A bare YES/NO from a number that owns a
# device with a PENDING ask (inside the reply window) records the verdict.
# Case-insensitive; bare "Y"/"N" accepted — the owner is stressed.
_WAARI_YES = frozenset({"yes", "y"})
_WAARI_NO = frozenset({"no", "n"})


def _parse_waari_reply(body: str) -> Optional[str]:
    """Return 'false_alarm' | 'confirmed_theft' for a YES/NO reply, else None."""
    if not body:
        return None
    word = body.strip().lower()
    if word in _WAARI_YES:
        return "false_alarm"  # "was this you?" → YES → the alert misfired
    if word in _WAARI_NO:
        return "confirmed_theft"  # "was this you?" → NO → real theft
    return None


def _handle_waari_reply(from_number: str, label: str):
    """Match a YES/NO reply to the sender's device's most recent pending
    theft-class ask and record the verdict."""
    from database import get_db_context
    from routes.waari import record_waari_feedback

    e164 = normalize_phone_to_e164(from_number, settings.PHONE_COUNTRY_CODE)
    with get_db_context() as conn:
        # The device the sender controls: sms_phone is the owner-confirmed
        # number for SMS commands, so it is the strongest identity we have
        # for a reply — no pairing code needed. Fall back to the alert-phone
        # field, which the owner sets for exactly this purpose.
        device = conn.execute(
            """SELECT id, sms_phone, alert_phone FROM devices
               WHERE (sms_phone IS NOT NULL AND sms_phone != '')
                  OR (alert_phone IS NOT NULL AND alert_phone != '')"""
        ).fetchall()
        match = None
        for row in device:
            for col in ("sms_phone", "alert_phone"):
                stored = row[col]
                if stored and normalize_phone_to_e164(stored, settings.PHONE_COUNTRY_CODE) == e164:
                    match = row["id"]
                    break
            if match:
                break
        if not match:
            logger.warning(f"Waari SMS reply from unmatched number {from_number} — ignoring")
            return {"status": "unknown_sender"}

        device_id = match
        # Most recent un-answered theft-class incident for this device.
        types = ",".join("?" for _ in THEFT_CLASS_ALERT_TYPES)
        cutoff = (datetime.now(timezone.utc) - timedelta(days=WAARI_REPLY_WINDOW_DAYS)).isoformat()
        incident = conn.execute(
            f"""SELECT MIN(a.id) AS alert_id, MIN(a.sent_at) AS sent_at
                FROM alerts a
                WHERE a.device_id = ?
                  AND a.alert_type IN ({types})
                  AND datetime(a.sent_at) >= datetime(?)
                GROUP BY substr(datetime(a.sent_at), 1, 16)
                ORDER BY sent_at DESC
                LIMIT 1""",
            (device_id, *THEFT_CLASS_ALERT_TYPES, cutoff),
        ).fetchone()
        if not incident:
            logger.info(f"Waari SMS reply for {device_id}: no pending ask — ignoring")
            return {"status": "no_pending_ask"}

        feedback_id = record_waari_feedback(
            conn,
            device_id,
            label=label,
            source="sms_reply",
            alert_id=incident["alert_id"],
            responded_by=e164,
        )
        conn.commit()

    logger.info(
        "waari_feedback_recorded",
        extra={"extra_data": {"device_id": device_id, "label": label, "source": "sms_reply"}},
    )
    return {"status": "recorded", "feedback_id": feedback_id, "label": label}


@router.post("/api/sms/inbound")
async def sms_inbound_webhook(request: Request):
    """Twilio inbound-SMS webhook — the SMS reply return channel."""
    signature = request.headers.get("X-Twilio-Signature", "")
    auth_token = settings.TWILIO_AUTH_TOKEN
    if not signature or not auth_token:
        raise HTTPException(status_code=403, detail="SMS inbound webhook not configured")

    form = dict(await request.form())
    from_number = (form.get("From") or "").strip()
    body = (form.get("Body") or "").strip()

    canonical_url = str(request.url)
    sorted_params = urllib.parse.urlencode(sorted(form.items()))
    expected = base64.b64encode(
        hmac.new(
            auth_token.encode(),
            f"{canonical_url}{sorted_params}".encode(),
            hashlib.sha1,
        ).digest()
    ).decode()
    if not hmac.compare_digest(expected, signature):
        logger.warning("SMS inbound: Twilio signature mismatch — rejecting")
        raise HTTPException(status_code=403, detail="Invalid Twilio signature")

    parsed = parse_ack_sms(body)
    if not parsed:
        parsed = _parse_waari_reply(body)
        if parsed:
            return _handle_waari_reply(from_number, parsed)
        return {"status": "ignored"}
    command_id, ack_status = parsed

    if not check_rate_limit(f"sms_inbound:{from_number}", "sms_inbound", 10, 1):
        logger.warning(f"SMS inbound: rate limited for sender {from_number}")
        raise HTTPException(status_code=429, detail="SMS inbound rate limit exceeded")

    with get_db_context() as conn:
        row = conn.execute(
            "SELECT c.device_id, c.status, d.sms_phone FROM commands c "
            "JOIN devices d ON c.device_id=d.id "
            "WHERE c.id=? AND c.delivery_channel='sms'",
            (command_id,),
        ).fetchone()
        if not row:
            return {"status": "unknown_command"}
        if row["status"] != "pending":
            return {"status": "already_acknowledged"}

        device_phone = (row["sms_phone"] or "").strip()
        if not device_phone:
            return {"status": "no_phone_configured"}
        if normalize_phone_to_e164(from_number, settings.PHONE_COUNTRY_CODE) != normalize_phone_to_e164(
            device_phone, settings.PHONE_COUNTRY_CODE
        ):
            logger.warning(
                f"SMS inbound: ack for command {command_id} from " f"non-owner number {from_number} — rejecting"
            )
            return {"status": "sender_mismatch"}

        conn.execute(
            "UPDATE commands SET status=?, executed_at=? WHERE id=?",
            (ack_status, datetime.now(timezone.utc).isoformat(), command_id),
        )
        conn.commit()

    logger.info(
        "SMS inbound ack applied",
        extra={
            "extra_data": {
                "command_id": command_id,
                "status": ack_status,
                "device_id": row["device_id"],
            }
        },
    )
    return {"status": "acknowledged", "command_id": command_id}
