"""
Magneetar Alert System
Multi-channel alerts: Email (SendGrid), SMS (Termii), WhatsApp (Twilio), Push (FCM).
"""

import asyncio
import json
import logging
import os
import random
import re
import time
from datetime import datetime, timezone

import httpx
from config import settings

# Import circuit breaker for external services
try:
    from circuit_breaker import get_sendgrid_breaker

    CIRCUIT_BREAKER_ENABLED = True
except ImportError:
    CIRCUIT_BREAKER_ENABLED = False

# Alert types that MUST always deliver — theft, SIM swap, and factory-reset
# attempts are emergencies; quiet hours and per-device type toggles must never
# silence them.
ALWAYS_DELIVER_TYPES = {"theft_detected", "factory_reset", "sim_changed"}

# All alert types the system can raise (drives per-device type toggles).
ALL_ALERT_TYPES = {
    "theft_detected",
    "sim_changed",
    "battery_low",
    "device_offline",
    "device_recovered",
    "factory_reset",
    "geofence_exit",
}

# All channels send_all can use (drives per-device channel toggles).
ALL_CHANNELS = ["email", "whatsapp", "sms", "push"]

logger = logging.getLogger(__name__)


class ChannelPermanentError(Exception):
    """Raised when a channel failure cannot be fixed by retrying.

    Bad credentials or a permanent provider rejection (HTTP 401/403) will
    fail identically on every attempt, so retrying only multiplies alert
    latency by retries-per-channel. With two misconfigured Twilio channels
    (SMS + WhatsApp) and one retry each, a single sim_changed alert was
    blocking the device's location POST for ~21s of serial backoff — the
    phone's request must not pay that price. The retry wrapper returns
    immediately on this exception; transient failures (timeouts, 5xx, network
    blips) still get their retry. The channel name is carried in the message
    (str(e)) so callers don't need structured access to it.
    """


# Default mapping from template placeholders ({{1}}, {{2}}, ...) to alert data
# keys. Used when MT_TWILIO_WHATSAPP_TEMPLATE_VARIABLES is unset — keep in sync
# with the template created in the Twilio Console.
DEFAULT_WHATSAPP_TEMPLATE_VARIABLES = {
    "1": "location",
    "2": "time",
    "3": "score",
}


def normalize_phone_to_e164(phone: str, default_country_code: str = "234") -> str:
    """Convert a phone number to E.164 format for Twilio.

    Twilio requires recipient numbers in E.164 (e.g. +2348081234567).
    Users commonly enter local formats, so normalize only the UNAMBIGUOUS
    cases (never guess on bare digits, which could be a number already
    carrying a country code or an unrelated ID):
      - "+2348081234567"            → unchanged (already E.164)
      - "08081234567" (national)    → +2348081234567
      - "002348081234567" (dialing) → +2348081234567
      - "2348081234567" (CC, no +)  → +2348081234567
      - "+1 (555) 123-4567"         → +15551234567 (formatting stripped)
    Everything else is returned unchanged.
    """
    if not phone:
        return phone
    cleaned = re.sub(r"[\s\-().]", "", phone.strip())
    if cleaned.startswith("+"):
        return cleaned
    if cleaned.startswith("00"):
        return "+" + cleaned[2:]
    if cleaned.startswith("0") and len(cleaned) >= 10:
        # National number, e.g. Nigerian 0808... → +234808...
        return "+" + default_country_code + cleaned[1:]
    if cleaned.isdigit() and cleaned.startswith(default_country_code):
        # International number typed without the '+' prefix
        return "+" + cleaned
    return phone


