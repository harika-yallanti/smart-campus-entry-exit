# 6. Frontend–Backend Integration Guide

This guide traces the exact execution paths linking HTML/JS inputs to FastAPI routes, SQLAlchemy models, and browser UI updates.

---

## 6.1 End-to-End Execution Path Traces (Verified in Source)

1. **Login:**
   User fills `#username_or_email` & `#password` in `app/templates/login.html` → `handleLogin(e)` (`L211`) POSTs `FormData` to `/api/auth/login` → `login_api()` (`auth_routes.py:50`) validates via `verify_password()` & `is_active` → inserts `UserSession`, sets `campus_session_token` cookie, returns `{success: true, redirect_url}` → JS sets `window.location.href = data.redirect_url`.
2. **Student Digital ID & QR Display:**
   Browser navigates to `GET /student/dashboard` → `require_roles([UserRole.STUDENT])` validates session → `student_dashboard()` (`student_routes.py:93`) loads `StudentProfile`, calls `generate_qr_code_base64(profile.qr_token)` (`qr_service.py:40`) and `active_auth` → renders `student_dashboard.html` `<img src="{{ qr_b64 }}">`.
3. **Out-Pass Submission:**
   Student submits `#form-new-outpass` (`student_dashboard.html:465`) → `submitOutPass(e)` checks `returnMins > exitMins`, POSTs multipart `FormData` (with optional `document`) to `/student/api/outpass` → `create_outpass()` (`student_routes.py:219`) parses IST via `parse_ist_outpass_datetime()`, checks file size/magic bytes, saves via `save_supporting_document()`, inserts `OutPassRequest` (`PENDING`), notifies `dept.primary_incharge_id`, returns JSON → JS calls `showToast` and `window.location.reload()`.
4. **Faculty Review, Parent Check & Proof Download:**
   In-Charge clicks `View Proof` (`incharge_dashboard.html:169`) → `GET /incharge/outpass/{id}/document` (`incharge_routes.py:86`) checks assigned department & streams private file (`nosniff`). Clicking `Recommend` opens `#modal-review-outpass` → `submitReview()` POSTs `outpass_id`, `recommendation="RECOMMEND"`, `remarks` to `/incharge/api/review/{id}` → `review_outpass()` updates status to `RECOMMENDED` and notifies student + HOD.
5. **HOD Approval & Token Issuance:**
   HOD clicks `Approve` (`hod_dashboard.html:167`) → `submitHODDecision()` POSTs `decision="APPROVED"`, `remarks`, `is_backup_action` to `/hod/api/decision/{id}` → `hod_decision()` (`hod_routes.py:102`) converts IST (`-30m` buffer, `+4h` fallback) to naive UTC via `ist_to_utc_naive()`, creates `GateAuthorization` (`AUTH-{id}-{HEX8}`), sets `APPROVED`, notifies student.
6. **QR Verification (`AUTH-...` or `STU-QR-...`) & Gate `EXIT`:**
   Guard scans code via `#reader` (`Html5Qrcode`) or `#manual-scan-input` (`security_dashboard.html`) → `performStudentLookup()` (`scanner.js:20`) calls `GET /gate/api/lookup?query=...` → `gate_lookup()` (`gate_routes.py:149`) checks `GateAuthorization.auth_code` first else `qr_token`/`roll_number`/`username`, runs `_evaluate_authorization_status()`, returns JSON → `renderStudentCard()` displays student & **unchecked** `#check-identity-confirmed`. After guard checks box, `submitGateMovement("EXIT")` POSTs `student_id`, `movement_type="EXIT"`, `identity_confirmed="true"`, `auth_code` to `/gate/api/record-movement` → `record_movement()` verifies state (`INSIDE`), ownership, and UTC window, marks `auth.is_used=True`, `outpass.status=USED`, `student.current_campus_status=OUTSIDE`, inserts `GateMovementRecord`.
7. **Gate `ENTRY` & `RE_ENTRY`:**
   Same `submitGateMovement("ENTRY" | "RE_ENTRY")` without `auth_code` → `record_movement()` checks `_validate_state_transition()` (`UNKNOWN`/`VERIFICATION_REQUIRED -> INSIDE` for `ENTRY`; `OUTSIDE -> INSIDE` for `RE_ENTRY`).
