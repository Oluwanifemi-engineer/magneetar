# Magneetar — Architecture

**Authority:** this document defines the system's intended shape. It supersedes every prior
architecture, hosting and deployment document in this repo (listed in §7).

**Decided:** 2026-09-20 · **Owner:** Oluwanifemi · **Status:** accepted, execution in stages (§6)

---

## 1. The core promise — the only test anything must pass

> **A stolen Android phone keeps reporting its location and captures evidence, and the owner
> can see it and lock or wipe the phone.**

Every component in this system is justified by that sentence or it is deleted. "We might need
it later" is not a justification; it is how the repo accumulated 175 route decorators, five
notification channels, five deploy targets and 1.4k lines of code nothing imports.

Diagnostic that produced this rewrite: the surface did not grow *because the product needed
it* — it grew because each capability was added as a **file** and never as a **decision**.
`e2e_encryption.py` (201 lines) exists and nothing imports it, so the product appears
encrypted and is not. That gap between appearance and reality is the defect being fixed here.

---

## 2. Target shape

```
        Android app (Kotlin)                        Owner's browser (Next.js static)
   tracking · evidence · lock/wipe                        map · evidence · commands
              │                                                    │
              │  device key                          session cookie (httpOnly)
              └────────────────┬───────────────────────────────────┘
                               ▼
                    ┌─────────────────────┐
                    │   API — FastAPI     │   1 service, 1 deploy path
                    │   (Railway)         │
                    └──────┬───────┬──────┘
                           │       │
        ┌──────────────────┘       └───────────────────┐
        ▼                                              ▼
  Postgres (1)                          Object storage (Cloudflare R2)
  identity · devices · telemetry        evidence bytes, owner-only
  media keys · commands                 via presigned URLs
        ▲
        │  FCM push — the ONLY command and alert channel
        └────────────────── Android app
```

**Law of the system:** telemetry and evidence must survive a redeploy. Today they do not
(§3.1).

---

## 3. The faults this shape fixes

| # | Fault | Evidence |
|---|---|---|
| 3.1 | **Evidence has no durable storage in production.** `MT_MEDIA_DIR=/app/media`, written by `media_store.save_media()`, and **no volume is attached to the API service** — `railway volume list` shows volumes only for Redis and the two Postgres services. Every redeploy destroys every piece of user evidence. | `docker-compose.yml:66` mounts `magneetar-media:/app/media`; Railway has no equivalent |
| 3.2 | **No schema authority.** Four mechanisms create tables: raw `CREATE TABLE` in `database.py` (41) and `database_postgres.py` (34), `migrations.py` (482 lines, never imported), and an `alembic/` tree that is never invoked and whose `versions/` holds a `.sql` file rather than a revision. Schema changes in production are ad-hoc and unrepeatable. | `grep include_router` / alembic inspection |
| 3.3 | **Three auth identities** for two kinds of principal: owner JWT in `localStorage`, owner API keys (`mtk_`), device keys. | `lib/api.ts`, `server/user_auth.py`, `domains/identity/` |
| 3.4 | **Five channels for zero users** — WhatsApp, USSD, SMS, email, push — each with its own secret and test, none proven. Email is not merely unconfigured; `email_service.py` (408 lines) is imported by nothing. | Railway variables; dead-module scan |
| 3.5 | **Five deploy targets** — local compose, Kubernetes, Oracle-free, Railway, rolling — and six deploy scripts, with CI `deploy.yml` silently skipping because `PRODUCTION_HOST` is unset. | `.github/workflows/deploy.yml` |
| 3.6 | **Capability without wiring:** 7 modules, ~1.9k lines, imported by nothing. | dead-module scan (§4.3) |

---

## 4. Decisions

