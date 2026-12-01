# Technical documentation

## 1. Architecture

Modular monolith: **React (Vite, Tailwind, Recharts) → FastAPI REST API → SQLAlchemy → PostgreSQL** (SQLite for local dev).

```
backend/
  app/
    main.py            app wiring: middleware (rate limit, headers, logging), routers, error handler
    core/              config (env vars), security (JWT, bcrypt, password policy), guard (rate limit, lockout)
    db/session.py      engine, session, Base
    models/            access, master, inventory, quality, production, ops (distribution), docs
    schemas/           pydantic request/response models
    api/               routers: routes (auth, users, suppliers, materials, audit, dashboard), inventory_routes,
                       quality_routes, production_routes, distribution_routes, trace_routes,
                       documents_routes, reports_routes, system_routes (notifications, settings, password)
    services.py        shared stock logic: reservations, FEFO allocation, settings helper
  alembic/             migrations (0001 = full initial schema)
  seed.py              roles, permissions, departments, categories, admin user (+ optional demo data)
  tests_phase*.py      end-to-end API tests (see §8)
frontend/src/pages/    one page per module; api.js (fetch + auth + file download); auth.jsx (session, permissions)
scripts/               backup.sh, backup.ps1, restore.sh
docker-compose.yml     db (PostgreSQL 16) + backend + web (nginx serving the SPA and proxying /api)
```

## 2. Running

Local (SQLite): see README. Production-style: `docker compose up -d --build` after copying `.env.example` to `.env`
(see §9). Interactive API docs are at `/docs` in development (disabled when `ENVIRONMENT=production`).

### Environment variables (backend)
| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./pharma.db` | SQLAlchemy URL; PostgreSQL: `postgresql+psycopg2://user:pass@host:5432/pharma` |
| `SECRET_KEY` | dev value | JWT signing key. **Startup is refused in production if it is the default or < 32 chars** |
| `ENVIRONMENT` | `development` | `production` enables HSTS, hides `/docs`, enforces the key check |
| `AUTO_CREATE_TABLES` | `true` | dev convenience; set `false` in production and use Alembic |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | 480 | JWT lifetime |
| `CORS_ORIGINS` | `http://localhost:5173` | comma-separated allowed origins |
| `UPLOAD_DIR`, `MAX_UPLOAD_MB` | `./uploads`, 10 | document storage and size cap |
| `RATE_LIMIT_PER_MIN`, `LOGIN_RATE_PER_MIN` | 600, 20 | per-client-IP limits |
| `LOCKOUT_ATTEMPTS`, `LOCKOUT_MINUTES` | 5, 15 | failed-login lockout per e-mail |
| `TRUST_PROXY` | `false` | use `X-Forwarded-For` for the client IP (only behind your own proxy) |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `SEED_SAMPLE_DATA` | see seed.py | read by `seed.py` |

## 3. Database and migrations

* Schema is defined by the SQLAlchemy models; Alembic revision `0001` creates everything.
  Upgrade: `alembic upgrade head`. After changing a model: `alembic revision --autogenerate -m "describe change"`, review the
  generated file, then upgrade. `alembic check` reports drift between models and database.
* The migration was verified on SQLite (upgrade, drift check, full test suites, downgrade). **It has not been run against
  PostgreSQL in this environment** (no PostgreSQL/Docker available) – run it on a scratch database first.
* Quantities are `Numeric(14,3)` returned as floats; money is `Numeric(14,2)`.
* Stock is tracked **per batch** (`material_batches.quantity`) with an append-only ledger (`inventory_transactions`).
  There is no separate balance table, so balances cannot drift from the batches.

## 4. Authentication and authorization

* Login (`POST /api/auth/login`, form fields `username`=e-mail, `password`) returns a JWT (HS256). Passwords are bcrypt-hashed.
* **Password policy:** 8–128 characters with at least one letter and one digit (create, reset, change).
* **RBAC:** permissions are `resource:action` strings attached to roles; each endpoint declares `Depends(require("x:y"))`.
  `is_superuser` accounts bypass permission checks (and the segregation-of-duties rules – use sparingly).
  Default matrix: `seed.py` (`ROLES`, `DOC_EXTRA`); day-to-day changes are made in **Employees → Roles & permissions**.
* **Role editor** (`/api/roles/detail`, `POST /api/roles`, `PUT /api/roles/{id}/permissions`, permission `role:write`) lets an
  administrator change what each role may do; changes apply immediately to existing sessions and are audited. The two
  administrator roles are locked (always every permission).
