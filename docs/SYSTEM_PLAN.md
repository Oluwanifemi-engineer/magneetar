# Magneetar — System Plan

**Authority:** This is the single source of truth for what Magneetar *is*, what state it is
actually in, and the order in which it gets fixed. Where any other document disagrees with
this one, this one wins.

**Last verified:** 2026-09-20 · **Owner:** Oluwanifemi · **Current phase:** P0

---

## 0. How to use this document

- §1 is **fact**, measured against live systems. If you change the system, update §1.
- §2 is the **target**. §4 is the **ordered work** to get there.
- A phase is not "mostly done". It is done when its **exit criteria** pass.
- Anything in this repo that is not verified is labelled **UNVERIFIED**. That label is not
  an insult; it is a to-do.

**Why this document exists:** the project had 104 files in `docs/`, seven of them describing
deployment, and none of them describing the deployment that was actually running. The result
was a system that appeared to be deployed and was not. Order of operations was missing, not
effort.

---

## 1. Verified current state (2026-09-20)

### 1.1 Live topology — two halves, deployed two different ways

| Public host | Actually served by | Version | How it updates |
|---|---|---|---|
| `magneetar.me` | `magneetar-dashboard` Docker container (nginx, Next.js static export) **on the owner's workstation** | 1.5.0 | **Manual**: `docker compose build dashboard` |
| `app.magneetar.me` | same container | 1.5.0 | Manual |
| `api.magneetar.me` | **Railway** (`server` service) | `1.5.0` | `railway up` or GitHub (unreliable) |
| Database | **Railway Postgres** (in-project `Postgres`), via `${{Postgres.DATABASE_URL}}` | — | Railway-managed |

Ingress for `magneetar.me` / `app.magneetar.me` is a **Cloudflare Tunnel**
(`magneetar-tunnel` → cloudflared, config in `deploy/cloudflared/config.yml`) pointing at
`dashboard:80` on the workstation.

`api.magneetar.me` does **not** go through that tunnel — it is Railway
(`server: railway-hikari`). The tunnel's `api.magneetar.me → server:8000` ingress rule is
**dead config** and its local target (`magneetar-server`, port 8002) is still on **1.4.4**.

### 1.2 What is proven working

| Capability | Evidence |
|---|---|
| API health + DB connectivity | `GET /health` → `{"status":"online","version":"1.5.0","database":true}` |
| Register → login → token | `POST /api/auth/register` → `200` + tokens; `POST /api/auth/user/login` → `200`; wrong password → `401` |
| Email case-insensitivity | Uppercase variant of a lowercase-registered address logs in `200` |
| Landing page shows the real product | Public HTML contains `Live capture from the shipped dashboard` + `/screenshots/command-center.webp` |
| Real capture assets | All four `*.webp` return `200` with correct byte sizes on `magneetar.me` |
| Android build | `applicationId com.magneetar.app`, `versionCode 17`, flavors `sideload` + `play` |
| Android icon assets | Adaptive icon background/monochrome layers + legacy PNGs on-brand; resource compile passes |
| New-user journey | `/signup` driven through the real UI lands on `/dashboard`, and the session survives a reload (Playwright, 16 s) |
| Returning-user journey | `/login` driven through the real UI lands on `/dashboard` |

### 1.3 Known defects and false claims

Ordered by severity. Every row is grounded in a command or measurement run on 2026-09-20.
Defect numbers were renumbered into strict severity order during the visual audit of
2026-09-20; earlier references to D1/D2 map to the same two critical defects.