class AlertEngine:
    """Send alerts via multiple channels with graceful degradation.

    Reliability features:
    - Exponential backoff with jitter (1 retry per channel)
    - Per-channel failure tracking (circuit-breaker light)
    - Timeout per HTTP call (10s)
    """

    # ── Retry / Circuit-Breaker ─────────────────────────────────────────
    MAX_CONSECUTIVE_FAILURES = 5
    """If a channel fails this many times consecutively, the circuit opens."""
    CIRCUIT_BREAKER_COOLDOWN = 300
    """Seconds after opening the circuit before allowing a probe attempt (half-open state). Default 5 minutes."""

    def __init__(self):
        """Initialize alert engine with per-instance circuit-breaker state."""
        self._channel_failures: dict[str, int] = {}
        self._channel_disabled_at: dict[str, float] = {}

    def _should_skip_channel(self, channel: str) -> bool:
        """Check if a channel should be skipped (circuit-breaker open).

        Automatically allows a probe attempt after CIRCUIT_BREAKER_COOLDOWN seconds
        (half-open state) so that transient provider outages don't permanently disable alerts.
        """
        failures = self._channel_failures.get(channel, 0)
        if failures < self.MAX_CONSECUTIVE_FAILURES:
            return False

        # Circuit is open — check if cooldown has elapsed (half-open probe)
        disabled_at = self._channel_disabled_at.get(channel, 0.0)
        if time.time() - disabled_at > self.CIRCUIT_BREAKER_COOLDOWN:
            logger.info("Channel '%s' circuit breaker cooldown elapsed — allowing probe attempt", channel)
            return False

        return True

    def _record_success(self, channel: str):
        self._channel_failures[channel] = 0
        self._channel_disabled_at.pop(channel, None)  # clean up stale timestamp

    def _record_failure(self, channel: str):
        self._channel_failures[channel] = self._channel_failures.get(channel, 0) + 1
        failures = self._channel_failures[channel]
        if failures >= self.MAX_CONSECUTIVE_FAILURES:
            self._channel_disabled_at[channel] = time.time()
            logger.error(
                "Channel '%s' circuit opened after %d consecutive failures. " "Will re-try in %ds.",
                channel,
                failures,
                self.CIRCUIT_BREAKER_COOLDOWN,
            )

    async def _send_with_retry(self, channel: str, send_fn, *args, **kwargs) -> bool:
        """Send with one retry using exponential backoff + jitter."""
        if self._should_skip_channel(channel):
            logger.warning(
                "Skipping channel '%s' — circuit breaker open for %ds",
                channel,
                int(time.time() - self._channel_disabled_at.get(channel, 0)),
            )
            return False

        for attempt in range(2):  # Attempt 0 and attempt 1
            try:
                success = await send_fn(*args, **kwargs)
                if success:
                    self._record_success(channel)
                    return True
                # send_fn returned False (e.g., API returned non-200)
                if attempt == 0:
                    wait = 1.0 + random.random()  # 1–2s jitter
                    logger.info("Retrying %s in %.1fs (attempt %d)", channel, wait, attempt + 1)
                    await asyncio.sleep(wait)
            except ChannelPermanentError as e:
                # Bad credentials/config — retrying cannot succeed; fail fast
                # so broken providers never stall the caller (e.g. the device
                # request that triggered the alert).
                logger.warning("Channel '%s' permanently failing (%s) — not retrying", channel, e)
                self._record_failure(channel)
                return False
            except Exception as e:
                logger.warning("%s attempt %d failed: %s", channel, attempt + 1, e)
                if attempt == 0:
                    wait = 1.0 + random.random()
                    await asyncio.sleep(wait)

        self._record_failure(channel)
        return False

    ALERT_TEMPLATES = {
        "theft_detected": {
            "subject": "🚨 MAGNEETAR ALERT: Device theft detected",
            "email": (
                "Your device may have been stolen. Open the dashboard to track it in real-time.\n\n"
                "Location: {location}\nTime: {time}\nThreat Score: {score}/100\n\n"
                "Was this you? Open the dashboard to confirm or dismiss this alert — "
                "your answer teaches Waari what is normal for this phone."
            ),
            "sms": (
                "MAGNEETAR: Your phone may be stolen. Track it at magneetar.me/dashboard. "
                "Location: {location}. Reply YES if this was you, NO if your phone was stolen"
            ),
            "push_title": "🚨 Theft Detected",
            "push_body": "Your device is moving suspiciously. Was this you? Open the dashboard to answer.",
        },
        "sim_changed": {
            "subject": "⚠️ MAGNEETAR: SIM card changed",
            "email": (
                "A different SIM card was detected in your device.\n\n"
                "New SIM detected at: {location}\nTime: {time}\n\n"
                "Was this you? Open the dashboard to confirm or dismiss this alert."
            ),
            "sms": (
                "MAGNEETAR: SIM changed on your device at {location}. "
                "Reply YES if this was you, NO if your phone was stolen"
            ),
            "push_title": "⚠️ SIM Changed",
            "push_body": "A new SIM card was inserted in your device. Was this you?",
        },
        "battery_low": {
            "subject": "🔋 MAGNEETAR: Device battery critical",
            "email": "Your device battery is at {battery}%.\n\nLast known location: {location}",
            "sms": "MAGNEETAR: Device at {battery}% battery. Last location: {location}",
            "push_title": "🔋 Battery Critical",
            "push_body": "Device battery at {battery}%. Location saved.",
        },
        "device_offline": {
            "subject": "📡 MAGNEETAR: Device went offline",
            "email": "Your device has been offline since {time}.\n\nLast known location: {location}",
            "sms": "MAGNEETAR: Device offline since {time}. Last: {location}",
            "push_title": "📡 Device Offline",
            "push_body": "Your device went offline at {time}.",
        },
        "device_recovered": {
            "subject": "✅ MAGNEETAR: Device appears recovered",
            "email": "Your device is back at a known location.\n\nLocation: {location}\nTime: {time}",
            "sms": "MAGNEETAR: Device back at known location. Check dashboard.",
            "push_title": "✅ Device Recovered",
            "push_body": "Your device appears to be back in a safe location.",
        },
        "factory_reset": {
            "subject": "🚨 MAGNEETAR CRITICAL: Factory reset attempted",
            "email": (
                "A factory reset was attempted on your device.\n\n"
                "Location: {location}\nTime: {time}\nEvidence has been captured.\n\n"
                "Was this you? Open the dashboard to confirm or dismiss this alert."
            ),
            "sms": (
                "MAGNEETAR CRITICAL: Factory reset attempted at {location}. Evidence captured. "
                "Reply YES if this was you, NO if your phone was stolen"
            ),
            "push_title": "🚨 Factory Reset",
            "push_body": "Factory reset attempted. Evidence captured. Was this you?",
        },
        "geofence_exit": {
            "subject": "📍 MAGNEETAR: Device left safe zone",
            "email": "Your device left the safe zone '{zone_name}'.\n\nLocation: {location}\nTime: {time}",
            "sms": "MAGNEETAR: Device left safe zone '{zone_name}' at {location}.",
            "push_title": "📍 Left Safe Zone",
            "push_body": "Device left '{zone_name}'.",
        },
    }

    async def send_email(self, to: str, template: str, data: dict) -> bool:
        """Send email via SendGrid API with circuit breaker protection."""
        if not settings.SENDGRID_API_KEY:
            return False

        # Check circuit breaker
        if CIRCUIT_BREAKER_ENABLED:
            breaker = get_sendgrid_breaker()
            if not breaker.can_execute():
                logger.warning("SendGrid circuit breaker is OPEN - skipping email")
                return False

        tmpl = self.ALERT_TEMPLATES.get(template, {})
        subject = tmpl.get("subject", f"MAGNEETAR Alert: {template}")
        body = tmpl.get("email", "").format(**data)

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    "https://api.sendgrid.com/v3/mail/send",
                    headers={
                        "Authorization": f"Bearer {settings.SENDGRID_API_KEY}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "personalizations": [{"to": [{"email": to}]}],
                        "from": {"email": "alerts@magneetar.me", "name": "Magneetar"},
                        "subject": subject,
                        "content": [{"type": "text/plain", "value": body}],
                    },
                    timeout=10,
                )
                success = response.status_code in (200, 202)
                if CIRCUIT_BREAKER_ENABLED:
                    if success:
                        breaker.record_success()
                    else:
                        breaker.record_failure()
                if response.status_code in (401, 403):
                    raise ChannelPermanentError(f"email: SendGrid rejected credentials (HTTP {response.status_code})")
                return success
        except ChannelPermanentError:
            raise  # let the retry wrapper fail fast on bad credentials
        except Exception as e:
            logger.warning("Email send failed: %s", e)
            if CIRCUIT_BREAKER_ENABLED:
                breaker.record_failure()
            return False

    async def send_sms(self, to: str, template: str, data: dict) -> bool:
        """Send SMS via Twilio (preferred) or Termii (fallback)."""
        to = normalize_phone_to_e164(to, settings.PHONE_COUNTRY_CODE)
        tmpl = self.ALERT_TEMPLATES.get(template, {})
        message = tmpl.get("sms", "").format(**data)

        # ── Preferred: Twilio SMS (same account as WhatsApp) ─────────────
        twilio_permanent = False
        if settings.TWILIO_SID and settings.TWILIO_AUTH_TOKEN and settings.TWILIO_SMS_FROM:
            try:
                async with httpx.AsyncClient() as client:
                    response = await client.post(
                        f"https://api.twilio.com/2010-04-01/Accounts/{settings.TWILIO_SID}/Messages.json",
                        auth=(settings.TWILIO_SID, settings.TWILIO_AUTH_TOKEN),
                        data={
                            "To": to,
                            "From": settings.TWILIO_SMS_FROM,
                            "Body": message,
                        },
                        timeout=10,
                    )
                    if response.status_code in (200, 201):
                        return True
                    logger.warning("Twilio SMS returned %d: %s", response.status_code, response.text[:300])
                    if response.status_code in (401, 403):
                        twilio_permanent = True
            except Exception as e:
                logger.warning("Twilio SMS send failed: %s", e)
                # fall through to Termii fallback below

        # ── Fallback: Termii API (Nigerian provider) ──────────────────────
        if not settings.TERMII_API_KEY:
            # Twilio rejected the credentials AND there is no fallback — a
            # permanent failure, so the caller stops retrying instead of
            # burning serial backoff on every alert.
            if twilio_permanent:
                raise ChannelPermanentError("sms: Twilio rejected credentials and no Termii fallback is configured")
            return False

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    "https://api.termii.com/api/sms/send",
                    json={
                        "to": to,
                        "from": "Magneetar",
                        "sms": message,
                        "type": "plain",
                        "api_key": settings.TERMII_API_KEY,
                    },
                    timeout=10,
                )
                if response.status_code == 200:
                    return True
                if response.status_code in (401, 403):
                    raise ChannelPermanentError(f"sms: Termii rejected credentials (HTTP {response.status_code})")
        except ChannelPermanentError:
            raise
        except Exception as e:
            logger.warning("SMS send failed: %s", e)
        return False

    async def send_push(self, device_token: str, template: str, data: dict) -> bool:
        """Send push notification via Firebase Cloud Messaging (FCM v1).
        Uses asyncio.to_thread() to avoid blocking the event loop with Firebase's synchronous SDK.
        """
        if not settings.FIREBASE_CREDENTIALS:
            return False

        tmpl = self.ALERT_TEMPLATES.get(template, {})
        title = tmpl.get("push_title", "Magneetar Alert")
        body = tmpl.get("push_body", "").format(**data)

        try:
            import firebase_admin
            from firebase_admin import credentials, messaging

            # Initialize Firebase app if not already initialized
            try:
                firebase_admin.get_app()
            except ValueError:
                # Parse credentials — supports both file path and JSON string
                cred_path = settings.FIREBASE_CREDENTIALS
                if cred_path.startswith("{"):
                    import json as _json

                    cred = credentials.Certificate(_json.loads(cred_path))
                else:
                    cred = credentials.Certificate(cred_path)
                # Initialize in a thread to avoid blocking on file I/O
                await asyncio.to_thread(firebase_admin.initialize_app, cred)

            # Build the FCM message
            message = messaging.Message(
                notification=messaging.Notification(
                    title=title,
                    body=body,
                ),
                token=device_token,
                android=messaging.AndroidConfig(
                    priority="high",
                    notification=messaging.AndroidNotification(
                        sound="default",
                        priority="high",
                        channel_id="mt_alerts",
                        click_action="FLUTTER_NOTIFICATION_CLICK",
                    ),
                ),
                data={
                    "type": template,
                    "title": title,
                    "body": body,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    **{k: str(v) for k, v in data.items()},
                },
            )

            # Send in thread to avoid blocking the async event loop
            response = await asyncio.to_thread(messaging.send, message)
            logger.info("Push notification sent: %s", response)
            return True

        except ImportError:
            logger.warning("firebase-admin not installed. Run: pip install firebase-admin")
            return False
        except Exception as e:
            # A stale/uninstalled app's token (NotRegistered / 404) will never
            # succeed — retrying it only multiplies the device request's
            # latency (each dead token costs a firebase call + backoff).
            # Classify it as permanent so the retry wrapper fails fast; the
            # token stays in the table until re-registration replaces it.
            # Prefer the typed exception (firebase_admin.messaging.UnregisteredError)
            # when available, with string-matching on the code/message as the
            # version-tolerant fallback.
            code = getattr(e, "code", "") or ""
            err = str(e)
            stale = "NotRegistered" in err or "registration-token-not-registered" in (code + err)
            if not stale:
                try:
                    from firebase_admin.messaging import UnregisteredError

                    stale = isinstance(e, UnregisteredError)
                except Exception:
                    stale = False
            if stale:
                raise ChannelPermanentError(f"push: stale FCM token rejected ({code or 'NotRegistered'})")
            logger.error("Push notification failed: %s", e)
            return False

    async def send_whatsapp(self, to: str, template: str, data: dict) -> bool:
        """Send WhatsApp message via Twilio.

        Two modes:
        1. TEMPLATE (recommended for business-initiated alerts like theft):
           When MT_TWILIO_WHATSAPP_TEMPLATE_SID is set, sends ContentSid +
           ContentVariables. Templates work OUTSIDE the 24h window, so real
           theft alerts always deliver. Placeholder variables come from
           MT_TWILIO_WHATSAPP_TEMPLATE_VARIABLES (defaults to location/time/score).
        2. FREE-FORM (sandbox / within the 24h window): when no template SID
           is configured, falls back to Body text.

        Recipient must have joined the Twilio sandbox first (send the join
        keyword to the sandbox number) or be approved for the production
        WhatsApp sender. If you see 63010/63017/63018 in the logs, the template
        is missing, unapproved, or the variables don't match the template.
        """
        if not settings.TWILIO_SID or not settings.TWILIO_AUTH_TOKEN:
            return False

        to = normalize_phone_to_e164(to, settings.PHONE_COUNTRY_CODE)
        tmpl = self.ALERT_TEMPLATES.get(template, {})

        # Build the payload: template mode (ContentSid) or free-form (Body)
        payload: dict = {
            "To": f"whatsapp:{to}",
            "From": settings.TWILIO_WHATSAPP_FROM,
        }
        if settings.TWILIO_WHATSAPP_TEMPLATE_SID:
            variables = dict(settings.TWILIO_WHATSAPP_TEMPLATE_VARIABLES) or DEFAULT_WHATSAPP_TEMPLATE_VARIABLES
            content_variables = {k: str(data.get(v, "")) for k, v in variables.items()}
            payload["ContentSid"] = settings.TWILIO_WHATSAPP_TEMPLATE_SID
            payload["ContentVariables"] = json.dumps(content_variables)
        else:
            # Only build the free-form text when actually using Body — avoids
            # dead work and a KeyError risk in template mode when data lacks
            # a key the SMS template references.
            message = tmpl.get("sms", "").format(**data)  # Reuse SMS template
            payload["Body"] = message

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"https://api.twilio.com/2010-04-01/Accounts/{settings.TWILIO_SID}/Messages.json",
                    auth=(settings.TWILIO_SID, settings.TWILIO_AUTH_TOKEN),
                    data=payload,
                    timeout=10,
                )
                if response.status_code in (200, 201):
                    return True
                body = response.text[:300]
                logger.warning("Twilio WhatsApp returned %d: %s", response.status_code, body)
                if response.status_code in (401, 403):
                    raise ChannelPermanentError(f"whatsapp: Twilio rejected credentials (HTTP {response.status_code})")
                if any(code in body for code in ("63010", "63016", "63017", "63018")):
                    logger.warning(
                        "WhatsApp message rejected — template problem. Set "
                        "MT_TWILIO_WHATSAPP_TEMPLATE_SID to an approved Content "
                        "template (HX...) and ensure MT_TWILIO_WHATSAPP_TEMPLATE_"
                        "VARIABLES maps placeholders to data keys (location, time, "
                        "score). Within the 24h window free-form Body works without "
                        "a template."
                    )
                return False
        except ChannelPermanentError:
            raise  # let the retry wrapper fail fast on bad credentials
        except Exception as e:
            logger.warning("WhatsApp send failed: %s", e)
            return False

    def _load_device_alert_prefs(self, device_id: str) -> dict:
        """Read per-device alert preferences from the devices row.

        Returns dict with 'channels' (list or None = all), 'enabled_types'
        (set or None = all), 'quiet_hours_start'/'quiet_hours_end' (int hour
        0-23 or None). Any failure degrades to global defaults so a DB hiccup
        can never suppress emergency alerts.

        get_db_context is imported INSIDE the method (codebase convention, see
        main.py / offline_monitor.py): test_e2e evicts the database module from
        sys.modules mid-suite, and a stale import-time binding would read a DB
        path from a dead module instance.
        """
        from database import get_db_context

        prefs = {
            "channels": None,
            "enabled_types": None,
            "quiet_hours_start": None,
            "quiet_hours_end": None,
        }
        try:
            with get_db_context() as conn:
                row = conn.execute(
                    "SELECT alert_channels, enabled_types, quiet_hours_start, quiet_hours_end "
                    "FROM devices WHERE id=?",
                    (device_id,),
                ).fetchone()
                if not row:
                    return prefs
                if row["alert_channels"]:
                    try:
                        channels = json.loads(row["alert_channels"])
                        if isinstance(channels, list):
                            prefs["channels"] = [c for c in channels if c in ALL_CHANNELS]
                    except (ValueError, TypeError):
                        pass
                if row["enabled_types"]:
                    try:
                        types = json.loads(row["enabled_types"])
                        if isinstance(types, list):
                            prefs["enabled_types"] = set(types) & ALL_ALERT_TYPES
                    except (ValueError, TypeError):
                        pass
                # Quiet hours are INTEGER on fresh DBs, but the earliest
                # migration added them with TEXT affinity — coerce both forms.
                for field in ("quiet_hours_start", "quiet_hours_end"):
                    val = row[field]
                    if val is not None and str(val).lstrip("-").isdigit():
                        prefs[field] = int(val)
        except Exception as e:
            logger.warning("Could not load alert preferences for %s: %s", device_id, e)
        return prefs

    def _in_quiet_hours(self, start: int, end: int) -> bool:
        """True when the current local hour is inside the [start, end) window.

        Handles wraparound (e.g. 22 -> 6 means overnight 22:00-06:00). A
        missing or equal start/end is never a suppression window.
        """
        if start is None or end is None or start == end:
            return False
        hour = datetime.now().hour
        if start < end:
            return start <= hour < end
        return hour >= start or hour < end  # wraps past midnight

    def _log_alert(
        self, device_id: str, alert_type: str, channel: str, data: dict, delivered: bool, recipient: str = ""
    ) -> None:
        """Persist an alert attempt. delivered=False = suppressed or failed.

        Suppressed attempts are still recorded so incident dedup stays intact
        (the offline monitor keys on an alerts row to alert once per outage)
        and so the dashboard's alert history is a truthful audit trail.
        Failures to write the log are warnings, never raised: the alert itself
        already fired (or was intentionally suppressed) — a logging hiccup must
        not crash the caller.
        """
        safe_data = {k: (v if v is not None else "") for k, v in data.items()}
        message_text = self.ALERT_TEMPLATES.get(alert_type, {}).get("sms", "")
        try:
            log_message = message_text.format(**safe_data)
        except (KeyError, IndexError):
            log_message = message_text  # fall back to raw template
        from database import get_db_context  # see _load_device_alert_prefs

        try:
            with get_db_context() as conn:
                conn.execute(
                    """INSERT INTO alerts (device_id, alert_type, channel, recipient, message, delivered)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (device_id, alert_type, channel, recipient, log_message, delivered),
                )
                conn.commit()
        except Exception as e:
            logger.warning("Failed to log alert row for %s/%s/%s: %s", device_id, alert_type, channel, e)

    async def send_all(
        self, device_id: str, alert_type: str, data: dict, channels: list[str] = None
    ) -> dict[str, bool]:
        """
        Send alert via all configured channels.
        Returns dict of channel -> success status.

        Per-device preferences (from the devices row) refine the defaults:
        - channels:      restrict which channels fire (None = all four). NOTE:
                         an explicit `channels` argument bypasses this for the
                         call (no current caller does so)
        - enabled_types: alert types that may alert (None = all); emergencies
                         (theft, SIM change, factory reset) always deliver
        - quiet hours:   non-emergency alerts are suppressed between the
                         configured start/end hours (None = never)
        Suppressed attempts are still persisted (delivered=0) so the
        offline-monitor's alerts-table dedup records the incident — otherwise it
        would re-match the device on every sweep (audit spam + wasted DB work).
        """
        prefs = self._load_device_alert_prefs(device_id)

        # Enabled-type gate — emergency types are never silenced.
        if (
            prefs["enabled_types"]
            and alert_type not in ALWAYS_DELIVER_TYPES
            and alert_type not in prefs["enabled_types"]
        ):
            logger.info("Alert '%s' suppressed for %s — type disabled per-device", alert_type, device_id)
            for ch in channels or ALL_CHANNELS:
                self._log_alert(device_id, alert_type, ch, data, delivered=False)
            return {c: False for c in (channels or ALL_CHANNELS)}

        # Quiet-hours gate — emergencies always deliver.
        if alert_type not in ALWAYS_DELIVER_TYPES and self._in_quiet_hours(
            prefs["quiet_hours_start"], prefs["quiet_hours_end"]
        ):
            logger.info("Alert '%s' suppressed for %s — inside quiet hours", alert_type, device_id)
            for ch in channels or ALL_CHANNELS:
                self._log_alert(device_id, alert_type, ch, data, delivered=False)
            return {c: False for c in (channels or ALL_CHANNELS)}

        if channels is None:
            # Email is optional — included when configured; WhatsApp is a core
            # channel alongside SMS and push (phone number required).
            channels = prefs["channels"] or ALL_CHANNELS

        results = {}

        # Get alert recipients — resolution order:
        #   1. Explicit values in the alert data (highest priority)
        #   2. Per-device settings stored on the devices row
        #   3. Global environment defaults (MT_ALERT_PHONE / MT_ALERT_EMAIL)
        from database import get_db_context  # see _load_device_alert_prefs

        email_to = data.get("email") or ""
        phone_to = data.get("phone") or ""
        if not email_to or not phone_to:
            try:
                with get_db_context() as conn:
                    row = conn.execute(
                        "SELECT alert_email, alert_phone FROM devices WHERE id=?", (device_id,)
                    ).fetchone()
                    if row:
                        if not email_to:
                            email_to = row["alert_email"] or ""
                        if not phone_to:
                            phone_to = row["alert_phone"] or ""
            except Exception:
                pass  # DB unavailable — fall back to env defaults below
        if not email_to:
            email_to = os.environ.get("MT_ALERT_EMAIL", "")
        if not phone_to:
            phone_to = os.environ.get("MT_ALERT_PHONE", "")
        if phone_to:
            phone_to = normalize_phone_to_e164(phone_to, settings.PHONE_COUNTRY_CODE)

        # Look up stored FCM tokens from the database
        push_tokens: list[str] = []
        if data.get("push_token"):
            push_tokens = [data["push_token"]]
        else:
            try:
                with get_db_context() as conn:
                    # First, try to get tokens registered by this specific device
                    rows = conn.execute(
                        "SELECT DISTINCT fcm_token FROM fcm_tokens WHERE device_id=? ORDER BY updated_at DESC",
                        (device_id,),
                    ).fetchall()
                    push_tokens = [r["fcm_token"] for r in rows]

                    # If no device-specific tokens found, broadcast to ALL registered tokens.
                    # This handles:
                    #   - Old tokens stored under "api_key_user" (backward compat)
                    #   - Tokens registered without device_id ("broadcast")
                    #   - Tokens from other devices the user may have
                    if not push_tokens:
                        rows = conn.execute(
                            "SELECT DISTINCT fcm_token FROM fcm_tokens ORDER BY updated_at DESC"
                        ).fetchall()
                        push_tokens = [r["fcm_token"] for r in rows]
            except Exception:
                pass

        for channel in channels:
            success = False
            if channel == "email" and email_to:
                success = await self._send_with_retry("email", self.send_email, email_to, alert_type, data)
            elif channel == "sms" and phone_to:
                success = await self._send_with_retry("sms", self.send_sms, phone_to, alert_type, data)
            elif channel == "push":
                # Send push to all registered FCM tokens
                if push_tokens:
                    for token in push_tokens:
                        token_success = await self._send_with_retry("push", self.send_push, token, alert_type, data)
                        if token_success:
                            success = True  # At least one succeeded
            elif channel == "whatsapp" and phone_to and settings.TWILIO_SID and settings.TWILIO_AUTH_TOKEN:
                # Skip silently when Twilio isn't fully configured (send_whatsapp
                # requires BOTH SID and Auth Token) — avoids needless retries and
                # circuit-breaker failures for a channel that was never set up
                # (mirrors how email only fires when email_to exists).
                success = await self._send_with_retry("whatsapp", self.send_whatsapp, phone_to, alert_type, data)

            results[channel] = success

            # Log alert to database
            recipient = email_to if channel == "email" else (phone_to if channel in ("sms", "whatsapp") else "fcm")
            self._log_alert(device_id, alert_type, channel, data, success, recipient)

        return results


# Singleton
alert_engine = AlertEngine()