* **Privilege-escalation guards** (`api/deps.py::assert_can_grant`, `api/routes.py::_roles_for`): a non-superuser can only grant
  permissions they hold themselves, cannot assign the administrator roles, cannot change their own roles or edit a role they hold,
  cannot edit a super-administrator account, and nobody can deactivate themselves or the last active super administrator.
  Deactivation takes effect on the very next request (the token is re-checked against the user record every call).
* **Account recovery:** `PATCH /api/users/{id}` with a password resets it (and clears any lockout, audited as `password_reset`
  without storing the value); `POST /api/users/{id}/unlock` clears a lockout. The user list reports `locked`.
* **Seeding and customised roles:** `seed.py` only creates missing roles with defaults; for existing roles it adds the defaults of
  *newly introduced* permissions only, so edits made in the role editor survive re-seeding and container restarts.
* The frontend hides navigation the user lacks permission for, but **the API is the enforcement point**.
* Department-level restriction is modelled only as the *owning department* of a document and each user's department; there is
  no automatic filtering of records by department. Restricted documents are gated by the `docs:restricted` permission.

## 5. Business workflows (state machines)

| Object | States / rules |
|---|---|
| Purchase order | draft → pending_approval → approved/rejected → partially_received → received; cancel from draft/pending/approved. Creator cannot approve (non-superusers). |
| Goods receipt | only against approved/partially-received POs; blocks over-receipt, past expiry, location from another warehouse; creates batches in **quarantine** |
| Batch | quarantine → released / rejected. Released only through an approved QC inspection (superuser override exists). Expired batches cannot be released |
| Inspection | pending → tested (all parameters recorded; out-of-spec detected automatically) → approved/rejected. Inspector cannot decide their own inspection; failing inspections cannot be approved; rejection needs remarks |
| Deviation / CAPA | open → investigating → closed (needs root cause; major/critical need ≥1 CAPA; all CAPAs verified). CAPA open → done → verified (owner cannot verify own) |
| Formulation (BOM) | draft → approved (by a different person) → obsolete when a newer version is approved |
| Manufacturing order | planned → authorized (different person; reserves materials FEFO, blocked on shortage) → in_progress → completed; cancel from planned/authorized. Stages must run in order; completion consumes materials and creates a **quarantined** finished batch |
| Dispatch order | allocated (FEFO reservation of released, unexpired finished stock; optional minimum shelf life) → dispatched (stock deducted) → delivered; cancel only while allocated |
| Transfer | whole batch (blocked while any quantity is reserved), or a partial quantity up to the *free* (unreserved) stock: the moved part becomes a **child batch** (`parent_batch_id`, number `<root>-S<n>`, same material/supplier/dates/status) and both ledger sides are written; blocked while the batch has an open QC inspection |
| Rework return | completed order, `quantity_reworked − rework_returned_qty` still outstanding → new **quarantined** batch (`<output batch>-R<n>`, `parent_batch_id` = output batch, same expiry); must pass QC before release |
| Document version | draft → in_review → approved/rejected; a new approval supersedes the previous one; uploader cannot approve; one open version at a time |

**Reservations:** `services.reserved_by_batch` = quantities held by authorized/in-progress manufacturing orders plus allocated
dispatches. Available = released, unexpired quantity − reserved. Adjustments cannot go below the reserved amount.

## 5f. Product recalls
* **Model:** `recalls` (draft → pending_approval → in_progress → closed; also rejected / cancelled) with `recall_batches` (the batches caught, role *source* lot or *affected* product, disposition of stock held),
  `recall_customers` (notification state per customer), `recall_shipments` (shipped / returned / destroyed / unrecoverable per customer × batch) and an append-only `recall_events` timeline. Migration **0008**;
  permissions `recall:read|write|approve` (QA manager: all; distribution manager: read + write; read for warehouse, production, QC and management roles; administrators: all).
* **Scope:** `GET /api/recalls/impact?batch_id=` (read-only preview) uses the same lot-family / downstream logic as Traceability: for a raw-material lot, the whole lot family plus every finished batch made
  from it; shipments are the *dispatched / delivered* dispatch items of those finished batches, aggregated per customer × batch. The scope is a snapshot (refreshable only while a draft). A batch cannot be in two
  open (pending / in-progress) recalls.