### A1 — One platform, one deploy path
**Railway** hosts the API, Postgres and (later) the object store. The static dashboard is
served by Cloudflare Pages. Two targets is the floor for two genuinely different artifacts;
five is not a strategy.
**Deletes:** `kubernetes/`, `scripts/deploy-kubernetes.sh`, `scripts/deploy-oracle-free.sh`,
`scripts/deploy-rolling.sh`, `scripts/deploy-mvp.sh`, `scripts/deploy-railway.sh`;
`docker-compose.yml` survives as a local-development file only, never as a production path.
CI becomes the single deploy trigger, replacing the dead `deploy.yml`.

### A2 — Evidence bytes live in object storage, never on container disk
**Cloudflare R2** (S3-compatible, zero egress, already the intended provider in the orphaned
`cdn_storage.py`). Postgres holds media *keys and metadata*; R2 holds the bytes; the owner
receives **presigned URLs**, so evidence is reachable by the owner and nobody else.
**Deletes:** filesystem-backed `media_store` writes, the `MT_MEDIA_DIR` container path.
**Requires:** `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_R2_ACCESS_KEY_ID`,
`CLOUDFLARE_R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`.

### A3 — One schema authority: Alembic with real revisions
Migrations are the single way the schema changes, and they run as a deploy step, not on
import.
**Deletes:** `CREATE TABLE` blocks in `database.py`/`database_postgres.py`, `migrations.py`,
`migrations/add_family_circles.py`, and the decorative `alembic/versions/001_base_schema.sql`.

### A4 — Two identities, not three
- **Owner:** a session established by the API and carried in an **httpOnly, Secure, SameSite
  cookie**. No token in `localStorage` — a security product may not lose a session to one XSS.
