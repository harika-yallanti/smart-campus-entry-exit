# Smart College Entry & Exit Management System

Full-stack web application for digital student identity verification, multi-tier out-pass approvals, campus gate scanning, offline synchronization, and administrative movement auditing.

## Project Overview & Supported Roles

- **Student:** View Digital Student ID and permanent QR code, apply for normal or emergency out-passes (with optional supporting document upload), track approval timelines, view single-use out-pass authorization QR codes (`AUTH-...`), and receive campus closing-time reminders.
- **Faculty / Class In-Charge:** Review department out-pass requests, view private supporting documents, record parent call verifications, recommend or decline requests, and log classroom headcount discrepancy checks.
- **Head of Department (HOD & Backup HOD):** Fast-track emergency requests, sanction or reject recommended out-passes, and issue time-windowed single-use gate authorizations (`valid_from` starts 30 minutes before requested IST exit time).
- **Security Guard:** Scan permanent Student QR codes, Out-Pass Authorization QR codes, or roll numbers; complete mandatory 3-way identity verification; record `ENTRY`, `EXIT`, and `RE_ENTRY`; process emergency exits; and operate offline using cached directory/authorizations with queued synchronization and conflict detection.
- **Administrator:** Provision users, assign primary/backup department approvers, configure closing-time reminders, correct student campus status with mandatory reason and audit trail, and export CSV reports.

## Technology Stack

- **Backend:** Python 3.11+, FastAPI, Uvicorn, SQLAlchemy ORM, Pydantic
- **Database:** SQLite (local development default) or TiDB Cloud Starter / MySQL via `PyMySQL`, `cryptography`, and `certifi`
- **Document Storage:** Local filesystem (`private_uploads/docs`) in development; private Cloudflare R2 bucket via `boto3` (S3 Signature Version 4) in production
- **Frontend & Media:** Jinja2 templates, Vanilla CSS3, JavaScript, HTML5-QRCode, `qrcode`, Pillow, `bcrypt`

## Project Structure

```text
smart_campus_entry_exit/
|-- app/
|   |-- config.py              # Environment, database, TLS, storage, and server settings
|   |-- database.py            # SQLAlchemy engine, pooling/SSL kwargs, and session factory
|   |-- models.py              # ORM models and enums
|   |-- schemas.py             # Pydantic schemas
|   |-- auth.py                # Bcrypt hashing, DB session tokens, RBAC, audit logging
|   |-- qr_service.py          # Permanent Student QR and inline base64 QR generation
|   |-- create_avatars.py      # Startup avatar generation
|   |-- storage_service.py     # Local and private Cloudflare R2 document storage helpers
|   |-- seed_data.py           # Development demo seeding and production admin bootstrap
|   |-- templates_env.py       # Jinja2 configuration and IST formatting filters
|   |-- timezone_utils.py      # Asia/Kolkata (IST) <-> naive-UTC conversion helpers
|   |-- main.py                # FastAPI app, startup validation/lifespan, static mounts
|   |-- routers/
|   |   |-- auth_routes.py     # Login, logout, notifications, session endpoints
|   |   |-- student_routes.py  # Student portal, normal/emergency out-passes, uploads
|   |   |-- incharge_routes.py # In-Charge reviews, private document viewer, headcount
|   |   |-- hod_routes.py      # HOD sanctioning and gate authorization issuance
|   |   |-- gate_routes.py     # Gate lookup, online movement recording, offline sync
|   |   |-- admin_routes.py    # Admin console, user creation, status corrections
|   |   +-- report_routes.py   # Filtered CSV exports
|   |-- static/
|   |   |-- css/               # style.css, dashboard.css
|   |   +-- js/                # main.js, scanner.js, offline_sync.js
|   +-- templates/             # Jinja2 HTML templates
|-- tests/
|   |-- test_document_storage.py
|   |-- test_timezone_consistency.py
|   |-- test_offline_sync_security.py
|   |-- test_offline_sync.js
|   |-- test_offline_auth_security.js
|   |-- test_ui_redesign.py
|   +-- test_workflows.py
|-- .env.example
|-- .gitignore
|-- create_test_student.py
|-- requirements.txt
+-- run.py
```

## Local Windows Setup & Startup

1. Open PowerShell in the project folder:
   ```powershell
   cd c:\Users\Harika\OneDrive\Documents\major_project\smart_campus_entry_exit
   ```