8. **Offline Operation & Batch Sync:**
   When `OfflineSyncManager.isOffline()` is true, `performStudentLookup()` runs `lookupLocally()` over `localStorage` caches populated by `GET /gate/api/sync-cache`; `submitGateMovement()` appends to `localStorage["pending_offline_sync"]` without changing `stu.current_status`, rendering `PENDING OFFLINE EXIT`. Clicking `Sync Offline Queue` runs `syncPendingQueue()` (`offline_sync.js:173`), POSTing JSON `{batch_id, records}` to `/gate/api/sync-offline-records` (`gate_routes.py:551`), which returns `synced_ids`, `flagged_ids`, `errors`, `conflicts` for selective queue/cache reconciliation.
9. **Admin Operations:**
   `admin_dashboard.html` forms call `POST /admin/api/users/create`, `POST /admin/api/assign-approvers`, `POST /admin/api/update-closing-time`, `POST /admin/api/correct-movement`, `POST /admin/api/users/toggle-status/{id}`, plus `<a href="/reports/*/csv">` downloads.

---

## 6.2 Complete Route-to-Template Contract Table

| Frontend Caller | HTTP Method & Route | Request Content-Type & Exact Field Names | Backend Response Shape | Frontend Action on Success / Error |
| :--- | :--- | :--- | :--- | :--- |
| `login.html` (`handleLogin`) | `POST /api/auth/login` | `FormData`: `username_or_email`, `password`, `remember_me` | `{success, role, redirect_url, full_name}` | Toast + redirect `redirect_url` / error toast |
| `forgot_password.html` (`handleForgotSubmit`) | `POST /api/auth/forgot-password` | `FormData`: `username_or_email`, `roll_or_emp_id`, `reason` | `{success, message}` | Toast + redirect `/login` |
| `main.js` (`loadNotifications`) | `GET /api/notifications` | Cookie session | `{unread_count, notifications[]}` | Renders dropdown + unread badge |
| `main.js` (`markAllNotificationsRead`) | `POST /api/notifications/mark-read` | Cookie session | `{success}` | Hides badge, refreshes list |
| `student_dashboard.html` (`submitOutPass`) | `POST /student/api/outpass` | Multipart `FormData`: `exit_date`, `exit_time`, `expected_return_time`, `reason_category`, `reason_details`, `document`, `parent_contact_required` | `{success, message, request_number}` | Toast, close modal, `reload()` / error toast |
| `student_dashboard.html` (`submitEmergencyOutPass`) | `POST /student/api/emergency-outpass` | `FormData`: `reason_details` | `{success, message, request_number}` | Toast, close modal, `reload()` |
| `student_dashboard.html` (`cancelOutpass`) | `POST /student/api/cancel-outpass/{id}` | Path `outpass_id` | `{success, message}` | Toast, `reload()` |
| `incharge_dashboard.html` (`<a>`) | `GET /incharge/outpass/{id}/document` | Path `outpass_id` | Binary `FileResponse` / `StreamingResponse` | Opens PDF/image inline in new tab |
| `incharge_dashboard.html` (`submitReview`) | `POST /incharge/api/review/{id}` | `FormData`: `outpass_id`, `recommendation`, `remarks` | `{success, message}` | Toast, close modal, `reload()` |
| `incharge_dashboard.html` (`submitParentVerify`) | `POST /incharge/api/parent-verify/{id}` | `FormData`: `outpass_id`, `outcome`, `notes` | `{success, message, outcome, timestamp}` | Toast, close modal, `reload()` |
| `incharge_dashboard.html` (`submitHeadcountForm`) | `POST /incharge/api/headcount` | `FormData`: `class_id`, `department_id`, `record_date`, `period_time`, `expected_count`, `actual_count`, `notes` | `{success, message, discrepancy, outside_with_pass, warning}` | Toast + `alert(warning)` if flagged, `reload()` |
| `hod_dashboard.html` (`submitHODDecision`) | `POST /hod/api/decision/{id}` | `FormData`: `outpass_id`, `decision`, `remarks`, `is_backup_action` | `{success, message}` | Toast, close modal, `reload()` |
| `scanner.js` (`performStudentLookup`) | `GET /gate/api/lookup` | Query: `query` | `{success, lookup_type, scanned_auth_code, student, authorization, auth_status, auth_message, is_exit_permitted}` | `renderStudentCard()` / `renderStudentNotFound()` |
| `scanner.js` (`submitGateMovement`) | `POST /gate/api/record-movement` | `FormData`: `student_id`, `movement_type`, `gate_name`, `identity_confirmed`, optional `auth_code` | `{success, message, movement_id, new_status, timestamp}` | Toast, card update, `reload()` |
| `security_dashboard.html` (`submitEmergencyExitForm`) | `POST /gate/api/emergency-offline-exit` | `FormData`: `roll_number`, `emergency_reason`, `supervisor_note`, `gate_name` | `{success, message, record_id, timestamp}` | Toast, close modal, `reload()` |
| `offline_sync.js` (`refreshGateCache`) | `GET /gate/api/sync-cache` | Cookie session | `{success, synced_at, active_authorizations, student_directory}` | Updates `localStorage` caches |
| `offline_sync.js` (`syncPendingQueue`) | `POST /gate/api/sync-offline-records` | JSON: `{batch_id, records[]}` | `{success, message, synced_count, conflict_count, duplicate_count, errors, conflicts, synced_ids, flagged_ids}` | Updates queue & caches, alerts conflicts, `reload()` |
| `admin_dashboard.html` (`submitAddUser`) | `POST /admin/api/users/create` | `FormData`: `username`, `role`, `full_name`, `email`, `password`, `phone`, `department_id`, `roll_number`, `parent_name`, `parent_phone` | `{success, message}` (or `{detail}` on `422`) | Toast, close modal, `reload()` / parses `message \|\| detail` |
| `admin_dashboard.html` (`submitApprovers`, `submitClosingTime`, `submitMovementCorrection`, `toggleUserStatus`) | `POST /admin/api/*` | `FormData` (or path ID for toggle) | `{success, message, ...}` | Toast, `reload()` |

