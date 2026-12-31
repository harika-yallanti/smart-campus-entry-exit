# 10. Viva Questions, Answers & Presentation Scripts

## 10.1 Presentation Scripts

### 2-Minute Introduction
"Good morning. Our major project is the **Smart College Entry & Exit Portal**, developed using **FastAPI**, **SQLAlchemy**, **Jinja2**, and **Vanilla JavaScript**. Traditional college out-pass systems depend on paper slips and handwritten gate logbooks, making them easy to forge, hard to audit, and slow to verify when internet drops at the gate. Our system digitizes the workflow across five roles: Students carry a Digital ID card with a permanent identity QR (`STU-QR-...`) and apply for Normal or Emergency out-passes; Faculty In-Charges review supporting proofs and log parent phone verification; HODs or Backup HODs sanction requests by generating a time-windowed, single-use exit QR (`AUTH-...`); Security Guards scan either QR via webcam or 2D barcode scanner, confirm a mandatory 3-way identity check, and record `ENTRY`, `EXIT`, and `RE_ENTRY`; and Administrators provision users, manage department approvers, and export CSV audit logs. It also supports offline gate verification via `localStorage` with server-side conflict detection upon reconnection."

### 5-Minute Explanation
Cover: `(1)` Traditional paper bottlenecks; `(2)` Separation between permanent `STU-QR-...` identity and single-use `AUTH-...` exit tokens; `(3)` Two-tier Faculty + HOD/Backup HOD approval & emergency escalation; `(4)` 13-table SQLAlchemy architecture supporting local SQLite and cloud TiDB over verified TLS; `(5)` Security controls (`bcrypt`, DB-backed `HttpOnly` sessions, RBAC, <= 5 MB magic-byte private uploads on R2 or opted-in ephemeral local storage, 3-way identity verification, IST<->UTC timezone accuracy); and `(6)` Offline gate resilience (`OfflineSyncManager`) + 9 automated test suites.

### Complete Live Demo Flow
1. Log in as **Admin** -> show `CSE`/`IT`/`ECE`/`EEE` departments, provision a `STUDENT` (roll + department enforced) generating `STU-QR-...`, inspect Audit Logs.
2. Log in as **Student** -> show Digital ID Card (`qr_b64`), submit Normal Out-Pass with PDF proof.
3. Log in as **In-Charge** -> open private proof (`GET /incharge/outpass/{id}/document`), log Parent Verification, click Recommend -> log Headcount showing discrepancy warning.
4. Log in as **HOD** -> approve request -> show generated `AUTH-...` token & IST validity window.
5. Switch to **Student** -> verify `AUTH-...` banner and live 4-step timeline.
6. Log in as **Security** -> scan `AUTH-...` -> demonstrate `EXIT` locked until `#check-identity-confirmed` checked -> record `EXIT` -> re-scan same `AUTH-...` (`ALREADY_USED`) -> toggle `Simulate Offline` -> queue `RE_ENTRY` -> reconnect & run `Sync Offline Queue`.

---

## 10.2 Viva Questions & Answers (60+ Source-Backed Q&As)

### General, QR & Architecture (Q1–Q10)
1. **Why separate Student QR (`STU-QR-...`) from Out-Pass QR (`AUTH-...`)?** *A:* Identity is permanent, whereas exit authorization is single-use and time-bounded (`app/qr_service.py`, `app/routers/hod_routes.py:177`).
2. **Can a permanent Student QR alone let a student exit?** *A:* Only if they also have an active approved out-pass; otherwise `EXIT` remains disabled on both frontend (`scanner.js:120`) and backend (`gate_routes.py:341-370`).
3. **Why choose Jinja2 server rendering instead of React?** *A:* Faster development with zero JS build tooling, direct SQLAlchemy model rendering, and built-in custom IST formatting filters (`app/templates_env.py`).
4. **How many database tables exist and what ORM is used?** *A:* 13 tables mapped via SQLAlchemy 2.x (`app/models.py`).
5. **What is the difference between `ENTRY` and `RE_ENTRY`?** *A:* `ENTRY` transitions `UNKNOWN`/`VERIFICATION_REQUIRED -> INSIDE`; `RE_ENTRY` transitions `OUTSIDE -> INSIDE` after an earlier exit (`gate_routes.py:273-286`).
6. **How does the system handle an absent primary HOD?** *A:* Admin assigns `backup_hod_id` on `Department`; Backup HOD sees and sanctions requests with `is_backup_approver=True` (`hod_routes.py:33-36`).
7. **Why does `create_test_student.py` block TiDB?** *A:* `_ensure_sqlite_database()` prevents accidentally seeding test accounts into production databases (`create_test_student.py:43-47`).
8. **Is **"Apex Institute of Technology & Science"** real data?** *A:* No, it is the simulated demo institution configured in `app/config.py:218` and disabled from seeding in production.
9. **What happens when an HOD rejects a pass?** *A:* `OutPassStatus` becomes `REJECTED` and any prior `GateAuthorization` is marked `is_used=True` (`hod_routes.py:214-219`).
10. **Are there charts in Reports?** *A:* No charting library is used; analytics consist of live metric cards plus 4 downloadable CSV reports (`app/routers/report_routes.py`).

