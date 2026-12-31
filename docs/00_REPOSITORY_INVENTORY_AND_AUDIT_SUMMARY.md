# Complete Repository Inventory & Final Accuracy Audit

**Project Name:** Smart College Entry & Exit Management System (`Smart College Entry & Exit Portal`)  
**Workspace Path:** `c:\Users\Harika\OneDrive\Documents\major_project\smart_campus_entry_exit`  
**Git Commit Inspected:** `3fa9b5d` (`2026-12-18`, branch `HEAD`, clean working tree prior to creating `docs/`)  
**Audit Mode:** Strictly read-only inspection of source files. Existing application code, tests, databases, uploads, and git history were not altered.

---

## Status Labels Used Across Documentation

- **IMPLEMENTED AND VERIFIED:** Source code directly confirms the complete behavior.
- **PARTIALLY IMPLEMENTED:** Core code exists, but part of the workflow or UI/validation is incomplete.
- **CONFIGURED:** Environment/deployment settings exist, while live cloud execution is not established offline.
- **DOCUMENTED ONLY:** Mentioned in documentation (`README.md`, comments) without matching runtime enforcement.
- **NOT FOUND:** No implementation exists in the repository.
- **NOT VERIFIED:** Cannot be proven from static inspection without live servers, cloud credentials, or executing tests.

---

## A. Complete Repository Inventory

### 1. Directories Overview

| Directory | Purpose | Tracked by Git? |
| :--- | :--- | :--- |
| `.` (Repository Root) | Entry script (`run.py`), dependency manifest (`requirements.txt`), README, `.env.example`, `.gitignore`, standalone test helper | Yes |
| `app/` | Core FastAPI application package (config, database, ORM models, auth, services) | Yes |
| `app/routers/` | 7 FastAPI `APIRouter` modules grouped by role/domain | Yes |
| `app/templates/` | 8 Jinja2 HTML templates (master layout, auth pages, 5 role dashboards) | Yes |
| `app/static/css/` | 2 CSS stylesheets (`style.css`, `dashboard.css`) | Yes |
| `app/static/js/` | 3 browser JavaScript modules (`main.js`, `scanner.js`, `offline_sync.js`) | Yes |
| `app/static/uploads/` | Runtime-generated avatar (`avatars/`) and QR PNG (`qrcodes/`) directories | Ignored (`.gitignore`) |
| `private_uploads/docs/` | Local private supporting documents uploaded for out-passes | Ignored (`.gitignore`) |
| `tests/` | 7 Python test files + 2 Node.js test files | Yes |
| `backups/` | Local SQLite backup copy | Ignored (`.gitignore`) |
| `venv/` | Local Python `3.11.7` virtual environment (24 packages) | Ignored (`.gitignore`) |
| `.git/`, `__pycache__/`, `.pytest_cache/` | Git metadata, Python bytecode caches, Pytest node cache | Ignored / Git internal |
| Parent workspace artifacts (`../deployment_backups/`, `../*.zip`) | Pre-deployment snapshot & zip archives outside the Git repo root | Outside repo |

---

### 2. Root-Level, Configuration, Dependency, and Deployment Files

| File Path | Size / Lines | Module / Group | Purpose & Status |
| :--- | :--- | :--- | :--- |
| `run.py` | 561 B / 20 L | Entry Point / Server | Reads `APP_ENV`, `HOST`, `PORT`; prints banner (hiding demo password in production); launches `uvicorn.run("app.main:app", proxy_headers=True, forwarded_allow_ips="*")` |
| `requirements.txt` | 216 B / 13 L | Dependencies | Declares 13 runtime packages for local & Render/TiDB/R2 installs |
| `.env.example` | 1,917 B / 48 L | Configuration Template | Safe placeholder env vars for SQLite, TiDB, Render, Admin Bootstrap, and R2 (**Note:** omits `ALLOW_EPHEMERAL_LOCAL_STORAGE` added in commit `2e089b3`) |
| `.gitignore` | 279 B / 32 L | Git Config | Excludes `venv/`, `.env`, `*.db`, `backups/`, `private_uploads/`, `app/static/uploads/`, `*.pem`/`*.key` |
| `README.md` | 12,794 B / 189 L | Project Documentation | Architecture, Windows setup, Render Start/Build commands, TiDB TLS, R2/ephemeral local storage (**Note:** omits newer `tests/test_department_setup.py` and `tests/test_provisioning_and_gate_demo.py`) |
| `create_test_student.py` | 20,604 B / 406 L | Manual QA Helper | Standalone SQLite-only helper to seed `TEST_STUDENT_OFFLINE` + `AUTH-TEST-OFFLINE-001` safely |
| `campus_management.db` | 446,464 B (Binary) | Local SQLite DB | Binary SQLite DB file (not inspected/modified during audit) |
| `backups/campus_management_backup_20261212_105019.db` | 446,464 B (Binary) | Local DB Backup | Historical SQLite snapshot (not inspected/modified) |
| **Deployment files check:** `render.yaml`, `Procfile`, `Dockerfile` | N/A | Deployment | **NOT FOUND** — Render settings are configured in Render UI per `README.md` |

