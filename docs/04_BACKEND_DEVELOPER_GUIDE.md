# 4. Backend Developer Guide

This guide explains all Python entry points, configuration, services, authentication, and every router endpoint in `app/`.

---

## 4.1 Core Application Files

1. **`run.py` (20L):** Server launcher importing `APP_ENV`, `HOST`, `PORT` from `app.config` and calling `uvicorn.run("app.main:app", host=HOST, port=PORT, reload=False, proxy_headers=True, forwarded_allow_ips="*")`. Hides default admin credentials banner when `APP_ENV == "production"`.
2. **`app/config.py` (237L):** Central environment loader:
   - Directories: `_resolve_dir()` resolves `UPLOAD_DIR` (`create=False`, so importing `config` never creates `private_uploads/docs` in R2 mode), `QR_CODE_DIR`, and `AVATAR_DIR`.
   - Database & TLS: `normalize_database_url()` converts `mysql://` -> `mysql+pymysql://`, strips/rejects insecure TLS flags (`ssl_verify_cert=false`, `ssl-mode != VERIFY_IDENTITY`), and `build_mysql_ssl_context()` enforces `ssl.CERT_REQUIRED` + `check_hostname=True` using explicit `DB_SSL_CA`/`TIDB_SSL_CA` or `certifi`/system CA bundles.
   - Flags: `_parse_bool_env()` strictly parses `SESSION_COOKIE_SECURE` (default `APP_ENV == "production"`), `ENABLE_DEMO_SEED` (forced `False` in production), `ALLOW_EPHEMERAL_LOCAL_STORAGE` (default `False`), and `_resolve_document_storage_backend()` (`r2` in prod unless explicitly `local`).
3. **`app/database.py` (32L):** Creates SQLAlchemy `engine`, `SessionLocal`, `Base`, and `get_db()` generator dependency (`try: yield db finally: db.close()`).
4. **`app/main.py` (96L):**
   - `lifespan(app)` executes on boot: `validate_storage_config()` -> `Base.metadata.create_all()` -> `UPLOAD_DIR.mkdir()` (if `local`), `QR_CODE_DIR.mkdir()`, `AVATAR_DIR.mkdir()` -> `generate_all_avatars()` -> `seed_database()` (dev) OR `bootstrap_production_admin()` (prod).
   - Mounts custom `AVATAR_DIR` / `QR_CODE_DIR` before `/static`, registers all 7 routers, defines `GET /` (`root_redirect`).
5. **`app/auth.py` (175L):**
   - `hash_password()` / `verify_password()` (`bcrypt`, 12 rounds — rejects >72 UTF-8 bytes in `bcrypt 5.0.0`).
   - `create_user_session()` creates 48-byte `secrets.token_urlsafe` token in `user_sessions` (24h expiry); `invalidate_user_session()` sets `is_active=False`.
   - `get_current_user_optional()` checks `campus_session_token` cookie then `Authorization: Bearer` header, requiring `is_active == True` and `expires_at > datetime.utcnow()`.
   - `require_roles(allowed_roles)` returns a FastAPI dependency raising `403` on `/api/` prefix or `307` redirect to user's dashboard on HTML routes.
   - `log_audit()` and `create_notification()` commit audit & notification rows.
6. **`app/qr_service.py` (55L):** `generate_secure_qr_token(roll)` returns `STU-QR-{roll}-{12_HEX}`; `generate_qr_code_image()` writes PNG to `QR_CODE_DIR`; `generate_qr_code_base64()` returns `data:image/png;base64,...` PNG from memory.
7. **`app/storage_service.py` (287L):**
   - `validate_storage_config()`: requires R2 credentials/HTTPS endpoint/bucket/prefix in prod unless `DOCUMENT_STORAGE_BACKEND == "local" and ALLOW_EPHEMERAL_LOCAL_STORAGE is True`.
   - `save_supporting_document()`: writes exclusively under `UPLOAD_DIR` (`"xb"` exclusive create, unlinking partial write on failure) or `client.put_object()` on private R2 (`region_name="auto"`, `s3v4`, no public ACL).
   - `open_r2_document_stream()`: yields `<= 65536`-byte chunks and always closes `body` in `finally`; converts `NoSuchKey` into `DocumentNotFoundError` for local fallback without catching `AccessDenied`.