### Frontend Role Q&As (Q11–Q25)
11. **How does theme switching avoid flickering?** *A:* Inline `<script>` in `base.html:9-22` applies `data-theme` from `localStorage["campus_theme"]` before CSS paints.
12. **How do CSS variables handle Dark Mode?** *A:* `:root` defines light tokens; `[data-theme="dark"]` overrides them (`app/static/css/style.css:9-172`).
13. **What breakpoints make the portal responsive?** *A:* `1024px` (collapses multi-column grids) and `900px` (slide-in mobile sidebar and vertical login stack).
14. **Which library scans QRs via webcam?** *A:* `html5-qrcode@2.3.8` (`Html5Qrcode("reader")` in `scanner.js:370`).
15. **How are USB 2D barcode scanners supported?** *A:* `#manual-scan-input` is autofocused and handles `Enter` keypresses (`scanner.js:400-408`).
16. **How does `scanner.js` prevent XSS on lookup errors?** *A:* `renderStudentNotFound()` builds nodes using `document.createElement` and `textContent` (`scanner.js:66-101`), and `renderStudentCard()` wraps values in `escapeHtml()`.
17. **What forces the guard to do physical verification?** *A:* `#check-identity-confirmed` defaults unchecked and `updateMovementButtonsState()` keeps `ENTRY`/`EXIT`/`RE_ENTRY` disabled until ticked (`scanner.js:114-126`).
18. **How does `student_dashboard.html` prefill today's date in IST?** *A:* `Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" })` (`student_dashboard.html:628-633`).
19. **How does `student_dashboard.html` prevent invalid return times?** *A:* `submitOutPass()` parses HH:MM (`parseTimeMinutes24`) and rejects `returnMins <= exitMins`.
20. **How are dynamic Admin user fields controlled?** *A:* `onRoleChanged(role)` sets `required` on `#new-user-department` and `#new-user-roll-number` only when `role === "STUDENT"` (`admin_dashboard.html:858-872`).
21. **How does `incharge_dashboard.html` populate headcount fields safely?** *A:* `onClassSelected(sel)` reads `data-dept` and `data-enrolled` from the selected `<option>` (`L563-570`).
22. **Why do missing student avatars still render cleanly?** *A:* `onerror="this.src='/static/uploads/avatars/default.png';"` falls back to the startup-generated default image.
23. **Where are demo shortcuts hidden in production?** *A:* Login Quick-Fill (`login.html:168`) and Gate Demo Scanner Keystrokes (`security_dashboard.html:64`).
24. **How does `main.js` close dropdowns on outside clicks?** *A:* A global `document` click listener checks `.closest(...)` (`main.js:135-151`).
25. **Name one frontend UI bug observed in the audit.** *A:* `scanner.js` hardcodes light hex colors in `renderStudentCard()`, and `admin_dashboard.html` displays `RE_ENTRY` as `↑ EXIT` (`L307-311`).