---

### 3. Backend Python Source Files (`app/` and `app/routers/`)

| File Path | Size / Lines | Module | Purpose |
| :--- | :--- | :--- | :--- |
| `app/main.py` | 3,190 B / 96 L | App Lifecycle | `lifespan` startup checks (`validate_storage_config`, DDL, dirs, avatars, seed/bootstrap), static mounts, router registration, `GET /` redirect |
| `app/config.py` | 8,798 B / 237 L | Configuration | Resolves directories (`UPLOAD_DIR`, `QR_CODE_DIR`, `AVATAR_DIR`), `DATABASE_URL`/TiDB URL + TLS SSL context, `APP_ENV`, `SESSION_COOKIE_SECURE`, `ENABLE_DEMO_SEED`, `DOCUMENT_STORAGE_BACKEND`, `ALLOW_EPHEMERAL_LOCAL_STORAGE`, `R2_*` (`SECRET_KEY` is defined at L221 but unused) |
| `app/database.py` | 946 B / 32 L | Database Engine | Builds SQLAlchemy `engine` (SQLite `check_same_thread=False` vs MySQL SSL + pooling), `SessionLocal`, `Base`, `get_db()` |
| `app/models.py` | 14,403 B / 331 L | Database Schema | 5 Enums + **13 SQLAlchemy ORM models** (`users` through `college_configs`) |
| `app/schemas.py` | 2,628 B / 101 L | Pydantic Schemas | Used for `OfflineSyncBatchRequest` & `OfflineSyncItem`; **11 other schema classes + `EmailStr` import are unused** |
| `app/auth.py` | 5,602 B / 175 L | Auth & Audit | `bcrypt` hashing/verification, DB sessions (`create_user_session`, `invalidate_user_session`), `get_current_user*`, `require_roles()`, `log_audit()`, `create_notification()` |
| `app/qr_service.py` | 1,544 B / 55 L | QR Service | Generates `STU-QR-<ROLL>-<HEX12>` tokens, disk PNGs (`QR_CODE_DIR`), and inline Base64 QR PNGs |
| `app/storage_service.py` | 10,179 B / 287 L | Document Storage | Validates storage config, saves/deletes private local or Cloudflare R2 (`boto3` S3v4) docs, streams R2 chunks safely |
| `app/timezone_utils.py` | 4,994 B / 131 L | Timezone Utilities | `Asia/Kolkata` (IST) parsing, naive-UTC conversion, and legacy naive-IST compatibility heuristic |
| `app/templates_env.py` | 2,092 B / 60 L | Template Engine | Configures `Jinja2Templates`, registers `format_datetime`, `format_auth_datetime`, `format_date`, wraps `TemplateResponse` |
| `app/create_avatars.py` | 1,454 B / 38 L | Startup Media | Uses Pillow to generate 3 demo initial avatars + `default.png` into `AVATAR_DIR` |
| `app/seed_data.py` | 19,329 B / 448 L | Seeding & Bootstrap | `ensure_default_configs()`, `ensure_default_departments()` (`CSE`/`IT`/`ECE`/`EEE`), `bootstrap_production_admin()`, dev `seed_database()` |
| `app/routers/auth_routes.py` | 7,704 B / 226 L | Auth Router | Login, logout (GET & POST), forgot-password audit logging, `/api/auth/me`, `/api/notifications*` |
| `app/routers/student_routes.py` | 18,282 B / 630 L | Student Router | Student dashboard (QR + timeline + closing reminder), create normal/emergency out-pass, cancel out-pass |
| `app/routers/incharge_routes.py` | 16,116 B / 412 L | Faculty Router | In-Charge dashboard, authorized private document download/stream, review, parent phone verification, headcount recording |
| `app/routers/hod_routes.py` | 9,467 B / 238 L | HOD Router | HOD/Backup HOD dashboard, approve (generate `GateAuthorization`) or reject out-pass |
| `app/routers/gate_routes.py` | 35,058 B / 835 L | Gate Router | Security dashboard, `/api/lookup` (QR/auth/roll/username), `/api/record-movement`, emergency exit, `/api/sync-cache`, `/api/sync-offline-records` |
| `app/routers/admin_routes.py` | 18,772 B / 465 L | Admin Router | Master dashboard, closing-time config, approver assignment, movement correction, user creation, user activation toggle |
| `app/routers/report_routes.py` | 8,195 B / 212 L | Reports Router | 4 CSV export endpoints (movements, outpasses, headcount, audit log) |

