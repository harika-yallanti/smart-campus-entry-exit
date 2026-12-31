# 5. Testing Guide

## 5.1 Test Tools & Execution Overview
The repository contains **9 automated test files** (`7` Python, `2` Node.js) plus `1` manual test-student seeding helper (`create_test_student.py`).

### Important Safety Warning About `tests/test_workflows.py`
- **Safe Isolated Suites (7 files):** `test_document_storage.py`, `test_department_setup.py`, `test_provisioning_and_gate_demo.py`, `test_timezone_consistency.py`, `test_offline_sync_security.py`, `test_offline_sync.js`, and `test_offline_auth_security.js` use `sqlite:///:memory:`, temporary directories, or Node mocks and **never** touch `campus_management.db`.
- **Unsafe Without Env Override (2 files):**
  - `tests/test_workflows.py` imports `engine` & `SessionLocal` directly and calls `seed_database(db)` + `generate_all_avatars()`, **writing to `campus_management.db` unless `DATABASE_URL` and `AVATAR_DIR` are overridden**, and requires `pytest` + `httpx` (which are installed in global Python `3.11`, **not** in `venv`).
  - `tests/test_ui_redesign.py` hits a **live running server** at `http://127.0.0.1:8000` assuming demo users exist.

---

## 5.2 Exact Execution Commands

```powershell
# Isolated Python suites (runnable inside venv with zero extra packages)
.\venv\Scripts\python.exe -B tests/test_document_storage.py
.\venv\Scripts\python.exe -B tests/test_department_setup.py
.\venv\Scripts\python.exe -B tests/test_provisioning_and_gate_demo.py
.\venv\Scripts\python.exe -B tests/test_timezone_consistency.py
.\venv\Scripts\python.exe -B tests/test_offline_sync_security.py

# Isolated Node.js suites (Node v24.12.0)
node tests/test_offline_sync.js
node tests/test_offline_auth_security.js

# Pytest integration suite (requires pytest + httpx + isolated env vars)
$env:DATABASE_URL = "sqlite:///$($env:TEMP -replace '\\','/')/wf_test.db"
$env:AVATAR_DIR   = "$env:TEMP\wf_avatars"
python -m pytest tests/test_workflows.py
```

---

## 5.3 Classification of Automated Tests (Evidence-Based)