| # | Severity | Defect | Evidence |
|---|---|---|---|
| D1 | **Critical** | The production website runs on the owner's personal workstation. Sleep, reboot, or a `docker` restart takes `magneetar.me` down. | `docker ps` → `magneetar-dashboard` local, behind local `magneetar-tunnel` |
| D2 | **Critical** | CI deploy is dead: `.github/workflows/deploy.yml` requires `secrets.PRODUCTION_HOST`, which is unset, so it prints a warning and **skips**. Every push to `main` is a no-op for the website. | Workflow source + no deploy triggered on the last push |
| D3 | **Critical** | The landing page's four product tabs show **one** screenshot plus the **same image three times**, and the distinct one is 96.7 % bright on a `#030712` background. Shipped 2026-09-20 (`e856982`) after verifying file sizes and HTTP 200s rather than image content. | Pairwise pixel diffs of `public/screenshots/*.webp`: `evidence`/`remote`/`theft` differ by 0.5–0.9/255. `command-center.webp` mean luminance 208/255 |
| D4 | **High** | The source capture set is untrustworthy: **five of the seven** "distinct" desktop captures are pixel-identical, because the tab was never actually switched during capture. | Pairwise diffs on `dashboard/design/stitch/captures/`: `03-desktop-sentinel` vs `04-desktop-{commands,evidence,location,zones}` all < 1.0/255 |
| D5 | **High** | No email provider is configured in production, so `forgot-password`, `reset-password`, and `verify-email` cannot complete. `docs/roadmap.md` claims *"Resend provider — reset/verify links finally reach users"*. | No `RESEND*`/`SMTP*`/`MAIL*` vars on the Railway service |
| D6 | ~~High~~ **RESOLVED IN CODE (2026-09-22) — live after next API deploy** | The password-reset path being dead means a forgotten password has **no** self-serve remedy, and there is **no** change-password endpoint in the API. **`POST /api/auth/change-password` now exists** (step-up gated, strength-checked, 10 tests) with a Settings → Password card in the dashboard; email-based self-serve reset still needs P1.2's provider. | `server/user_security.py`; `tests/test_change_password.py` 10/10 in solo + full-suite runs; dashboard 228/228 |
| D7 | **High** | Secrets hygiene: a Neon connection string was exposed to scrollback during the migration and Neon itself is quota-dead but not deleted. | Neon `InsufficientResourcesError` (compute quota exceeded) |
| D8 | **High** | A Content-Security-Policy violation blocks the Cloudflare Insights beacon on **every** page, so web analytics has never recorded anything. | Browser console on `/`, `/login`, `/dashboard`: `script-src` rejects `static.cloudflareinsights.com` |
| D9 | **High** | The app pages are a separate design generation from the landing: the login page still carries `'EVIDENCE SEALED · TAMPER-EVIDENT'`, decorative `teal-500`/`cyan-500` glows that exist nowhere in the brand contract, a `text-[8px]` DEMO badge, and an emerald primary CTA. | `dashboard/src/app/login/page.tsx:34,145-147,196,369` |
| D10 | **Medium** | Railway hosts a **second, empty** Postgres service (`Postgres-yZf-`) plus a volume, consuming the project's 3-volume limit. | `railway` volume listing |
| D11 | **Medium** | `docs/roadmap.md` reports test counts (558/211) and feature states (Guardian mesh "live") that no longer match reality (671 backend / 209 dashboard; mesh has no opt-in flow and is labelled off in-product). | Suite runs this session; mesh route inspection |
| D12 | **Medium** | Two competing ADR directories exist: `docs/adr/` (10 files) and `docs/adrs/` (1 file, `ADR-0001-database-choice.md`), which contradicts `docs/adr/0001-sqlite-as-primary-database.md`. Three ADR files are zero bytes. | Directory listings |
| D13 | **Medium** | `/login`, `/signup`, and `/dashboard` all report the landing marketing title, because the app pages are client components with no metadata of their own. | `page.title()` captured per route during the Playwright audit |
| D14 | **Medium** | A new user's dashboard opens behind a blocking "Install Magneetar — download the APK" modal, shown even in a desktop browser where installing an APK is impossible. | Visible-text capture of `/dashboard` after a real signup |
| D15 | ~~Low~~ **RESOLVED (2026-09-22)** | Dead/stale config: tunnel rule for `api.magneetar.me`; six overlapping deploy scripts; local `magneetar-server` pinned at 1.4.4. **The six deploy scripts are deleted** (A1); the tunnel's dead api rule remains to be removed from the Cloudflare dashboard (operator action, not repo). | `git rm scripts/deploy*.sh`; Makefile deploy targets removed |
| D16 | **Low** | Micro-text survives in the app chrome (`10px: Menu`, `10px: Commands`, `8px: Devices`); the landing sweep covered `components/landing/` only. | Computed font sizes during the Playwright audit |
| D17 | **High** | Text colour was expressed as alpha on top of an already-muted token, so contrast failed at the glyph rather than in the palette: 40+ call sites sat below AA. `mag-primary` never clears **2.59:1** at any opacity, and `emerald-400` needs 80 % to pass at all. | Computed against the three dark surfaces + live render: `text-mag-text-muted/60` = 3.39:1, `text-emerald-500/50` = 2.66:1, `text-white/40` = 2.41:1 |
| D18 | **High** | `reset-password` shipped as a **light** page (`bg-white`, `text-gray-900`) inside a dark-first product, with a submit button whose label was `text-gray-900` on a `from-gray-900` gradient — a dark label on a dark button. `ThemeConsistency.test.tsx` covers login/signup/forgot/verify but **not** reset-password: the one page missing from the guard was the one that was broken. | `dashboard/src/app/reset-password/page.tsx`; the test file's page list |
| D19 | **High** | The primary button is emerald with white text (**2.54:1**, below AA) across the shared button primitive, landing nav, pricing, download, sidebar and map controls — contradicting the token contract, which reserves the brand accent for primary actions and emerald for status only. `globals.css` marks `.btn-emerald` a legacy alias to remove "once all callers migrated": the migration was started and abandoned. | `grep 'bg-emerald-500.*text-white'`; the token contract comment in `tailwind.config.ts` |
| D20 | ~~Medium~~ **RETRACTED** | I recorded a 401 on `GET /api/auth/me` as an auth defect. It was **my own harness error** — an unverified, empty `Bearer` token, not a server behaviour. Five of five fresh logins return 200, and an *empty* token produces exactly the recorded `{"detail":"Authorization required"}`. **No product defect.** Recorded rather than deleted because a false defect in this register costs the same as a missed one. | `-H "Authorization: Bearer "` → 401 `Authorization required`; 5× login → `/me` = 200 |
| D21 | ~~Medium~~ **RESOLVED** | A new account's dashboard opened as an almost-empty screen: `sidebarOpen` defaults to `false`, and the collapsed desktop sidebar was a 48px strip containing nothing but its own toggle chevron. It now carries an icon rail (Overview, Circles, Devices, Disconnect) that expands and scrolls to the section, each control labelled. | Before: `sidebarOpen:false` → 7 text nodes, `aside[48×40]` empty. After: `aside[48×196]`, 5 named controls |
| D22 | ~~Low~~ **RESOLVED** | The sidebar stated the device count four ways at once. The plain count is gone from the Devices header, which now shows only the unique archived figure; the aggregate stays in the Overview. | Live dashboard body text |
| D23 | ~~Medium~~ **RESOLVED** | Iconography had no scale: icons shipped at **17 distinct sizes** including the near-duplicates 13/14, 15/16, 17/18 and 8/9/10/11/12, and **14 icons were lucide shapes redrawn by hand** at hardcoded pixel sizes and strokes (1.2, 1.5) while real lucide icons rendered at 2 — so the same glyph differed between screens. | Source grep for `size={N}`; a live DOM scan of every rendered `svg` found the hand-drawn ones, which the grep could not |
| D25 | ~~Low~~ **RESOLVED** | No formatter existed, so hand-edited drift accumulated in formatting that no gate inspects: whole-line attribute joins (`onClick={…}           className=`), mixed indentation, stray runs of spaces. **Seven** such joins were repaired by hand in this session before a tool existed to stop them. Prettier now owns it, with a blocking `format:check` in CI and a pre-commit hook. | `grep -nE '\}[[:space:]]{8,}[a-zA-Z-]+='` found 7; `npm run format:check` is now the gate |
| D26 | **Medium** | Storybook **does not build**. `npx storybook build` fails with `SB_BUILDER-WEBPACK5_0002 (WebpackInvocationError): Cannot read properties of undefined (reading 'tap')` — `@storybook/builder-webpack5` colliding with the webpack bundled inside Next — and warns `Could not resolve addon "./.storybook/addon-figma-designs"`. It got as far as loading `.storybook/preview.tsx`, so the config is read; the builder is what fails. Not investigated further: whether Storybook ever worked is unknown, and it is not part of any gate. | `npx storybook build` output |
| D24 | ~~Low~~ **RESOLVED** | Dashboard lint was **gated nowhere**. CI ran `tsc` and `test:ci` but never eslint (flake8 is enforced for Python; its dashboard counterpart was not), and `next lint` **exits 0 even while printing warnings** — so a genuine `react-hooks/exhaustive-deps` warning (a missing `useEffect` dependency in `app/dashboard/page.tsx`) sat in the tree indefinitely. A blocking `--max-warnings=0` step now makes a warning fail the build. | `npm run lint` → exit 0 with the warning present; `npm run lint -- --max-warnings=0` → exit 1 with it, 0 without |