---

### 4. Frontend Templates, Stylesheets, and JavaScript Files

| File Path | Size / Lines | Group | Purpose |
| :--- | :--- | :--- | :--- |
| `app/templates/base.html` | 9,745 B / 210 L | Shared Layout | Header, clock, theme toggle, notifications dropdown, user menu, closing banner, role sidebar, toast container |
| `app/templates/login.html` | 10,421 B / 248 L | Authentication UI | Split-screen login, password visibility toggle, conditional `show_demo_quickfill` buttons |
| `app/templates/forgot_password.html` | 6,970 B / 142 L | Recovery UI | Password recovery request form (`POST /api/auth/forgot-password`) |
| `app/templates/student_dashboard.html` | 29,488 B / 729 L | Student UI | Digital ID Card, active `AUTH-...` QR banner, 4-step timeline, pending/history/movements, pass modals |
| `app/templates/incharge_dashboard.html` | 23,563 B / 614 L | Faculty UI | Emergency alerts, pending reviews, parent check modal, headcount modal, proof download links |
| `app/templates/hod_dashboard.html` | 13,594 B / 336 L | HOD UI | Backup HOD indicator, CSV export buttons, emergency & recommended sanction tables, decision modal |
| `app/templates/security_dashboard.html` | 11,397 B / 271 L | Security UI | Online/offline status bar, `html5-qrcode` camera box, `#manual-scan-input`, conditional demo pills, emergency modal |
| `app/templates/admin_dashboard.html` | 42,959 B / 1025 L | Admin UI | Stat cards, 6 tabs (users, movements, approvers, closing config, audit log, CSV reports), 3 modals |
| `app/static/css/style.css` | 34,693 B / 1,611 L | Stylesheet | Design tokens (`:root` light & `[data-theme="dark"]`), layout, cards, badges, timeline, ID card, modals, responsive rules |
| `app/static/css/dashboard.css` | 7,684 B / 379 L | Stylesheet | Login split-screen, gate console, `#reader` overlay, 3-way verification card, discrepancy alert box |
| `app/static/js/main.js` | 6,959 B / 228 L | Shared JS | Theme toggle, sidebar collapse, notifications fetch, dropdown closing, `showToast`, modals, live clock, `escapeHtml` |
| `app/static/js/scanner.js` | 17,188 B / 411 L | Gate Scanner JS | Camera (`Html5Qrcode`) & Enter lookup, XSS-safe not-found, dynamic card & button state machine, movement submit/queue |
| `app/static/js/offline_sync.js` | 15,442 B / 417 L | Offline Sync JS | `OfflineSyncManager`: online/offline events, cache sync, `localStorage` queue, local lookup, UTC normalization, batch sync |

---

### 5. Test Files & Runtime Assets

| File Path | Size / Lines | Runner / Type | Purpose |
| :--- | :--- | :--- | :--- |
| `tests/test_document_storage.py` | 23,732 B / 542 L | Standalone Python | Local & mocked R2 uploads, streaming cleanup, rollback, production startup guard & ephemeral opt-in |
| `tests/test_department_setup.py` | 9,036 B / 247 L | Standalone Python | Idempotent `CSE`/`IT`/`ECE`/`EEE` setup, preservation of existing records, admin dropdown HTML & RBAC |
| `tests/test_provisioning_and_gate_demo.py` | 9,003 B / 224 L | Standalone Python | Enforced student roll/dept validation, non-student provisioning, hiding production demo scanner pills |
| `tests/test_timezone_consistency.py` | 33,691 B / 892 L | Standalone Python | IST<->UTC conversion, validity boundaries, legacy IST display, malformed date rejection, tie-breaking |
| `tests/test_offline_sync_security.py` | 25,946 B / 698 L | Standalone Python | UTC cache `'Z'`, identity verification, emergency offline security, state transitions, conflict flagging |
| `tests/test_offline_sync.js` | 6,404 B / 171 L | Node.js (`v24.12.0`) | Queue preservation, offline/online sync button & badge lifecycle |
| `tests/test_offline_auth_security.js` | 18,278 B / 455 L | Node.js (`v24.12.0`) | `scanner.js` + `OfflineSyncManager` button matrix, pending offline UI, duplicate block, mixed batch cache pruning |
| `tests/test_ui_redesign.py` | 5,251 B / 120 L | Live Server Python (`urllib`) | Checks rendered login/dashboard routes against running `127.0.0.1:8000` demo server |
| `tests/test_workflows.py` | 29,135 B / 850 L | `pytest` + `httpx` + `node` | 27 end-to-end API workflow tests writing directly to configured `engine`/`SessionLocal` |
| `app/static/uploads/avatars/*.png` | 5 PNGs | Generated Static Media | `22A91A0501.png`, `22A91A0542.png`, `22A91A1208.png`, `default.png`, `TEST_STUDENT_OFFLINE.png` |
| `app/static/uploads/qrcodes/*.png` | 4 PNGs | Generated Static Media | `22A91A0501_qr.png`, `22A91A0542_qr.png`, `22A91A1208_qr.png`, `TEST_STUDENT_OFFLINE_qr.png` |
| `private_uploads/docs/*.pdf` | 3 PDFs (27,445 B each) | Local Upload Samples | Local private document files (contents not inspected) |