2. Use the existing virtual environment (or create one with `python -m venv venv`) and install dependencies:
   ```powershell
   .\venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env` for reference when customizing environment variables (note that the application reads environment variables from the active process environment, such as PowerShell `$env:...` or Render dashboard settings):
   ```powershell
   Copy-Item .env.example .env
   ```

4. Start the local server:
   ```powershell
   .\venv\Scripts\python.exe run.py
   ```
   Open `http://127.0.0.1:8000` in your browser.

   In development (`APP_ENV=development`), `ENABLE_DEMO_SEED` defaults to `true`, so an empty database is automatically seeded with sample departments, classes, out-passes, and demonstration accounts, and `/login` shows Quick-Fill role buttons.

### Isolated Local Testing Storage

To run against a separate temporary database and upload directories without modifying `campus_management.db`:

```powershell
$iso = Join-Path $env:TEMP "smart_campus_isolated"
$env:DATABASE_URL = "sqlite:///$($iso -replace '\\','/')/test_browser.db"
$env:UPLOAD_DIR   = Join-Path $iso "docs"
$env:QR_CODE_DIR  = Join-Path $iso "qrcodes"
$env:AVATAR_DIR   = Join-Path $iso "avatars"
.\venv\Scripts\python.exe run.py
```

## Database Configuration

### Local Development (SQLite)

- When `DATABASE_URL` and `TIDB_*` variables are unset, `app/config.py` defaults to local SQLite at `campus_management.db` in the project root (`check_same_thread=False`).
- `DOCUMENT_STORAGE_BACKEND` defaults to `local`, storing uploaded supporting documents under `UPLOAD_DIR` (`private_uploads/docs`).

### Optional TiDB Cloud Starter / MySQL with Verified TLS

- Configure either `DATABASE_URL` or the individual `TIDB_*` variables:
  - `DATABASE_URL=mysql+pymysql://<user>:<password>@<host>:4000/<database>` (`mysql://` URLs are automatically normalized to `mysql+pymysql://`)
  - Or set `TIDB_HOST`, `TIDB_PORT` (default `4000`), `TIDB_USER`, `TIDB_PASSWORD`, and `TIDB_DATABASE`
- TLS verification is always enforced (`ssl.CERT_REQUIRED` and `check_hostname=True`). Insecure TLS query overrides (`ssl_verify_cert=false`, `ssl_verify_identity=false`, `ssl-mode=DISABLED`) are rejected.
- Optionally set `DB_SSL_CA` (or `TIDB_SSL_CA`) to a valid PEM CA bundle path; when omitted, `certifi` or system CA stores (such as `/etc/ssl/certs/ca-certificates.crt`) are used. Missing or invalid CA files fail startup clearly.
- MySQL/TiDB connections enable `pool_pre_ping=True`, `pool_recycle=280`, `pool_size=5`, and `max_overflow=5`.

## Private Document Storage (Cloudflare R2 & Ephemeral Local Option)

- In development (`APP_ENV=development`), `DOCUMENT_STORAGE_BACKEND` defaults to `local`.
- In production (`APP_ENV=production`), `DOCUMENT_STORAGE_BACKEND` defaults to `r2`, and `DOCUMENT_STORAGE_BACKEND=local` is rejected at startup by default.
- To run on Render Free without Cloudflare R2 (explicitly accepting temporary local storage), set **both**:
  - `DOCUMENT_STORAGE_BACKEND=local`
  - `ALLOW_EPHEMERAL_LOCAL_STORAGE=true`
  - Supporting documents remain private under `UPLOAD_DIR` (`private_uploads/docs`), are never mounted under `/static`, keep the same UUID filenames and signature/size checks, and are still served only through the authenticated, department-authorized download endpoint (`GET /incharge/outpass/{outpass_id}/document`). Because Render Free disk is ephemeral, uploaded files may disappear after restarts, redeployments, spin-downs, or instance replacement (returning HTTP `404` when viewed afterward).
- For persistent production document storage with R2, set `DOCUMENT_STORAGE_BACKEND=r2` (or leave it unset in production) and configure:
  - `R2_BUCKET_NAME` (keep bucket strictly private; disable public access and `r2.dev`)
  - `R2_ACCESS_KEY_ID`
  - `R2_SECRET_ACCESS_KEY`
  - `R2_ACCOUNT_ID` (builds `https://<account-id>.r2.cloudflarestorage.com`) or `R2_ENDPOINT_URL` (`https://...`)
  - `R2_KEY_PREFIX` (optional object key prefix; validated against traversal or backslashes)