### 1.4 Explicitly UNVERIFIED — do not present as working

- Evidence/media **durability in production**: the object-storage backend (R2) exists and is
  tested (2026-09-22 — fail-closed contract, 22 tests), but the four `MT_R2_*` variables are
  **not yet set on Railway**, so production still runs the disk backend on an ephemeral
  container. R2 is live only when a `head_object` succeeds against the production bucket.
- WhatsApp and USSD channels: fail-closed until `MT_WHATSAPP_VERIFY_TOKEN`,
  `MT_USSD_WEBHOOK_SECRET`, `MT_PAYSTACK_SECRET` and `MT_PAYSTACK_WEBHOOK_SECRET` are set.
  No real Meta handshake or telco agreement has ever occurred.
- Payments: no real Paystack transaction has ever been processed end-to-end.
- Device Admin lock/wipe behaviour across OEMs (Xiaomi, Samsung, Tecno, Infinix, Itel).
- Monitoring/alerting: Sentry and health-alert scripts exist; whether they actually fire in
  production is untested.
- The new deploy pipeline (2026-09-22): workflow code is in place and correct by inspection,
  but **zero real deploys have run** — the five secrets in the deploy.yml header are unset.
  Production still serves from the workstation until the first successful pipeline run.

---

## 2. Target architecture