8. **`app/timezone_utils.py` (131L):** `CAMPUS_TZ` (`Asia/Kolkata`, fallback UTC+05:30), `campus_now_ist()`, `parse_ist_outpass_datetime()`, `ist_to_utc_naive()`, `utc_naive_to_ist()`, `is_legacy_ist_authorization()`, `format_authorization_datetime()`.
9. **`app/templates_env.py` (60L):** Registers Jinja2 filters `format_datetime`, `format_auth_datetime`, `format_date`, and backward-compatible `TemplateResponse`.
10. **`app/create_avatars.py` (38L):** Generates `22A91A0501.png`, `22A91A0542.png`, `22A91A1208.png`, `default.png` in `AVATAR_DIR`.
11. **`app/seed_data.py` (448L):** `ensure_default_configs()`, `ensure_default_departments()` (`CSE`, `IT`, `ECE`, `EEE` idempotently), `bootstrap_production_admin()`, and dev `seed_database()`.

---

## 4.2 Detailed Explanation of All 7 Backend Routers

### 1. `app/routers/auth_routes.py` (226L)
- `GET /login` (`login_page`): redirects authenticated users; renders `login.html` with `show_demo_quickfill = bool(ENABLE_DEMO_SEED and APP_ENV != "production")`.
- `POST /api/auth/login` (`login_api`): matches `(User.username == strip) | (User.email == strip.lower())`, checks `verify_password()` (`401` + `LOGIN_FAILED` audit on failure) and `user.is_active` (`403`), creates `UserSession`, sets `HttpOnly`/`SameSite=lax`/`secure=SESSION_COOKIE_SECURE` cookie (24h or 7d if `remember_me`).
- `GET /logout` & `POST /api/auth/logout`: invalidates `UserSession` and deletes cookie cleanly.
- `POST /api/auth/forgot-password`: logs `PASSWORD_RESET_REQUESTED` in `audit_logs` (no email sent).
- `GET /api/auth/me`, `GET /api/notifications`, `POST /api/notifications/mark-read`: user profile JSON and notification read state.

### 2. `app/routers/student_routes.py` (630L)
- `check_closing_reminder(db, profile)`: returns `True` if `INSIDE` and `campus_now_ist()` is within `[closing_dt - rem_mins, closing_dt + 45m]`.
- `GET /student/dashboard`: generates `qr_b64` from `profile.qr_token`; selects best `active_auth` (unused, `APPROVED`, `valid_until >= now_utc`, preferring currently valid window else earliest upcoming, tie-breaking by `GateAuthorization.id.desc()`); sorts `all_passes` (`created_at.desc(), id.desc()`); renders `student_dashboard.html`.
- `POST /student/api/outpass`: validates `reason_category` (`<=50`), `reason_details`, IST date/time (`parse_ist_outpass_datetime`), `return_dt_ist > exit_dt_ist`, optional upload (`.pdf`/`.jpg`/`.jpeg`/`.png`, `1..255` filename, non-empty, `<=5 MB`, magic-byte header match). Rolls back & deletes uploaded file on DB commit error. Notifies `dept.primary_incharge_id`.
- `POST /student/api/emergency-outpass`: uses `campus_now_ist()`, creates `EMG-...`, notifies both `primary_incharge_id` and `primary_hod_id`.
- `POST /student/api/cancel-outpass/{outpass_id}`: cancels own pass unless `USED` or already `CANCELLED`.

### 3. `app/routers/incharge_routes.py` (412L)
- `GET /incharge/dashboard`: filters departments where user is primary/backup in-charge (all if `ADMIN`), renders requests, classes, headcounts.
- `GET /incharge/outpass/{outpass_id}/document`: verifies assigned dept (or `ADMIN`), serves local `FileResponse` or R2 `StreamingResponse` (falling back locally only on `DocumentNotFoundError` / `NoSuchKey`) with `X-Content-Type-Options: nosniff`.
- `POST /incharge/api/review/{outpass_id}`: sets `RECOMMENDED` (notifies Student + primary HOD) or `REJECTED` (notifies Student).
- `POST /incharge/api/parent-verify/{outpass_id}`: records `VERIFIED` / `REJECTED_BY_PARENT` / `UNREACHABLE` + notes + timestamp.
- `POST /incharge/api/headcount`: validates dept authorization, class-to-dept match, date/period lengths, computes `discrepancy = actual_count - expected_count`, counts `OUTSIDE` class students, flags `discrepancy != 0`.

### 4. `app/routers/hod_routes.py` (238L)
- `GET /hod/dashboard`: finds assigned primary/backup HOD departments (`is_backup` flag), splits `EMERGENCY` (`PENDING`/`RECOMMENDED`) and `NORMAL` (`RECOMMENDED`) queues.
- `POST /hod/api/decision/{outpass_id}`:
  - On `APPROVED`: converts IST `exit_date`/`exit_time` (`valid_from = exit - 30m`) and `expected_return_time` (or `valid_from + 4h`) to naive UTC via `ist_to_utc_naive()`, inserts/updates `GateAuthorization` (`AUTH-<id>-<8_HEX>`), notifies student.
  - On `REJECTED`: sets `OutPassStatus.REJECTED` and invalidates any existing `GateAuthorization` (`is_used=True`).

