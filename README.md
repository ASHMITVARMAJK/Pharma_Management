# Integrated Pharmaceutical Industry Management System

FastAPI + SQLAlchemy backend, React + Vite + Tailwind + Recharts frontend. Covers procurement, inventory, quality
(QC/QA), production, batch traceability and recall, warehouse/distribution, controlled documents/SOPs, reports
(Excel/PDF), notifications, audit trail, and role-based access.

* **User guide:** [docs/USER_GUIDE.md](docs/USER_GUIDE.md)
* **Technical documentation** (architecture, workflows, security, deployment, limitations): [docs/TECHNICAL.md](docs/TECHNICAL.md)

## Run locally (SQLite, no Docker needed)
Backend (http://localhost:8000, API docs at /docs):
```
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
.venv\Scripts\python seed.py
.venv\Scripts\uvicorn app.main:app --reload
```
Frontend (http://localhost:5173):
```
cd frontend
npm install
npm run dev
```
Default login: `admin@pharmaerp.com` / `Admin@123` – change it (My account). Re-run `python seed.py` after pulling changes
(it is idempotent and refreshes roles/permissions).

## Run with Docker (PostgreSQL)
```
copy .env.example .env      # then fill in POSTGRES_PASSWORD, SECRET_KEY, ADMIN_EMAIL, ADMIN_PASSWORD
docker compose up -d --build
```
Web UI at http://localhost:8080. Backups: `scripts/backup.sh` / `scripts/backup.ps1`; restore: `scripts/restore.sh`.
**The Docker/PostgreSQL path has not been executed in the development environment – test it before relying on it.**

## Tests
```
cd backend
.venv\Scripts\python tests_phase3.py ; .venv\Scripts\python tests_phase45.py
.venv\Scripts\python tests_phase67.py ; .venv\Scripts\python tests_phase8.py ; .venv\Scripts\python tests_phase9.py
.venv\Scripts\python tests_phase10.py ; .venv\Scripts\python tests_phase11.py ; .venv\Scripts\python tests_phase12.py ; .venv\Scripts\python tests_phase13.py ; .venv\Scripts\python tests_phase14.py ; .venv\Scripts\python tests_phase15.py ; .venv\Scripts\python tests_phase16.py
```
The same suites (plus migrations, a PostgreSQL run, the frontend build and a Docker smoke test) run automatically in GitHub
Actions (`.github/workflows/ci.yml`) once the project is pushed to GitHub – the PostgreSQL and Docker jobs have not run yet.
(The tests are API-level end-to-end checks with real users and roles; they write records into the dev database.)

## Status
All eight planned phases are implemented:
1. Foundation · 2. Authentication & master data · 3. Procurement & inventory · 4. Quality (QC/QA) ·
5. Production · 6. Traceability & recall · 7. Warehouse & distribution ·
8. Documents/SOPs, reports (Excel/PDF), notifications, hardening, migrations, Docker, backups, documentation.

Since then: **purchase requisitions** (department approval → PO), **supplier performance scoring and supplier documents**,
**production plans**, **department-level access and approvals**, **regulatory/inspection records**, **employee qualification records**,
an extended **dashboard** (PO summary, suppliers, warehouse stock, department summaries, month-by-month trend charts), **batch splitting** (partial transfers),
**rework returned to stock** (as a new quarantined batch, via QC), lot lineage in **traceability**, **department / warehouse filters** on the main lists, code-split frontend, **batch labels** (QR + Code 128, printable PDF), a **Scan** page (USB scanner or camera),
**pick verification** on dispatch orders (optional “scan before ship” policy), **configurable approval workflows** (multi-step, role / permission based, value thresholds,
several approvers per step) with a **My approvals** inbox, **electronic signatures** (password re-entry, signature manifestation, tamper-evident chain, verification), **product recall execution** (impact, approval, recall hold,
customer notices / acknowledgements / returns, disposition, authority notification, closure and report), admin & edit screens (employees, roles/permissions, master-data edits, in-process QC), optional daily
**e-mail alert digest** (off until SMTP is configured), and **GitHub Actions CI**. Known gaps against the original proposal are
listed in `docs/MANUAL_TEST_CHECKLIST.md`.

## Not a validated GMP system
This is a demonstrable application, not a validated computerized system. It makes no claim of GMP, 21 CFR Part 11 or
Annex 11 compliance; regulated use needs formal validation, electronic-signature controls and regulatory review
(see TECHNICAL.md §7 and §10 for the specific gaps).