One deploy path per artifact. No production component runs on a personal workstation.

```
Users ─┬─ magneetar.me / app.magneetar.me
       │        └─ Cloudflare Pages  (static Next.js export, free, CDN)
       │             ▲ deployed by CI on push to main
       │
       └─ api.magneetar.me
                └─ Railway (server service)
                     └─ Railway Postgres (single service)   [DST: Neon deleted]
                          └─ Evidence media: object storage, verified + backed up
```

**Rules this architecture enforces**

1. Nothing user-facing is served from a laptop.
2. `git push origin main` is the only deploy trigger for both halves.
3. Exactly one Postgres, exactly one deploy script.
4. Every channel that is not provisioned is **off and says so** in the product.
5. Every number in the docs is either measured or labelled UNVERIFIED.

---

## 3. Rules of engagement

1. **No new features until Phase P1 is closed.** The system's problem is delivery, not scope.
2. **One deploy path.** New scripts may not be added while two already overlap.
3. **Truth in docs.** Any claim about production is either backed by a command output in §1
   or marked UNVERIFIED.
4. **Fail closed.** Unprovisioned channels stay disabled rather than falling back to
   insecure defaults.
5. **Nothing is "done" without an exit criterion.** "It compiles" is not evidence.
6. **Verify content, not plumbing.** A file that is the right size, returns `200`, and has a
   unique checksum can still contain the wrong picture. D3 shipped because `md5`, byte size,
   and HTTP status all passed while the image itself was never compared to its neighbours.
   Any claim of the form "this shows X" must be checked against X.

---

## 4. The plan

### P0 — Establish truth and stop the bleeding *(now)*

| # | Task | Exit criterion |
|---|---|---|
| P0.1 | Publish this document as the single source of truth | `docs/SYSTEM_PLAN.md` committed; competing deployment docs marked superseded |
| P0.2 | Restore owner access to production | Owner logs into `magneetar.me` and sees the dashboard |
| P0.3 | Move the website off the workstation | `magneetar.me` served by Cloudflare Pages; workstation containers stopped; site survives a reboot |
| P0.4 | Make CI actually deploy | A push to `main` updates both the site and the API with no manual step |
| P0.5 | Secrets hygiene | Neon deleted, password rotation done, no credential in shell history |
| P0.6 | Reclaim wasted resources | `Postgres-yZf-` and its volume deleted |