### 5. `app/routers/gate_routes.py` (835L)
- `_evaluate_authorization_status(auth, now)`: evaluates in strict security order: `INVALID` (missing outpass) -> `CANCELLED` -> `REJECTED` -> `ALREADY_USED` -> `EXPIRED` -> `INVALID` (non-`APPROVED`) -> `NOT_YET_VALID` -> `APPROVED_VALID`.
- `GET /gate/api/lookup`: checks `GateAuthorization.auth_code` (case-insensitive) first; falls back to `qr_token == clean_query`, `roll_number == upper`, or `username == lower`.
- `_validate_state_transition(current_status, m_type)`: `ENTRY` requires `UNKNOWN`/`VERIFICATION_REQUIRED`; `EXIT` requires `INSIDE`; `RE_ENTRY` requires `OUTSIDE`.
- `POST /gate/api/record-movement`: checks role, `identity_confirmed=True` (`400` if False), `gate_name` (`<=50`), valid `MovementType`, transition rule, and for `EXIT`: non-empty `auth_code`, `auth.student_id == student.id`, and `_evaluate_authorization_status == True` -> marks `auth.is_used=True`, `outpass.status=USED`, `student.current_campus_status=OUTSIDE`, inserts `GateMovementRecord`.
- `POST /gate/api/emergency-offline-exit`: validates reason (`<=255`), records `EMERGENCY_EXIT`, sets `OUTSIDE`, notifies primary HOD, logs audit.
- `GET /gate/api/sync-cache`: exports unused `APPROVED` passes with `'Z'` UTC timestamps + full `student_directory`.
- `POST /gate/api/sync-offline-records`: validates `OfflineSyncBatchRequest` (`batch_id <=50`), rejects entire batch if any non-emergency item lacks `identity_confirmed` or any emergency item is non-`EXIT` / missing `emergency_reason` -> processes each item independently, deduplicating `sync_batch_id` (`<=64`), tracking per-batch `effective_statuses`, saving valid (`synced_ids`) and conflicting (`flagged_ids`, HOD notification) records separately from malformed `errors`.

### 6. `app/routers/admin_routes.py` (465L) & `app/routers/report_routes.py` (212L)
- `admin_routes.py`: `GET /admin/dashboard`, `POST /admin/api/update-closing-time` (`HH:MM`, `5..120` mins), `POST /admin/api/assign-approvers` (validates active users, role match, distinct primary/backup), `POST /admin/api/correct-movement` (`INSIDE`/`OUTSIDE` + mandatory reason -> `MANUAL_CORRECTION`), `POST /admin/api/users/create` (enforces non-empty roll & valid dept for `STUDENT` before `User` insert), `POST /admin/api/users/toggle-status/{id}`.
- `report_routes.py`: streams CSV downloads for movements, outpasses (supporting optional `dept_id`, `m_type`, `status_filter`), headcounts, and audit logs.

---

## 4.3 Practical Learning Path, Demo & Debugging

1. **Learning Order:** `config.py` -> `database.py` -> `models.py` -> `auth.py` -> `main.py` -> `timezone_utils.py` & `qr_service.py` -> `seed_data.py` -> routers (`auth` -> `admin` -> `student` -> `incharge` -> `hod` -> `gate` -> `report`).
2. **Practical Feature to Demonstrate:** Show `hod_decision()` (`hod_routes.py:130-195`) converting `15:00 IST` -> `09:00 UTC` (`-30m` buffer) to create `AUTH-...`, then show `record_movement()` (`gate_routes.py:341-383`) rejecting wrong-student or reused `AUTH-...`.
3. **Debugging Backend Issues:** Run AST syntax check (`python -B -c "import ast..."`), inspect FastAPI terminal logs, run the 5 standalone Python tests in `tests/`.

### Backend Team Checklist
- [ ] Every protected route checks `require_roles(...)` AND resource/department ownership.
- [ ] All DB timestamps stored/compared as naive UTC; human display uses `Asia/Kolkata`.
- [ ] Student provisioning validates roll & department before `User` commit.
- [ ] File uploads validate extension, size, and magic bytes, and store outside `/static`.
- [ ] No database/R2 credentials or secret tokens are printed or returned in JSON errors.