---

### 6. Duplicate, Unused, Deprecated, or Uninspected Items

- **Duplicate HTML Boilerplate (No App Breakage):** `login.html` and `forgot_password.html` duplicate the anti-FOUC `<script>`, Google Fonts `<link>`, CSS links, theme toggle button, and `#toast-container` from `base.html` because they do not extend `base.html`.
- **Duplicate `escapeHtml()`:** Defined in both `main.js:220` and `scanner.js:10`; on `security_dashboard.html`, `scanner.js` overrides `main.js`'s version.
- **Unused Code & Assets Identified:**
  - `app/config.py:221` (`SECRET_KEY`): defined in config and `.env.example`, unused by `auth.py` (which uses random DB-backed session tokens).
  - `app/schemas.py`: 11 Pydantic models (`LoginRequest`, `OutPassCreateRequest`, etc.) and `EmailStr` import are unused because routers parse `Form(...)` directly. (`email-validator` is not installed.)
  - `app/static/css/style.css`: `.grid-3` (L833) and `--bg-card-hover` (L26, L108) are never referenced.
  - `app/templates/forgot_password.html:106`: `.animate-spin` SVG class has no matching CSS rule or keyframes.
  - `app/static/js/offline_sync.js:242`: `localStorage["recent_offline_conflicts"]` is written but never read anywhere.
  - Unused router template-context keys: `departments`/`movements` (`incharge_routes.py:75,81`), `departments`/`rejected_history`/`total_outside` (`hod_routes.py:89,94,97`), `total_users`/`headcount_discrepancies`/`classes` (`admin_routes.py:67,72,74`).
- **Deprecated / Legacy Compatibility Kept Intentionally:**
  - `is_legacy_ist_authorization()` in `app/timezone_utils.py:56-109` preserves display of historical pre-fix HOD authorizations stored as naive IST rather than UTC.
  - `compatible_template_response()` in `app/templates_env.py:45-60` supports both old and new Starlette `TemplateResponse` argument styles.
- **Not Inspected (Binary / Backups / Archives):**
  - Binary files (`campus_management.db`, `backups/*.db`, PNG images, 3 local PDFs), `venv/` library internals, and parent-directory zip/backup archives (`../smart_campus_entry_exit.zip`, `../Smart_College_Entry_Exit_Project.zip`, `../deployment_backups/`) were intentionally left uninspected/untouched.

---

## I. Final Accuracy Check

### 1. Features Confirmed in Source (`IMPLEMENTED AND VERIFIED`)
- Database-backed cookie authentication (`bcrypt` + `UserSession`) and role redirects for all 5 roles.
- Admin provisioning (with strict `STUDENT` roll + department requirement), user active toggle, closing-time config, approver assignment, manual status correction + audit log.
- Idempotent bootstrap of `CSE`, `IT`, `ECE`, `EEE` departments (`ensure_default_departments`) and non-demo production admin bootstrap (`bootstrap_production_admin`).
- Permanent Student QR (`STU-QR-...`) & Base64 runtime ID rendering + single-use Out-Pass QR (`AUTH-...`).
- Two-tier Normal approval (`PENDING -> RECOMMENDED -> APPROVED`) and fast-track Emergency out-pass (`EMG-...`), parent verification logging, class headcount discrepancy detection, and 4 CSV exports.
- Online & offline Gate Console lookup (`AUTH-...`, `STU-QR-...`, roll number, username), mandatory 3-way identity check, state-transition enforcement (`ENTRY`, `EXIT`, `RE_ENTRY`), emergency exits, offline caching (`sync-cache`), duplicate offline exit blocking, and mixed-batch sync conflict flagging.
- Private document upload validation (<= 5 MB, extension + magic bytes), R2 streaming (`boto3`), opted-in production ephemeral local storage (`ALLOW_EPHEMERAL_LOCAL_STORAGE=true`), and `Asia/Kolkata` IST <-> naive UTC conversion.