* **Approval** is an approval-workflow type (`recall`, default step `recall:approve`; can be multi-step and signed, §5d / §5e). **On final approval** every affected batch becomes status **`recalled`**
  (ledger `status_change`; previous status stored), and *allocated* (unshipped) dispatch orders containing them are cancelled. `recalled` is not releasable: FEFO / dispatch use released stock only, QC inspection and
  release need `quarantine`, the superuser override needs `quarantine`; labels print a RECALLED banner and the scan look-up reports it.
* **Customers:** notice letter per customer (PDF); *notify* records letter / phone / visit, or sends **e-mail only if SMTP is configured** - otherwise it refuses (409) and does not mark the customer notified; *acknowledge*
  needs a prior notification; *response* takes cumulative returned / destroyed / unrecoverable totals (sum ≤ shipped, returned cannot go down, unrecoverable needs a note). **Returned units are received into the original
  batch** (still `recalled`) with a ledger `receipt` naming the recall and customer; stock that arrives after a disposition resets that batch to *pending*.
* **Our stock:** disposition per batch - *destroy* (ledger adjustment to zero, reason required), *hold*, *requalify* (→ `quarantine` for a QC re-test; needs `recall:approve`; never straight to released).
* **Closure** (`recall:approve`, a different person from the one who raised it): blocked while customers are un-notified, quantities outstanding, stock without disposition, or (Class I/II) no authority notification
  is recorded; needs an effectiveness note; **e-signed** when the policy `esign_recalls` is on (or a password is sent). `GET …/report.pdf` produces the report (scope, effectiveness figures, batches, customers, authority,
  timeline, signatures). Notifications and the dashboard show recalls in progress, customers still to notify and units not yet accounted for.

## 5e. Electronic signatures
* **A signature** (`electronic_signatures`) = the signer **re-entering their password at that moment** (a logged-in session alone is not enough) + a **meaning** ("Approved for release",
  "Approved - <step>", "Read and understood"…) + the record + the time. The signer's printed name, employee code, designation and department are copied into the row so it stays
  readable if the user record changes. A wrong password is refused with 403, written to the audit trail in its **own transaction** (`sign_failed`) and counts towards the same
  **lockout** as sign-in (429 once locked).
* **Bound to the record:** `content_hash` is SHA-256 of a canonical rendering of the record's content at signing time (PO: supplier + items; requisition; plan; formulation; manufacturing order;
  QC inspection incl. all results; document version incl. the file's SHA-256) - never its status. **Append-only and chained:** `signature_hash = SHA-256(prev_hash | signed facts)`; there is no
  update/delete route, only `GET /api/signatures` (filters), `/record/{type}/{id}` and `/verify`. `verify` re-computes the chain (detects altered or removed rows) and re-hashes each signed
  record's current content (detects records changed after signing). On PostgreSQL a transaction-level advisory lock keeps the chain linear under concurrency; on SQLite (development only) two
  simultaneous signings could race.
* **Where signing applies:** (1) per **approval-workflow step** (`signature: true`; the approve/reject call must carry `password`; the approval action stores `signature_id`); (2) policy settings
  `esign_inspections`, `esign_documents`, `esign_training` (0/1, default 0, `setting:write`) for QC decisions, SOP version review and SOP acknowledgement. A password sent voluntarily is
  always honoured and signs. The signature is created in the same transaction as the action and is rolled back with it if the action is refused.
* **Not claimed:** this demonstrates the mechanism; it is not a validated Part 11 / Annex 11 implementation (no validation documentation, no password ageing, no MFA, not every action is signable).
  Migration **0007**; permission `signature:read` (QA manager, documentation officer, administrators).

## 5d. Approval workflows
* **Scope:** five record types go through the engine (`app/approvals.py`): `purchase_order`, `requisition`, `production_plan`, `formulation`, `manufacturing_order`.
  Their existing endpoints (`…/approve`, `…/reject`, `…/authorize`) are unchanged for clients; the permission dependency was replaced by the workflow's step rule.
  Not covered (own fixed rules): SOP/document review, QC release, deviations/CAPA, dispatch, stock adjustments.
* **Workflow = ordered steps** stored in `approval_workflows` (one row per type; no row = the built-in default, one step with the original permission, so a fresh or
  upgraded system behaves exactly as before). A step has: name, **approver** (a *permission* code **or** a *role*; superusers always qualify), `min_approvals` (1-5 different
  people), `scope` (`any` | `department` = same department as the record or `dept:all`) and, for purchase orders, `min_amount` (the step applies only from that order value;
  at least one step must have none). Max 6 steps. Edits need `workflow:write`, are validated and audited with old/new steps.