### Backend Role Q&As (Q26–Q40)
26. **Why FastAPI over Flask?** *A:* Built-in `Depends()` DI, async upload handling, and Pydantic schema validation.
27. **What runs first in `app.main.lifespan()`?** *A:* `validate_storage_config()` runs *before* `Base.metadata.create_all()` (`app/main.py:35-36`).
28. **Why DB-backed `UserSession` tokens instead of JWT?** *A:* Allows instant server-side revocation on logout (`auth.py:50-57`) and keeps `SECRET_KEY` unnecessary.
29. **What password limit does `bcrypt 5.0.0` enforce?** *A:* `bcrypt.hashpw()` raises `ValueError` above 72 UTF-8 bytes (`auth.py:17`).
30. **Why is `valid_from` set 30 minutes before `exit_time`?** *A:* Gives students a 30-minute early grace buffer before their scheduled exit (`hod_routes.py:141`).
31. **How are Hyderabad IST inputs stored and validated?** *A:* Parsed as `Asia/Kolkata`, converted to naive UTC via `ist_to_utc_naive()`, compared against `datetime.utcnow()`, and displayed back in IST (`timezone_utils.py`).
32. **What does `is_legacy_ist_authorization()` solve?** *A:* Prevents double-shifting pre-fix HOD authorizations stored as naive IST while displaying newer UTC rows accurately (`timezone_utils.py:56-121`).
33. **How does `student_routes.py` validate uploaded proofs?** *A:* `.pdf`/`.jpg`/`.jpeg`/`.png`, `<= 5 MB`, `1..255` filename, and magic-byte header verification (`student_routes.py:312-373`).
34. **What happens if DB commit fails right after uploading a file?** *A:* `create_outpass()` calls `db.rollback()` and `delete_supporting_document_best_effort(uploaded_doc_key)` (`student_routes.py:410-414`).
35. **How does `storage_service.py` prevent SSRF or credential leaks on R2?** *A:* `_validate_r2_endpoint()` requires HTTPS, valid hostname, no userinfo/query/fragment; errors never expose bucket/key/secrets (`storage_service.py:64-82`).
36. **Why does `ensure_default_departments()` run before `if db.query(User).first(): return`?** *A:* So even an already-bootstrapped TiDB database missing `CSE`/`IT`/`ECE`/`EEE` gets them on next startup without touching existing users (`seed_data.py:59-64`).
37. **How does `create_user()` prevent orphan `STUDENT` accounts without QR tokens?** *A:* Rejects empty `roll_number` or missing `department_id` (`400`) *before* inserting `User` (`admin_routes.py:372-411`).
38. **How does `gate_lookup()` prioritize exact Authorization QRs?** *A:* Matches `GateAuthorization.auth_code` first before checking `qr_token`, `roll_number`, or `username` (`gate_routes.py:171-193`).
39. **How does `sync_offline_records()` handle an expired offline exit?** *A:* Saves the physical movement record flagged `is_flagged_for_review=True`, creates an HOD alert, marks pass `EXPIRED`, and does NOT mark student `OUTSIDE` (`gate_routes.py:745-799`).
40. **Why is `check_same_thread=False` used only for SQLite?** *A:* SQLite defaults to single-thread checks; TiDB MySQL uses SSL context and connection pooling (`pool_pre_ping=True`, `pool_recycle=280` in `database.py:7-17`).

### Testing Role Q&As (Q41–Q55)
41. **Why do 5 Python test files run without `pytest`?** *A:* They use standard assertions + `sqlite:///:memory:` (`StaticPool`), runnable directly with `python` in `venv`.
42. **What happens if someone runs `test_workflows.py` without env overrides?** *A:* It seeds and mutates `campus_management.db` and writes PNGs into `AVATAR_DIR` (`test_workflows.py:21-28`).
43. **How is Cloudflare R2 tested without `boto3` installed locally?** *A:* `test_document_storage.py:93-129` injects `FakeS3Client` and `FakeStreamingBody` into `sys.modules["boto3"]`.
44. **How do you test `scanner.js` without launching Chrome?** *A:* `test_offline_auth_security.js:116-139` loads `scanner.js` inside Node's `vm` sandbox with mocked DOM/`localStorage`.
45. **How do you prove `bootstrap_production_admin()` never leaves default admin credentials?** *A:* `test_document_storage.py` + `seed_data.py:42-53` verify startup raises `RuntimeError` if `BOOTSTRAP_ADMIN_*` is missing.
46. **What boundary timestamps test authorization expiry?** *A:* `08:59:59` (`NOT_YET_VALID`), `09:00:00` (`APPROVED_VALID`), `12:00:00` (`APPROVED_VALID`), `12:00:01` (`EXPIRED`) in `test_timezone_consistency.py`.
47. **How does `test_offline_sync.js` test failure resilience?** *A:* Mocks `fetch` to throw an error and to return `{ok: false}`, asserting `pending_offline_sync` preserves all records.
48. **What does `test_offline_sync_security.py` verify on emergency offline sync?** *A:* Rejects non-`SECURITY`/`ADMIN` callers (`403`), blank reason (`400`), and non-`EXIT` types (`400`), while validating HOD alert creation.
49. **Which packages in `tests/test_workflows.py` are missing from `venv`?** *A:* `pytest` and `httpx` (`TestClient`).
50. **How do we verify `create_outpass()` rejects fake PDFs?** *A:* `test_document_storage.py:197` uploads `fake.pdf` containing `b"not-a-pdf"` and asserts HTTP `400`.
51. **What must be tested manually that automated tests cannot prove?** *A:* Real webcam decoding (`html5-qrcode`), USB scanner keystroke timing, live TiDB TLS handshake, and Render cold starts.
52. **How does `test_department_setup.py` check idempotency?** *A:* Calls `ensure_default_departments()` twice and also verifies existing custom names/FKS remain untouched.
53. **How does `test_provisioning_and_gate_demo.py` verify production UI safety?** *A:* Patches `config.APP_ENV="production"` and asserts `"Demo Scanner Keystrokes:"` is absent while `#reader` and `#manual-scan-input` remain.
54. **Why does `test_timezone_consistency.py` monkeypatch `campus_now_ist`?** *A:* To deterministically verify closing reminders (`16:15 IST`) and late-night IST emergency dates (`23:15 IST` = `17:45 UTC`).
55. **What does `test_offline_auth_security.js` assert about `flagged_ids`?** *A:* Confirmed campus status and `gate_authorizations_cache` are NOT altered by server-flagged conflicts.