**Dependencies:** P0.5 and P0.6 are independent and can happen any time after P0.2.
P0.3 must precede P0.4.

### P1 — Make production real *(after P0)*

| # | Task | Exit criterion |
|---|---|---|
| P1.1 | One authoritative deploy path; retire the six overlapping scripts | Exactly one documented deploy entry point |
| P1.2 | Configure transactional email (Resend) | A real reset email arrives in a real inbox and the link resets a real password |
| P1.3 | Add a change-password endpoint | Owner can rotate their own password from the dashboard |
| P1.4 | Confirm and document evidence-media durability | Storage location, retention, and restore drill documented and tested |
| P1.5 | Verify monitoring fires | A deliberately induced error appears in the error tracker within minutes |
| P1.6 | Reconcile the docs to reality | `roadmap.md` test counts and feature states corrected; `docs/adr` vs `docs/adrs` resolved; empty files removed or filled |
| P1.7 | Root-cause the interference-shaped test failures | Full suite green with zero unexplained failures in a single run |
| P1.8 | Re-capture the product screenshots: one genuinely distinct view per tab, in dark theme, from a device populated via `scripts/device_simulator.py` | Four captures, each visibly different, none of them a light UI dropped on a dark page |
| P1.9 | Add an automated distinctness check for the showcase assets | A test fails if any two showcase images are visually identical, so D3 cannot recur |
| P1.10 | Bring the app pages into the brand and truth pass | Login/signup/dashboard use the brand accent, no unqualified tamper-evident copy, no sub-11px chrome text |
| P1.11 | Fix the CSP so analytics can record | Cloudflare Insights loads with no CSP violation on any page |

**Exit criterion for the phase:** a stranger can read `docs/`, find one deploy procedure, and
reproduce a working deployment.

### P2 — Turn the channels on (with proof, one at a time)

| # | Task | Exit criterion |
|---|---|---|
| P2.1 | Paystack live, in test mode first | One real ₦ transaction moves a real account to Guardian; webhook verified |
| P2.2 | WhatsApp channel provisioned | Real Meta handshake; a remote command sent from a real phone and executed on a real device |
| P2.3 | USSD channel | Telco agreement in place; one real session executes a command |
| P2.4 | Marketing claims match channel state | Website/app claim remote control only while it is genuinely on |

**Rule:** a channel is enabled in the product only in the same change that proves it works.

### P3 — G1 real-world validation *(ADR-0006 gate — blocks Play)*

Per `docs/REAL_WORLD_VALIDATION_PLAN.md`: real users, real devices across OEMs, real
conditions, defined duration.