* **Rounds:** the first decision on a record opens an `approval_requests` row holding a **snapshot** of the applicable steps (thresholds applied) - later edits of the workflow
  never change a round in progress. Each decision is an append-only `approval_actions` row. A non-final approval audits `approve_step`; the final approval / rejection runs the
  record's own transition (status change, materials reserved for a manufacturing order, older formulation made obsolete…) in the same transaction.
* **Rules that cannot be configured away:** the creator never approves their own record (superusers excepted, as before); one person cannot approve two steps of one round
  (applies to superusers too); a rejection ends the round (only purchase orders and requisitions have a rejected state); cancelling a record closes its open round.
* **Read side:** `GET /api/approvals/inbox` (what *I* can decide now), `/api/approvals/progress?type=&ids=` (steps, who approved, `can_act`, `why_not`),
  `/api/approvals/history/{type}/{id}`, `GET|PUT /api/workflows[/{type}]`, `POST /api/workflows/{type}/reset`. The notification for pending approvals is now one
  inbox-based line per person. Migration **0006**; permissions `workflow:read|write` go to the administrator roles on `python seed.py`.

## 5c. Labels, scanning, pick verification
* **Code:** the QR code and the Code 128 barcode both encode the plain **batch number** (works with any scanner; labels stay valid if the server address changes).
  `GET /api/labels/batches?ids=1,2&layout=label|sheet&copies=n` (needs `inventory:read`) returns a PDF drawn with ReportLab (no extra dependency): 100×60 mm one per page,
  or A4 with 8 per page; max 200 labels per request. Every print is audited (`print` / `batch_label`).
* **The printed status is a snapshot.** The label shows the QC status and expiry as of printing (and says so); `GET /api/scan?code=` always returns the **current**
  status, `usable`, free quantity and warnings (quarantine, rejected, expired, near expiry, reserved, open inspection). It accepts the batch number (case / whitespace
  tolerant, as scanners send it) or a unique supplier batch number.
* **Pick verification:** `POST /api/distribution/dispatches/{id}/verify-scan {code}` (needs `dispatch:ship`) marks a dispatch line `verified_at/verified_by` when the scanned batch
  is one of the order's allocated batches; anything else is refused (409, naming the right batches) and audited as `scan_mismatch`. Setting `require_scan_on_dispatch`
  (0/1, default 0, `setting:write`) makes **Ship** refuse until every line is verified. Migration **0005** adds the two columns.
* **Verified:** generated labels were rendered and decoded with independent QR and Code 128 decoders (batch numbers incl. `-S1` splits, single pages and the A4 sheet).
* **Frontend:** the Scan page uses a USB/handheld scanner (keyboard input + Enter) or the camera: the browser's `BarcodeDetector` (QR + Code 128) where available, otherwise
  `jsQR` (QR only, lazy-loaded). Cameras need https or localhost.

## 5a. Lot lineage, splitting, rework return, trends, filters
* **Lineage:** `material_batches.parent_batch_id` links a batch to the one it was split from (partial transfer) or returned from rework. `services.batch_root` /
  `batch_family` walk the tree. Traceability uses the **root** for origin (receipt or manufacturing order) and the whole **family** for recall: tracing any batch of a
  raw-material lot finds every order that consumed any part of it and all finished batches (and their rework/split batches) downstream.
* **Ledger:** a split writes `transfer` entries `−q` on the parent and `+q` on the child, so the ledger total still equals the sum of batch quantities.
* **Migration 0004** adds `material_batches.parent_batch_id`, `manufacturing_orders.rework_returned_qty`, `stock_transfers.quantity/new_batch_id`.
* **Trends:** `GET /api/dashboard/trends?months=6` (1–24) groups completed orders, inspection decisions, deviations, shipments, PO value and ledger entries by
  month in Python (portable across SQLite/PostgreSQL); each section needs the matching read permission.
* **Filters:** `warehouse_id` on `/stock/summary`, `/stock/batches`, `/distribution/finished-stock|transfers|dispatches`; `department_id` on `/users`,
  `/documents`, `/requisitions`, `/production/plans`. A department filter only narrows – the department visibility rules still apply first.
* **Frontend:** pages are loaded with `React.lazy`; the charting library is only downloaded with the Dashboard page.

## 5b. Requisitions, plans, supplier performance, qualifications
* **Requisition:** `draft → pending_approval → approved | rejected → converted` (cancel from draft/pending/approved). Approval needs `pr:approve`,
  membership of the requesting department (or `dept:all`) and a different person than the requester. `convert` (needs `po:write`) creates a
  draft PO (`expected_date`, optional prices) and links it (`requisitions.po_id`).