- Uploaded PDF/JPG/JPEG/PNG files (max 5 MB, signature-verified) are stored under generated UUID object keys (`supporting_doc_path`), while `supporting_doc_name` keeps only the sanitized display filename.
- Authorized downloads via `GET /incharge/outpass/{outpass_id}/document` stream server-side through FastAPI without generating presigned or public R2 URLs. When R2 reports `NoSuchKey`, the handler performs a read-only fallback check in local `UPLOAD_DIR` for legacy local files.

## Production Administrator Bootstrap

When `APP_ENV=production`:
- `ENABLE_DEMO_SEED` is forced to `false` (no demonstration users or passes are created) and `/login` hides demo Quick-Fill buttons.
- `SESSION_COOKIE_SECURE` defaults to `true` for HTTPS cookies.
- On first startup against an empty `users` table, `bootstrap_production_admin()` initializes default `CollegeConfig` entries and creates a single `ADMIN` user from:
  - `BOOTSTRAP_ADMIN_USERNAME`
  - `BOOTSTRAP_ADMIN_EMAIL`
  - `BOOTSTRAP_ADMIN_PASSWORD`
  - `BOOTSTRAP_ADMIN_FULL_NAME` (optional, defaults to `System Administrator`)
- If the database is empty and required bootstrap variables are missing, startup fails with a clear error rather than creating default credentials. Existing users and passwords are never overwritten on subsequent restarts.

## Render Deployment Settings

Configure a Render Web Service with the repository root (`smart_campus_entry_exit`):

- **Build Command:** `pip install -r requirements.txt`
- **Start Command:**
  ```bash
  uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*'
  ```
- **Health Check Path:** `/login`
- **Required Render Environment Variables:**
  - `APP_ENV=production`
  - `DATABASE_URL` (or `TIDB_HOST`, `TIDB_PORT`, `TIDB_USER`, `TIDB_PASSWORD`, `TIDB_DATABASE`, and optional `DB_SSL_CA`)
  - `BOOTSTRAP_ADMIN_USERNAME`, `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD`
  - **Document Storage (choose one):**
    - Persistent R2: `R2_BUCKET_NAME`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, and `R2_ACCOUNT_ID` or `R2_ENDPOINT_URL` (plus optional `R2_KEY_PREFIX`)
    - Temporary local storage on Render Free (explicit opt-in): `DOCUMENT_STORAGE_BACKEND=local` and `ALLOW_EPHEMERAL_LOCAL_STORAGE=true`
  - `HOST=0.0.0.0` if launching via `python run.py` instead of the `uvicorn` command above
- **Reserved Setting Note:** `SECRET_KEY` in `app/config.py` is currently unused (sessions use random database-backed tokens generated via `secrets.token_urlsafe`), so it is not required on Render.

## Running Tests

Isolated Python and JavaScript test suites (use temporary or in-memory databases; do not modify `campus_management.db`):

```powershell
.\venv\Scripts\python.exe tests/test_document_storage.py
.\venv\Scripts\python.exe tests/test_timezone_consistency.py
.\venv\Scripts\python.exe tests/test_offline_sync_security.py
node tests/test_offline_sync.js
node tests/test_offline_auth_security.js
```

`pytest` and `httpx` are development/test-only dependencies (not required for the normal production service or the standalone suites above); they are only needed to run `tests/test_workflows.py`, while `tests/test_ui_redesign.py` runs against a running server.

## Important Deployment Limitations

- **Render Free Tier Sleep:** Free web services spin down after about 15 minutes of inactivity, causing a 30-60 second cold start on the next request.
- **Ephemeral Filesystem:** Render free instances do not preserve local disk across deploys, restarts, spin-downs, or instance replacements.
- **Persistent vs. Temporary Storage:** Persistent database records live in TiDB Cloud (or another external DB). For persistent private supporting documents, use Cloudflare R2; if you opt in to `DOCUMENT_STORAGE_BACKEND=local` with `ALLOW_EPHEMERAL_LOCAL_STORAGE=true` on Render Free, uploaded supporting documents are stored temporarily on the instance filesystem and may be lost after restarts or redeployments. Local SQLite is for local development only.

## Security Guidance

Never commit `.env`, `.env.*` (except `.env.example`), SQLite database files (`*.db`, `*.sqlite*`), database backups (`backups/`, `*.bak`, `*.sql`), private supporting documents (`private_uploads/`), generated QR code or avatar uploads (`app/static/uploads/`), or TLS certificates/keys (`*.pem`, `*.crt`, `*.key`).
