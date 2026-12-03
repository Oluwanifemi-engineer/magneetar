"""
Full, FK-safe test-database reset.

The suite runs ONE config/database generation against ONE test database (see
conftest.py — no file evicts modules mid-collection any more), so a reset
fixture has to clear every table, not only the ones its own file writes.
Rows left behind by another file (e.g. waari_feedback / waari_baselines,
which a telemetry ping fills in) keep foreign-key references into
devices/users, so `DELETE FROM devices` fails with
"FOREIGN KEY constraint failed" as soon as the suite runs in one process.

TABLE_DELETE_ORDER is children-before-parents: every table appears after
all the tables that reference it (derived from the schema in database.py),
so each DELETE is unconstrained.
"""

# Child tables first; `users` and `devices` last. Regenerate from the schema
# if a new FK is added: PRAGMA foreign_key_list() over every table.
TABLE_DELETE_ORDER = (
    "abuse_reports",
    "alerts",
    "analytics_events",
    "api_keys",
    "audit_log",
    "cell_location_cache",
    "circle_devices",
    "circle_members",
    "circles",
    "commands",
    "data_export_requests",
    "device_shares",
    "evidence_cases",
    "fcm_tokens",
    "geofences",
    "heartbeats",
    "locations",
    "media",
    "recovery_sightings",
    "recovery_requests",
    "tracking_consents",
    "waari_baselines",
    "waari_feedback",
    "devices",
    "email_verify_tokens",
    "error_log",
    "guardian_profiles",
    "mesh_beacons",
    "mesh_sightings",
    "p2p_pairings",
    "password_reset_tokens",
    "payments",
    "privacy_consents",
    "rate_limits",
    "revoked_tokens",
    "users",
)


def reset_database() -> None:
    """Delete every table's rows in FK-safe order."""
    import database  # lazy: follows the suite's live module generation

    with database.get_db_context() as conn:
        for table in TABLE_DELETE_ORDER:
            conn.execute(f"DELETE FROM {table}")
        conn.commit()