### 2. Features Incomplete (`PARTIALLY IMPLEMENTED`)
- **Out-Pass Status Coverage in Student UI:** Backend defines `OutPassStatus.FORWARDED_TO_HOD` and `CANCELLED`/`EXPIRED`; `student_dashboard.html` timeline/badges do not render distinct states for `FORWARDED_TO_HOD` or Step-2 rejection icons when `incharge_acted_at` is null.
- **Admin Dashboard Polish:** `admin_dashboard.html` shows `↑ EXIT` for `RE_ENTRY` movements (L307–311); approver modal retains stale dropdown selections if a slot is empty (L904–907) and allows picking `FACULTY` in `HOD` selects; `class_id` & `year_of_study` are not editable in `#modal-add-user`.
- **HOD CSV Export Scoping:** `hod_dashboard.html:22-25` links to `/reports/movements/csv` and `/reports/outpasses/csv` without `?dept_id=`, exporting all departments instead of the HOD's department.
- **Offline Emergency Supervisor Note:** `security_dashboard.html:228-244` omits `supervisor_note` when queuing offline emergency exits.
- **Password Recovery & Notifications:** `/api/auth/forgot-password` only logs an `AuditLog` (no email/reset token flow); notification bell unread badge does not load until clicked.
- **Dark Mode in `scanner.js`:** `renderStudentCard()` hardcodes light background/text hex colors.
- **Runtime Department/Class Creation & Profile Editing:** `NOT FOUND` in UI/routes.

### 3. Configured But Not Verified (`CONFIGURED` / `NOT VERIFIED`)
- TiDB Cloud MySQL SSL connectivity (`mysql+pymysql://`, `CERT_REQUIRED`) — `PyMySQL`, `cryptography`, `certifi` are in `requirements.txt` and global Python, **not** installed in local `venv`, and not tested against live TiDB here.
- Cloudflare R2 upload/download (`boto3` not installed locally; tested only with `FakeS3Client`).
- Live Render Free deployment, `$PORT` proxy headers, cold starts, and `ALLOW_EPHEMERAL_LOCAL_STORAGE=true` file persistence behavior.
- Physical webcam (`html5-qrcode@2.3.8`) and hardware USB 2D scanner operation in a real browser.
- All 9 test suites were **NOT executed** during this read-only audit turn.

### 4. Libraries Actually Used vs. Declared / Missing in Local `venv`
- **Used & Installed in `venv`:** `fastapi (0.146.0)`, `uvicorn (0.54.0)`, `sqlalchemy (2.1.5)`, `jinja2 (3.1.6)`, `pydantic (2.14.1)`, `python-multipart (0.0.32)`, `bcrypt (5.0.0)`, `qrcode (8.2)`, `pillow (13.0.0)`, plus transitive deps (`starlette`, `pydantic_core`, `anyio`, `h11`, `click`, `MarkupSafe`, etc.).
- **Declared in `requirements.txt` & Used in Code, Missing from `venv`:** `pymysql`, `cryptography`, `certifi` (in global Python, not `venv`), and `boto3` (in neither).
- **Declared Unused:** `SECRET_KEY` env var (unused in `auth.py`); 11 schema classes + `EmailStr` in `app/schemas.py` (`email-validator` is not installed).
- **Dev/Test-Only (Outside `requirements.txt`):** `Node.js v24.12.0` (`test_offline_*.js`), `pytest` & `httpx` (`test_workflows.py`, global Python only).

### 5. Questions Requiring Confirmation from the Project Team
1. Who authored which frontend/backend/testing/integration tasks (Git history shows only `harika-yallanti`)?
2. Which specific Render environment variables (`ALLOW_EPHEMERAL_LOCAL_STORAGE`, `DATABASE_URL`/`TIDB_*`) are currently active in the live Render service?
3. Has a live end-to-end test been run against TiDB Cloud with a physical webcam/2D scanner on Render HTTPS?
4. Do you intend to leave `test_workflows.py` requiring `pytest`+`httpx` outside `venv`, or run only the 7 standalone Python/Node suites in demos?