* **Department rule:** requisitions and production plans are visible to the creator, the creator's department and holders of `dept:all`
  (superusers); Procurement additionally sees approved/converted requisitions. Enforced in the API, not just hidden in the UI.
* **Production plan:** `draft → approved → ordered` (cancel from draft/approved). `create-order` calls the same helper as the manufacturing
  order endpoint (`production_routes.new_order`) in one transaction. `delayed` and `overlaps_with` are computed at read time.
* **Supplier performance** is computed on read from POs, goods receipts and batch QC status (no stored score): on-time uses
  `purchase_orders.expected_date` vs the last receipt, fill rate uses `received_qty/quantity`, rejection uses released vs rejected batches.
  Missing data yields `null`, never 0 %. Weights 40/20/40, renormalised over the metrics that exist.
* **Supplier documents** and **qualifications** are append-only (no delete endpoint); qualification edits are audited with old/new values
  and clear verification. Uploads reuse the SHA-256 + magic-byte checks of controlled documents.
* **Regulatory records** are ordinary controlled documents with `authority`, `reference_no`, `valid_until` (categories `Regulatory`,
  `Inspection`).
* **Permissions added:** `pr:read|write|approve`, `dept:all`, `qual:read|write`. Run `python seed.py` after upgrading.
* **Migration:** `0003`. If a development database was created by `AUTO_CREATE_TABLES`, back it up, drop the empty new tables if present,
  then `alembic stamp 0002 && alembic upgrade head`.

## 6. Traceability

`GET /api/trace/batch/{id}` assembles, from the allocation (consumption) records: supplier/PO/GRN origin, manufacturing order and
stages, input batches and quantities (backward), manufacturing orders and finished batches that used a raw batch (forward),
dispatches/customers, QC history, deviations, ledger, transfers and the audit trail. The `recall` block lists affected finished
batches, customers reached, and quantity dispatched vs still in stock.

## 6b. E-mail alerts

* **Off by default.** Nothing is sent unless `EMAIL_ENABLED=true` and `SMTP_HOST` + `SMTP_FROM` are set (see the env tables in
  `.env.example`). Use `SMTP_STARTTLS=true` with port 587, or `SMTP_SSL=true` + `SMTP_STARTTLS=false` with port 465.
* **What is sent:** one plain-text digest per person per day (`EMAIL_DIGEST_HOUR`, server local time – set `TZ` in Docker),
  containing the same alerts as the Notifications page but only the ones that warrant a mail: warnings, critical items and
  approvals waiting on that person (not “N orders in progress”). People with nothing to act on get nothing. Each user can opt out
  under My account (stored in `user_preferences`; default on).
* **Safe operation:** administrators (permission `setting:write`) can **Preview recipients** (nothing is sent), **Send test to me**,
  and **Send digest now** (Account page → E-mail alerts – administration; API: `GET /api/email/preview`, `POST /api/email/test`,
  `POST /api/email/send-digest`, `GET /api/email/status`). Every attempt is stored in `email_logs` (recipient, subject, result,
  error text – never the SMTP password) and manual sends are audited.
* **Scheduler:** an in-process thread checks once a minute; it claims the day in `system_settings.last_digest_date` before sending,
  so a restart mid-run does not double-send. It catches up if the server was down at the digest hour (so the first start after
  enabling e-mail after the digest hour sends immediately). **Run one backend instance**; several would each send. For multi-instance
  deployments move scheduling to an external job or use a lock.
* One failing recipient never blocks the others; failures are logged and shown in the status table.
* Not implemented: per-event instant e-mails, HTML templates, WhatsApp/SMS, bounce handling, per-rule opt-in.

## 7. Security controls

Implemented: JWT auth; bcrypt; password policy; RBAC on every route; segregation-of-duties checks (§5); per-IP rate limiting;
per-account lockout (5 failures → 15 min, uniform response for unknown accounts); security headers (nosniff, frame deny,
no-referrer, no-store, API CSP, HSTS in production); upload hardening (extension allow-list, magic-byte check, size cap,
random stored filename, sanitized display name, SHA-256 recorded, always served as an attachment); spreadsheet formula-injection
neutralised in Excel exports; React escapes output; SQL via the ORM only; generic 500 responses with server-side logging;
production refuses a weak `SECRET_KEY`; audit trail of important actions with before/after values and no update/delete endpoint.