| Category | Test Files Covering This Category |
| :--- | :--- |
| **1. Unit Testing** | `test_timezone_consistency.py` (`parse_ist_outpass_datetime`, `ist_to_utc_naive`, `is_legacy_ist_authorization`), `test_offline_sync_security.py` (`_to_utc_iso`, `_parse_utc_naive`, `_validate_state_transition`), `test_offline_sync.js`, `test_offline_auth_security.js` |
| **2. Integration Testing** | `test_workflows.py` (`TestClient` HTTP -> FastAPI -> SQLAlchemy), `test_document_storage.py` (subprocess `lifespan` + `create_outpass`/`view_outpass_document`), `test_department_setup.py`, `test_provisioning_and_gate_demo.py` |
| **3. Functional Testing** | `test_workflows.py` (out-pass, review, HOD sanction, parent verification, headcount, CSVs), `test_department_setup.py`, `test_provisioning_and_gate_demo.py` |
| **4. Authentication Testing** | `test_workflows.py` (`test_student_login`, `test_invalid_login`), `test_ui_redesign.py` (5-role login checks) |
| **5. Authorization / Security Testing** | `test_offline_sync_security.py` (3-way identity, student/HOD 403), `test_document_storage.py` (faculty dept 403, secret non-leakage, no public upload mount), `test_department_setup.py` (student 307 redirect), `test_workflows.py` (#3) |
| **6. QR Verification Testing** | `test_provisioning_and_gate_demo.py` (`STU-QR-...` token + PNG), `test_timezone_consistency.py` (`gate_lookup` & `student_dashboard` auth priority), `test_workflows.py` (#8–#10, #12) |
| **7. Offline Sync Testing** | `test_offline_sync_security.py`, `test_offline_sync.js`, `test_offline_auth_security.js`, `test_workflows.py` (#15, #21–#27) |
| **8. Database Testing** | All 5 standalone Python files (in-memory SQLite ORM, FKs, rollback) + `test_workflows.py` |
| **9. UI Testing** | `test_ui_redesign.py`, `test_department_setup.py` (`#new-user-department` `<option>` check), `test_provisioning_and_gate_demo.py` (required attrs & prod demo pill suppression), `test_offline_auth_security.js` (`scanner.js` DOM rendering) |
| **10. Regression Testing** | Full re-execution of the 7 isolated Python/Node suites after each code change |

---

## 5.4 Test-Case Matrix

> **Audit Reporting Rule:** Because this documentation was produced during a strictly read-only audit, **no test suites were executed in this audit turn**. Status below accurately states `NOT EXECUTED (read-only audit)`.

| Test Case ID | Feature | Preconditions | Steps & Input | Expected Result | File / Line Evidence | Status in This Audit |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| TC-DOC-01 | Document validation | Student in `CSE`, `local` storage | Upload `.exe`, empty, bad signature, >5MB PDF | HTTP `400`, `upload_dir` remains empty | `test_document_storage.py:192-205` | NOT EXECUTED (read-only audit) |
| TC-DOC-02 | Prod storage guard | `APP_ENV=production` | Start `lifespan` with `local` (opt-in false/unset) vs `true` | Fails before DDL unless opt-in=`true` | `test_document_storage.py:279-313` | NOT EXECUTED (read-only audit) |
| TC-DOC-03 | R2 stream & rollback | Mock `FakeS3Client`, commit fail | Upload PDF, stream download, then fail `db.commit` | Streams chunks, closes body, rollback deletes only new R2 key | `test_document_storage.py:337-481` | NOT EXECUTED (read-only audit) |
| TC-DEPT-01 | Dept idempotency | Empty & custom DB | Call `ensure_default_departments` twice | Creates `CSE`/`IT`/`ECE`/`EEE`; preserves `CSE`/`ece`/`MECH` | `test_department_setup.py:38-119` | NOT EXECUTED (read-only audit) |
| TC-DEPT-02 | Admin dept dropdown | Seeded depts, Admin & Student | Guard checks student; `admin_dashboard` renders `<select>` | Student gets `307`; `<option>` for all 4 depts rendered | `test_department_setup.py:169-215` | NOT EXECUTED (read-only audit) |
| TC-PROV-01 | Student roll/dept enforcement | `ADMIN`, `CSE` dept | `create_user` with `role=STUDENT` & blank roll/dept | HTTP `400`, zero `User`/`StudentProfile` rows added | `test_provisioning_and_gate_demo.py:63-118` | NOT EXECUTED (read-only audit) |
| TC-PROV-02 | Prod demo pills hidden | `SECURITY` user | Render `security_dashboard` with `APP_ENV=production` | `"Demo Scanner Keystrokes:"` absent; `#reader`/`#manual-scan-input` present | `test_provisioning_and_gate_demo.py:193-217` | NOT EXECUTED (read-only audit) |
| TC-TZ-01 | IST->UTC boundaries | Pass `15:00-17:30` IST | HOD approves; evaluate around `09:00` & `12:00` UTC | `NOT_YET_VALID` -> `APPROVED_VALID` -> `EXPIRED` | `test_timezone_consistency.py:114-187` | NOT EXECUTED (read-only audit) |
| TC-TZ-02 | Legacy IST compat | Naive IST vs UTC DB rows | Check `is_legacy_ist_authorization` & `_serialize_authorization` | Displays legacy IST without +5:30 double-shift | `test_timezone_consistency.py:262-393` | NOT EXECUTED (read-only audit) |
| TC-SEC-01 | Online/offline 3-way check | `INSIDE` student + auth | Submit with `identity_confirmed=False` | HTTP `400` (`MOVEMENT DENIED` / `SYNC REJECTED`), 0 DB writes | `test_offline_sync_security.py:301-414` | NOT EXECUTED (read-only audit) |
| TC-SEC-02 | Offline emergency sync | `SECURITY`, student, HOD | Submit emergency sync with blank reason / `ENTRY` / valid `EXIT` | Blank/`ENTRY` -> `400`; valid `EXIT` -> `OUTSIDE`, HOD notified | `test_offline_sync_security.py:417-520` | NOT EXECUTED (read-only audit) |
| TC-JS-01 | Queue preservation | Mock `fetch` throws/rejects | Run `OfflineSyncManager.syncPendingQueue()` | Queue retains pending items, badge stays `"1 Pending Sync"` | `test_offline_sync.js:132-165` | NOT EXECUTED (read-only audit) |
| TC-JS-02 | Button matrix & mixed sync | `scanner.js` VM + `OfflineSyncManager` | Render `INSIDE`/`OUTSIDE`/`UNKNOWN`, sync `{synced_ids, flagged_ids, errors}` | Identity box unchecked; `synced_ids` updates cache; `flagged_ids` dropped safely | `test_offline_auth_security.js:141-449` | NOT EXECUTED (read-only audit) |
| TC-WF-01 | E2E workflows & UI | Live server / `pytest`+`httpx` | Run `test_workflows.py` (27 tests) + `test_ui_redesign.py` | Full login, out-pass, gate, CSV, UI checks succeed | `tests/test_workflows.py`, `test_ui_redesign.py` | NOT EXECUTED (requires extra tools/server) |

---

## 5.5 Manual Testing Still Required by a Person
1. Webcam QR scanning of Student ID QR & Out-Pass `AUTH-...` QR using `html5-qrcode` over HTTPS (or `http://127.0.0.1:8000`).
2. Physical USB 2D barcode scanner trigger input into `#manual-scan-input`.
3. Browser DevTools `Offline` mode -> queue movement -> inspect `localStorage` -> reconnect -> `Sync Offline Queue`.
4. Live Render + TiDB deployment smoke test (cold start, bootstrap admin login, student provisioning into `ECE`/`EEE`, PDF upload & view).

### Practical Guide & Checklist for Testing Team
- **Learning Order:** `test_offline_sync.js` -> `test_department_setup.py` -> `test_provisioning_and_gate_demo.py` -> `test_timezone_consistency.py` -> `test_offline_sync_security.py` -> `test_document_storage.py` -> `test_offline_auth_security.js` -> `test_workflows.py`.
- **Debugging Failures:** Inspect assertion line number; check whether a `mock.patch` target moved; for `test_document_storage.py` subprocess failures, print `r.stdout` & `r.stderr`.
- **Checklist:**
  - [ ] Ran all 5 isolated Python tests and both Node.js tests.
  - [ ] Confirmed `campus_management.db` was never overwritten by test fixtures.
  - [ ] Documented manual webcam, barcode scanner, and Render/TiDB verification separately from mocked suites.
