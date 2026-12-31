# 8. Deployment and Execution Guide

## 8.1 Local Development Setup (Windows)

1. **Software Required:** Python `3.11+` (verified `3.11.7` in `venv`), Node.js (`v24.12.0` for JS tests), Git.
2. **Install Dependencies in Virtualenv:**
   ```powershell
   cd c:\Users\Harika\OneDrive\Documents\major_project\smart_campus_entry_exit
   .\venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
3. **Run Local Development Server:**
   ```powershell
   .\venv\Scripts\python.exe run.py
   ```
   - **Local URL:** `http://127.0.0.1:8000`
   - **Database:** Creates/uses `campus_management.db` (SQLite) automatically.
   - **Seeded Data:** In `APP_ENV=development`, `seed_database()` populates demo accounts, departments, out-passes, and quick-fill controls on `/login` and `/gate/dashboard`.
4. **Isolated Local Testing Storage (Leaves `campus_management.db` Untouched):**
   ```powershell
   $iso = Join-Path $env:TEMP "smart_campus_isolated"
   $env:DATABASE_URL = "sqlite:///$($iso -replace '\\','/')/test_browser.db"
   $env:UPLOAD_DIR   = Join-Path $iso "docs"
   $env:QR_CODE_DIR  = Join-Path $iso "qrcodes"
   $env:AVATAR_DIR   = Join-Path $iso "avatars"
   .\venv\Scripts\python.exe run.py
   ```

---

## 8.2 Cloud Deployment Configuration (Render Free + TiDB Cloud)

- **Git Repository:** Remote `origin` → `https://github.com/harika-yallanti/smart-campus-entry-exit.git` (`git status` clean at commit `3fa9b5d`).
- **Git Workflow Rule:** Never stage/commit `.env`, `*.db`, `backups/`, `private_uploads/`, `app/static/uploads/`, or `*.pem`/`*.key` (enforced by `.gitignore`).
- **Render Service Settings (`README.md:145-160`; no `render.yaml` file in repo):**
  - **Build Command:** `pip install -r requirements.txt`
  - **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*'`
  - **Health Check Path:** `/login`

### Environment Variables Reference (Names Only — Never Hardcode Values)

| Group | Variable Names | Production Behavior |
| :--- | :--- | :--- |
| **App & Cookies** | `APP_ENV`, `HOST`, `PORT`, `SESSION_COOKIE_SECURE`, `ENABLE_DEMO_SEED` | `APP_ENV=production` forces `ENABLE_DEMO_SEED=false`, hides demo UI, defaults `SESSION_COOKIE_SECURE=true` |
| **TiDB Cloud DB** | `DATABASE_URL` **or** (`TIDB_HOST`, `TIDB_PORT`, `TIDB_USER`, `TIDB_PASSWORD`, `TIDB_DATABASE`), optional `DB_SSL_CA` / `TIDB_SSL_CA` | Normalizes `mysql://` -> `mysql+pymysql://`; enforces verified TLS (`CERT_REQUIRED` + `check_hostname=True`) |
| **Admin Bootstrap** | `BOOTSTRAP_ADMIN_USERNAME`, `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD`, optional `BOOTSTRAP_ADMIN_FULL_NAME` | Creates 1 initial `ADMIN` when `users` is empty (fails startup if missing); ensures `CSE`/`IT`/`ECE`/`EEE` departments on every boot |
| **Document Storage** | **Option A (R2 default):** `DOCUMENT_STORAGE_BACKEND=r2`, `R2_BUCKET_NAME`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_ACCOUNT_ID` or `R2_ENDPOINT_URL`, `R2_KEY_PREFIX`<br>**Option B (Opted-in Render Free local):** `DOCUMENT_STORAGE_BACKEND=local`, `ALLOW_EPHEMERAL_LOCAL_STORAGE=true` | Option B permits startup without R2; uploaded proof files are temporary on Render Free disk while DB records persist in TiDB |
| **Unused / Optional** | `SECRET_KEY` (unused at runtime), `UPLOAD_DIR`, `QR_CODE_DIR`, `AVATAR_DIR` | Directory overrides default to `private_uploads/docs`, `app/static/uploads/qrcodes`, `app/static/uploads/avatars` |

---

## 8.3 Debugging & Deployment Limitations

- **Debugging:** Check Render deploy logs for `RuntimeError` from `validate_storage_config()` or `bootstrap_production_admin()`, or `ValueError` from `build_mysql_ssl_context()`; use `README.md` startup checks locally first.
- **Limitations (`DOCUMENTED ONLY` / `CONFIGURED` until live verified):**
  - Render Free instances spin down after ~15 minutes of inactivity (30–60s cold start).
  - Render local filesystem wipes on restarts/redeploys: uploaded proof PDFs under `ALLOW_EPHEMERAL_LOCAL_STORAGE=true` disappear (`404` on download), though student ID QR scanning persists because `qr_b64` regenerates from TiDB `StudentProfile.qr_token`.