---

## 6.3 Integration Mismatches Found & Team Contract Rules

1. **Identified Integration Mismatches (`PARTIALLY IMPLEMENTED`):**
   - `hod_dashboard.html` CSV links omit `?dept_id=`, bypassing `report_routes.py` department filtering.
   - `security_dashboard.html` offline emergency exit drops `supervisor_note` when queuing into `OfflineSyncManager`.
   - `offline_sync.js:lookupLocally()` supplies placeholder strings (`"Enrolled"`, `"3rd Year"`, `"CACHED-PASS"`) because `/gate/api/sync-cache` omits class/year/outpass number.
   - `admin_dashboard.html` displays `RE_ENTRY` movements as `↑ EXIT` (`L307-311`) and has stale dropdown state in `openApproverConfigModal` (`L904-907`).
   - `submitApprovers` (`L938`) and `submitClosingTime` (`L891`) ignore `data.message` from backend JSON error responses.
2. **How Team Must Agree on Contracts Before Coding:** Freeze `(1)` URL + HTTP method, `(2)` exact field names & JSON/FormData encoding, `(3)` uniform `{success: false, message: "..."}` errors, `(4)` UTC `'Z'` wire timestamps, and `(5)` exact `TemplateResponse` context keys.
3. **Practical Integration Demo & Checklist:**
   - **Demo:** Trigger `/gate/api/sync-cache`, toggle offline, scan & queue an `EXIT`, inspect `localStorage`, run `/gate/api/sync-offline-records`, and verify DB + UI transition.
   - **Checklist:**
     - [ ] Every HTML form field `name` and JS `FormData`/`JSON` key matches backend parameter names.
     - [ ] Every JS error handler displays `data.message || data.detail` instead of generic strings.
     - [ ] All cross-browser date transfers use UTC `'Z'` (`_to_utc_iso` -> `parseUtcDate`).