- **Device:** the device key (`domains/identity`), unchanged.
**Deletes:** owner API keys (`mtk_`, including the login page's API KEY tab), the 2FA surface,
and client-side token persistence.

### A5 — One channel: FCM push
Remote commands and alerts travel over the app's own push connection, with an HTTP poll as
the only fallback.
**Deletes:** `routes/whatsapp.py`, `routes/ussd.py`, `routes/sms.py`, `email_service.py`, the
WhatsApp/USSD/SMS secrets, and the marketing claims that depend on them.

### A6 — The dashboard stays a static export — deliberately
It is an authenticated app with no SEO need, and static export is genuinely the right answer.
The thing that changes is **auth**, which moves to A4. Marketing and app stay in one build
until splitting them earns its keep.
**Deletes:** nothing yet; recorded so the choice is a choice.

### A7 — One database engine: Postgres
**Deletes:** SQLite code paths in `database.py`, `database_adapter.py`, and the
`test_postgres_adapter_parity.py` parity suite that exists only to police a migration that
already finished.

### A8 — Delete unwired capability
**Deletes:** `cdn_storage.py`, `database_adapter.py`, `db_pool.py`, `device_attestation.py`,
`e2e_encryption.py`, `email_service.py`, `hardware_tags.py`, `migrations.py`.

### A9 — Documentation becomes small enough to be true
**Deletes:** ~96 of 104 documents (see §7). Target: eight documents, each one current.

### A10 — Optional surface leaves the codebase, not just the UI
Deleting a router is how a feature becomes absent. "Disabled" is how it becomes a lie.

---

## 5. The strip — measured

### 5.1 Routers: 14 mounted → 7 kept

Mounted in `infrastructure/router_registry.py`.

| Router | Keep | Delete |
|---|---|---|
| `user_auth` (6) | ✅ login/session | |
| `user_security` (8) | ✅ password, verification | |
| `devices` (12) | ✅ device register + telemetry | |
| `dashboard` (19) | ✅ owner auth + profile | |
| `dashboard_devices` (13) | ✅ device list + detail | |
| `dashboard_commands` (4) | ✅ lock / wipe / locate | |
| `apk` | ✅ sideload distribution | |
| `circles` (10) | | ❌ family sharing — post-launch |
| `consent` (9) | | ❌ no consumer surface uses it |
| `admin` (9) | | ❌ no admin UI exists |
| `mesh` (6) | | ❌ guardian network — no opt-in flow |
| `payments` (5) | | ❌ dormant until one real transaction is possible |
| `metrics` (4) | | ❌ observability belongs in the platform |
| `whatsapp` (2) | | ❌ replaced by FCM (A5) |
| `ussd` (1) | | ❌ replaced by FCM (A5) |
| `sms` (1) | | ❌ replaced by FCM (A5) |

**Keep 62 route decorators, delete 47.** Deleted routers are removed with their tests, so the
suite measures the system that exists.

### 5.2 Deferred by decision — grow back only with an ADR

Payments and the Guardian tier · family circles · guardian mesh · WhatsApp/USSD/SMS · iOS app
· Kubernetes. Each returns when a written decision justifies it, not before.

---

## 6. Execution stages

The system stays runnable at the end of every stage, and each stage is its own commit range.

| Stage | Work | Exit criterion |
|---|---|---|
| **S0** | Evidence durability (A2) — R2 store, presigned URLs, upload on the device path | Evidence uploaded, survives an API redeploy, downloadable only by its owner |
| **S1** | One deploy path (A1) — CI deploys both halves; delete five deploy targets | A push to `main` ships site and API with no manual step |
| **S2** | One schema authority (A3) — Alembic with a real baseline revision | A fresh database is built entirely by migrations |
| **S3** | Two identities (A4) — cookie sessions; delete API keys + 2FA | Login sets an httpOnly cookie; no token in `localStorage` |
| **S4** | Delete the optional surface (A10, §5.1) + unwired modules (A8) | 7 routers mounted; dead-module scan reports zero |
| **S5** | Documentation prune (A9) | ≤ 8 documents, every claim current or marked UNVERIFIED |
| **S6** | One channel (A5) | Commands arrive by push on a real device; no WhatsApp/USSD/SMS code path exists |

**Order is deliberate.** S0 protects user data and must come first. S1 makes every later stage
verifiable. S3 and S4 shrink what S2 then has to migrate. S5 last, so the docs describe the
system that is actually left.

---

## 7. Documents this replaces

Superseded — keep for history, do not cite, do not update:

`docs/architecture.md` · `docs/ARCHITECTURE_REDESIGN.md` · `docs/two-flavor-architecture.md` ·
`docs/SECURE_AUTH_ARCHITECTURE.md` · `docs/MOBILE_APP_ARCHITECTURE.md` ·
`docs/postgres-migration.md` · `docs/SQLITE_SCALING_PLAN.md` · `docs/offline-network-design.md` ·
`docs/HOSTING_COMPARISON.md` · `docs/DEPLOYMENT.md` · `docs/DEPLOYMENT_GUIDE.md` ·
`docs/DEPLOYMENT_INSTRUCTIONS.md` · `docs/deployment.md` · `docs/NEON_POSTGRES_SETUP.md` ·
`docs/backend-architecture.md` (empty)

Surviving set, target eight:
`docs/ARCHITECTURE.md` (this) · `docs/SYSTEM_PLAN.md` ·
`docs/adr/0006-play-submission-gated-on-real-world-validation.md` ·
`docs/REAL_WORLD_VALIDATION_PLAN.md` · `docs/PRIVACY_POLICY.md` · `docs/DESIGN_TOKENS.md` ·
`docs/DEVELOPER_SETUP.md` · `docs/runbook.md`

---

## 8. Open decisions

| ID | Decision | Blocks |
|---|---|---|
| OA-1 | R2 credentials provisioned, and bucket naming/retention policy | S0 |
| OA-2 | Whether the sideload APK router stays or distribution moves fully off-platform | S4 |
| OA-3 | Payments: delete now and rebuild when the Guardian tier is real, or keep dormant | S4 |

## 9. Change log

| Date | Change |
|---|---|
| 2026-09-20 | Created. Shape chosen deliberately from the core promise in §1, with the surface measured (§5) rather than assumed. |