### Integration, Database, Security & Deployment Q&As (Q56–Q70)
56. **Why does Render require `ALLOW_EPHEMERAL_LOCAL_STORAGE=true` when `DOCUMENT_STORAGE_BACKEND=local`?** *A:* Production defaults securely to requiring persistent R2; the extra flag prevents accidental ephemeral disk usage without explicit operator consent.
57. **Why do Student QR scans still work after Render wipes local files?** *A:* `student_dashboard()` generates `qr_b64` dynamically in memory from `StudentProfile.qr_token` stored in TiDB (`student_routes.py:108`).
58. **How does `OfflineSyncManager` avoid UTC parsing bugs across browsers?** *A:* `_to_utc_iso` appends `'Z'` on `/gate/api/sync-cache`, and `parseUtcDate()` ensures `'Z'`/offset before `new Date(...)` (`offline_sync.js:116-127`).
59. **Why did `create_user()` switch `department_id` from `Optional[int]` to `Optional[str]`?** *A:* Empty `<select value="">` submits `""`, which triggered raw FastAPI `422` errors; manual parsing returns readable `400` JSON messages (`admin_routes.py:345-350`).
60. **What prevents duplicate processing when an offline batch is retried?** *A:* `GateMovementRecord.sync_batch_id` (`"{batch_id}_{local_id}"`) skips already-synced rows as `duplicate_count` (`gate_routes.py:609-616`).
61. **What security vulnerability exists if `hod_dashboard.html` passes `full_name` into `onclick="..."`?** *A:* Quotes in a student's name break JS syntax (partially mitigated vs `data-*` attributes used elsewhere).
62. **Why does `run.py` pass `proxy_headers=True` and `forwarded_allow_ips="*"` to Uvicorn?** *A:* Render terminates HTTPS at its reverse proxy before forwarding requests to Uvicorn (`run.py:18-19`).
63. **How does `config.py` stop insecure TiDB SSL parameters?** *A:* `normalize_database_url()` raises `ValueError` on `ssl_verify_cert=false` or `ssl-mode != VERIFY_IDENTITY` (`config.py:69-74`).
64. **Is `SECRET_KEY` actively signing cookies?** *A:* No — `config.py:221` reads it, but `auth.py` uses random DB-backed session tokens instead.
65. **Why does `AuditLog` have no foreign key constraint on `user_id`?** *A:* So historical security audit records persist even if user accounts are ever removed (`models.py:312`).
66. **What happens if `BOOTSTRAP_ADMIN_*` variables are missing on first production boot?** *A:* `bootstrap_production_admin()` raises `RuntimeError` immediately rather than creating an insecure default admin (`seed_data.py:49-53`).
67. **What happens when an offline student `EXIT` is queued—does local status turn `OUTSIDE`?** *A:* No; confirmed `current_status` stays `INSIDE` until `synced_ids` returns from the server, while a `PENDING OFFLINE EXIT` badge shows (`scanner.js:321-328`).
68. **Why does `open_r2_document_stream()` only fall back locally on `NoSuchKey`?** *A:* `AccessDenied` or network outages indicate real storage errors (`500`), whereas `NoSuchKey` (`DocumentNotFoundError`) safely checks legacy local files (`incharge_routes.py:181-200`, `storage_service.py:152-157`).
69. **What happens if a student submits an out-pass at 11:00 PM for 02:00 AM next day?** *A:* Currently rejected (`PARTIALLY IMPLEMENTED` limitation) because `create_outpass()` validates same-day `exit_date` (`student_routes.py:281-302`).
70. **What command starts the app in Render production?** *A:* `uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*'` with Health Check Path `/login`.