Known limitations (be honest with auditors):
* Rate-limit and lockout counters are **in memory** (single process). Behind several workers/replicas, move them to Redis or
  enforce at the proxy. The container runs one worker for this reason.
* JWTs are stateless: there is no server-side logout/revocation; they expire after `ACCESS_TOKEN_EXPIRE_MINUTES`.
  The token is kept in `localStorage`, so XSS would expose it – keep dependencies updated and consider httpOnly cookies.
* The audit table is not tamper-proof at database level (a DBA can edit it). For stronger guarantees add DB permissions
  (INSERT-only role), hash chaining or WORM storage.
* Uploaded files are not virus-scanned.
* Notifications are computed on demand; e-mail is a once-a-day digest (§6b). There is no SMS/WhatsApp, and no instant alerts.
* Electronic signatures exist for approval steps, QC release, SOP approval and SOP acknowledgement (§5e) but not for every action; no password expiry/history, no MFA, no signature-based record locking.
* Single currency; no general customer-returns / credit-note workflow (recall returns are handled in §5f); rework return is a manual quantity (no rework instructions or steps).

## 8. Tests

From `backend/` (after `python seed.py`): `python tests_phase3.py`, `tests_phase45.py`, `tests_phase67.py`, `tests_phase8.py`,
`tests_phase9.py` (admin/edit round: role editor, escalation guards, unlock/reset, master-data edits),
`tests_phase10.py` (e-mail alerts with a fake SMTP layer – nothing is really sent).
They drive the real FastAPI app with real users/roles (not only the admin) and check workflows, permission denials,
segregation of duties, uploads, exports, lockout, rate limiting and headers. They create records in the dev database.
There are no frontend automated tests; the UI was build-checked (`npm run build`) but not covered by browser tests.

### Continuous integration
`.github/workflows/ci.yml` runs on every push / pull request: (1) **backend-sqlite** (Python 3.12 and 3.13): applies the Alembic
migrations to an empty database, fails if the models have changes without a migration (`alembic check`), seeds, then runs all six
test suites; (2) **backend-postgres**: the same against a PostgreSQL 16 service container; (3) **frontend**: `npm ci` + production
build; (4) **docker-smoke**: builds the images, starts the whole compose stack, logs in through the nginx proxy, reads the dashboard
and runs `scripts/backup.sh`. The SQLite job was reproduced locally from an empty database (all six suites pass). **The PostgreSQL and
Docker jobs have never run yet** (no PostgreSQL/Docker on the development machine) – the first push to GitHub is their first
execution, so expect to fix small things there. Migrations: `0001` initial schema, `0002` e-mail alerts. Existing development
databases created by `create_all` pick up new *tables* automatically on start; for any other change run `alembic upgrade head`
(for a database that was never under Alembic, first `alembic stamp 0001`).

## 9. Deployment

1. `cp .env.example .env`; set `POSTGRES_PASSWORD`, `SECRET_KEY` (`python -c "import secrets;print(secrets.token_urlsafe(48))"`),
   `ADMIN_EMAIL`, `ADMIN_PASSWORD`. Keep `SEED_SAMPLE_DATA=false` for real use.
2. `docker compose up -d --build` → web UI on `http://localhost:8080` (change `WEB_PORT`). The backend container runs
   `alembic upgrade head`, `python seed.py`, then uvicorn.
3. Put a TLS-terminating reverse proxy (or cloud load balancer) in front of the `web` service; serve only HTTPS.
4. **Backups:** `scripts/backup.sh` (or `backup.ps1`) dumps PostgreSQL (`pg_dump -Fc`) and the uploads volume and prunes
   old copies (`KEEP_DAYS`, default 14). Schedule it (cron / Task Scheduler). `scripts/restore.sh` restores. Copy backups
   off the host and **test a restore** before relying on them.
5. Cloud hosting: any container platform works (the images are standard). Use a managed PostgreSQL if available and keep
   `uploads` on persistent storage.

**The Docker/compose files, nginx config, backup scripts and the PostgreSQL path were written but could not be executed here
(Docker and PostgreSQL are not installed on the development machine).** Treat the first deployment as a test.

## 10. Regulatory note

This software supports GMP-aware practices (traceability, audit trail, controlled documents, segregation of duties, quarantine/
release). It is **not validated** and makes no claim of GMP / 21 CFR Part 11 / EU Annex 11 compliance. Use in a regulated
environment requires requirements gathering, risk assessment, computerized-system validation (IQ/OQ/PQ), SOPs, electronic-signature
controls and regulatory review.