| # | Task | Exit criterion |
|---|---|---|
| P3.1 | Recruit testers across the OEM spread | ≥12 active testers, 14 continuous days (Play's own requirement) |
| P3.2 | Field trial on the `sideload` flavor | Zero critical bugs; lock/wipe/track verified on real hardware |
| P3.3 | Documented user approval | Owners sign off; failures written up, not smoothed over |

### P4 — Play Store submission *(only after P3)*

Signed AAB built by CI, listing copy matching shipped behaviour, `versionCode` bumped,
production access requested. **No submission before P3 closes.**

### P5 — Post-launch

Crash reporting with live data, analytics on command-success rate, capacity work, iOS build
on a Mac. Deliberately unspecified until P3 produces real-world data.

---

## 5. Immediate next actions

1. **P0.2** — owner logs in (see §7, OD-1).
2. **P0.3** — move the static dashboard to Cloudflare Pages.
3. **P0.4** — replace the dead `deploy.yml` with a pipeline that actually ships.
4. **P0.5 / P0.6** — delete Neon and the duplicate Postgres service.
5. **P1.2 / P1.3** — email + change-password, which together close the account-recovery hole.

---

## 6. Documentation consolidation

**Superseded by this document** (keep for history, add a pointer at the top, do not cite):
`docs/DEPLOYMENT.md`, `docs/DEPLOYMENT_GUIDE.md`, `docs/DEPLOYMENT_INSTRUCTIONS.md`,
`docs/deployment.md`, `docs/NEON_POSTGRES_SETUP.md`, `docs/HOSTING_COMPARISON.md`,
`docs/PROJECT_STATUS.md`, `docs/readiness-review.md`.

**Merge or retire:** `docs/REAL_WORLD_READINESS.md`, `docs/PRODUCTION_READINESS_AUDIT.md`,
`docs/PROJECT_AUDIT.md` (three overlapping audits → §1 of this document);
`docs/ROADMAP` content → §4 of this document.

**Resolve:** `docs/adr/` vs `docs/adrs/` — keep `docs/adr/` as canonical, migrate the stray
`ADR-0001-database-choice.md`, delete the duplicate directory.

**Fill or delete** (currently zero bytes): `docs/adr/0002-backend-single-source-of-truth.md`,
`docs/adr/0003-api-first-architecture.md`, `docs/adr/0004-event-driven-notifications.md`,
`docs/api.md`, `docs/hardware.md`, `docs/backend-architecture.md`.

**Keep as-is:** `docs/adr/0006-play-submission-gated-on-real-world-validation.md`,
`docs/REAL_WORLD_VALIDATION_PLAN.md`, `docs/PRIVACY_POLICY.md`, `docs/SECURE_AUTH_ARCHITECTURE.md`,
`docs/DESIGN_TOKENS.md`.

---

## 7. Open decisions

| ID | Decision | Owner | Blocks |
|---|---|---|---|
| OD-1 | Account recovery: delete the empty account and re-register, set a password directly, or provision email first | Owner | P0.2 |
| OD-2 | Confirm Cloudflare Pages as the home for the static dashboard | Owner | P0.3 |
| OD-3 | ~~Evidence media: Railway volume vs object storage~~ **Resolved 2026-09-22: object storage (Cloudflare R2)** — implemented in stage S0. A4's presigned-URL goal is NOT yet implemented: bytes flow through the API server-side (acceptable; revisit when evidence volume grows) | — | P1.4 |
| OD-4 | Whether the local compose stack is retired entirely or kept as a dev environment | Owner | P1.1 |
| OD-5 | Landing screenshot strategy: re-capture properly (P1.8) vs. reduce to the two genuinely distinct views and stop implying four features | Owner | P1.8 |

---

## 8. Change log

| Date | Change |
|---|---|
| 2026-09-20 | Created. §1 verified by direct inspection of Railway, the tunnel host, the production database, and public HTTP responses. |
| 2026-09-20 | Visual audit against the live site (Playwright, desktop + mobile). Added D3, D4, D8, D9, D13, D14, D16; renumbered defects into severity order; added rule 6, P1.8–P1.11, and OD-5. The audit found no horizontal overflow, no broken images, and no navigation failure on any page — the defects above are content and consistency defects, not layout collapse. |
| 2026-09-20 | Closed the gap in D23's guard. `legibility.test.ts` scans source and provably missed an icon sized by class rather than by prop — I planted a 10px `w-2.5 h-2.5` icon and it passed. `e2e/design-system.spec.ts` now measures the rendered DOM instead, deciding icon-vs-illustration by viewBox (lucide draws everything in a 24×24 box, so anything else is an illustration and exempt). Verified both ways: with the planted icon the static guard passed and the rendered guard failed with `10x10 class="lucide lucide-mail w-2.5 h-2.5"`; with it removed, 9/9 pass. Runs against the static export in a new `design-system` CI job. The dashboard case requires a session and **skips visibly** rather than passing silently when none is configured. |
| 2026-09-20 | **D25 filed and resolved: prettier adopted (D26 opened as a side effect).** Config (`dashboard/prettier.config.js`), ignore file, `format`/`format:check` scripts, `make dashboard-format`, a blocking CI step, and a check-only pre-commit hook. **149 files formatted** — printWidth 100 and trailingComma `all`, both chosen from measured churn rather than default (80 would have cost 3,600 more changed lines for no readability gain). Markdown excluded on purpose: 132 docs files of hand-aligned prose. Equivalence proved rather than asserted — the pre-format tree was built from a git worktree at HEAD and every one of the 11 exported pages was rendered from **both** builds and compared element by element (page text, and per leaf element its tag, font size, colour, weight, plus scroll dimensions): all matched, the only deltas being sub-pixel animation phase, which a **control run comparing the post-format build against itself reproduced identically**. `fc96960` is recorded in `.git-blame-ignore-revs`, verified by showing blame resolve to `aec77c3c` for a line fc96960 rewrote. The formatter immediately earned its place: it could not read `.storybook/preview.ts` — JSX in a `.ts` file, which was invisible because tsconfig never compiles `.storybook` (renamed to `.tsx`), and running Storybook's build to check that rename failed for an unrelated pre-existing reason, recorded as **D26**. |
| 2026-09-20 | Added the first tests for `app/dashboard/page.tsx` — the app's main surface had **zero** coverage, which is why the menu/sidebar fix in the previous commit could only be argued, not demonstrated. `DashboardPage.test.tsx` pins the hydration gate (no interactive chrome before the store rehydrates) and the desktop menu/sidebar invariant, including the case the effect exists for: `sidebarOpen` flipping from the layout. Verified the guard has teeth — neutralising the effect fails **exactly** the one test it should and no others. 216 → **222 tests**. The file states plainly that it cannot distinguish a stale dependency array from a correct one (the reachable behaviour is identical), so D24's lint gate is what enforces the array, not this test. |
| 2026-09-20 | **D24 filed and resolved.** Dashboard lint was unenforced: CI ran `tsc` and `test:ci` but no eslint, and `next lint` reports warnings without failing, which is how a real `exhaustive-deps` warning survived — the effect closing the desktop menu when the sidebar opens read `desktopMenuOpen` without depending on it. Fixed the dependency, removed a dead `{sidebarOpen && desktopMenuOpen && null}` that could never render anything, and added a blocking `npm run lint -- --max-warnings=0` step to `test-dashboard`. Proved the gate is real by planting an equivalent violation: plain `next lint` exited **0**, strict exited **1**; `npm run lint` is now `✔ No ESLint warnings or errors`. Also repaired the malformed attribute joins (`onClick={…}           className=`) introduced by an earlier codemod in `37e295b0` — **not** from this session's edits; repo has no prettier, so nothing else was catching them. I first reported **five** and said "0 remaining": that count came from a pattern that required a single `}` before the whitespace, so it structurally could not match the `}}` cases — the same blind spot as the icon grep. The true count was **seven** (five single-brace in `page.tsx`/`PwaInstallPrompt.tsx`/`OnboardingFlow.tsx`, plus two `}}` cases in `page.tsx`). Playwright output is now gitignored, verified by running the suite and confirming `git status` stays clean. |
| 2026-09-20 | Sidebar and iconography pass. **D21/D22/D23 resolved.** The collapsed sidebar is a labelled icon rail; the duplicated device count is down to one statement plus the unique archived figure; icon sizes come from `ICON_SIZES` in `tokens.ts` and the 14 hand-redrawn lucide icons are the real components. Three more guards added to `legibility.test.ts` (icon size on scale, no stroke override / single icon library, no status colour as a focus indicator), each verified to fail on a deliberate violation. Live DOM scan: **`/dashboard` now renders 0 off-scale icons**; the three that remain site-wide are illustrations with their own viewBoxes. Also fixed a dead class (`bg-mag-text-mag-text-muted`) that rendered no background at all. |
| 2026-09-20 | D20 investigated and **retracted as my own harness error** (empty Bearer token), not a server defect. The authenticated dashboard was then measured successfully: with the sidebar open — the owner's actual view — **36 text nodes, 11px floor, 0 contrast failures, 0 overflow**, confirming D16's fix on the surface that matters. That same measurement opened **D21** (a new account's default view is 7 text nodes and an empty 48×40 rail) and **D22** (device count stated four ways). |
| 2026-09-20 | Legibility pass. **D16 resolved** — the live build's text floor is now 11px, verified by measuring every text node on the running site (the two remaining `7px` values are SVG viewBox units that scale with their graphic). **D17/D18/D19 fixed**: no foreground is translucent, `reset-password` is dark-themed and now covered by the theme test, and primary controls use the brand accent. Added `legibility.test.ts` as a source-scanning guard for all three patterns, and confirmed it fails on a deliberate violation rather than passing vacuously. Measured clean on the live build: `/login`, `/signup`, `/forgot-password`, `/reset-password` — 0 sub-11px, 0 contrast failures. **D9 partially fixed** (CTA is on-brand; the decorative teal/cyan glows and the `text-[8px]` DEMO badge remain). D20 opened, unresolved. |
| 2026-09-22 | **Stage S0 executed: evidence durability (A2, OD-3 resolved to object storage).** `server/r2_storage.py` adds a Cloudflare R2 backend behind `media_store.py`, which keeps its exact function signatures — no consumer changed (upload route, evidence PDF, dashboard read/delete, device cascade, retention all untouched). The DB's `file_path` stays backend-agnostic, so switching backends rewrites zero rows; missing-R2-object reads fall back to disk (bucket-restored-before-DB case). **Fail-closed is the law**: with any of the four `MT_R2_*` vars missing, the backend is OFF (22 tests lock this, including a parametrized one-var-missing sweep); a device upload against a broken storage backend returns **503 with an operator-actionable detail — never a silent disk fallback and never a 2xx**, because evidence lost to a swallowed error is evidence that never existed. Ingestion order pinned by test: size caps and magic bytes reject BEFORE any backend call. `boto3==1.43.99` pinned (botocore drags the HTTP stack). Suites: new `test_r2_storage.py` 22/22, `test_media_store.py` 18/18; full backend run 693 passed / 14 failed — **all 14 also fail on a pristine HEAD worktree (16 fail there), so zero regressions introduced**; the residual set is P1.7's interference-shaped failures, still open. flake8 0, black clean. **Remaining operator step:** set the four `MT_R2_*` vars on Railway (then P1.4's restore drill completes verification; §1.4 updated). |
| 2026-09-22 | **P1.3 executed: change-password endpoint (D6).** `POST /api/auth/change-password`: current password re-verified (step-up, shared 10/min bucket), new password must pass the exact registration/reset strength validators, same-as-current refused, response carries fresh tokens so the owner's session survives rotation; the Settings modal gains a Password card that client-validates (match/length/difference) before calling the API and stores the rotated tokens. **Known limit, recorded deliberately:** other outstanding sessions are NOT revoked — this deployment still carries 90-day JWTs with no per-user session identity to watermark; full revocation is deferred to S3's cookie-session redesign (A4), which is the honest sequence, not an oversight. Tests: 10 backend (rotation, step-up, strength, boundary, rate limit, session persistence) + 6 dashboard; full suite 704 passed / 13 failed — **all 13 are the pre-existing P1.7 interference set** (proven: the 6 `user_security` failures occur in a `test_auth_flow_integration + test_user_security` run without this file present; mechanism identified — collection-time module eviction re-points `sys.modules` mid-suite). `test_change_password.py` **joins the running module generation** instead of minting a new one, which is the template for closing the remaining P1.7 failures. |
| 2026-09-22 | **Stage S1 executed: one deploy path (A1, D2 closed in code).** `deploy.yml` replaced: the old workflow silently skipped on a missing secret (D2's exact failure mode) and raced CI. The new one triggers on `workflow_run` (ships only after CI passes), fails **loudly** with per-secret fix instructions when `CLOUDFLARE_*`/`RAILWAY_*` are unset, deploys the dashboard to Cloudflare Pages (static export, `wrangler pages deploy`) and the API to Railway (`railway up`), and smoke-tests the deployed artifacts — API health must report `database:true`, both hosts must serve, and chunk-hash mismatch between the two hosts fails the workflow. **Six deploy scripts + `rollback.sh` deleted** (A1's list); Makefile `deploy`/`deploy-rolling` targets removed with a one-path comment; six deployment docs banner-marked SUPERSEDED. Fixed en passant: the Makefile defined `dashboard-format` **twice** and the eslint variant won (contradicting D25's prettier contract) — duplicate removed. Compose re-labelled as local-dev-only. **Remaining operator steps (P0.3/P0.4 exit):** set the five secrets listed in deploy.yml's header, run the pipeline once, stop the workstation containers. §1.4 marks this UNVERIFIED until the first real deploy. |
