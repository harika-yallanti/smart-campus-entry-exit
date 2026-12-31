# 3. Frontend Developer Guide

This guide explains every frontend file, template variable, CSS architecture, JavaScript controller, and browser storage key in `smart_campus_entry_exit`.

---

## 3.1 How HTML, CSS, JavaScript, and Jinja2 Work in This Project

- **Jinja2 Templates (`app/templates/*.html`):** Executed on the Python backend before HTML reaches the browser. Jinja syntax like `{{ user.full_name }}`, `{% for d in departments %}`, and `{{ latest_pass.created_at | format_datetime("%d-%b %I:%M %p") }}` injects live database records and IST-formatted dates directly into HTML.
- **CSS Custom Properties (`app/static/css/style.css`, `dashboard.css`):** Define colors once under `:root, [data-theme="light"]` and override them under `[data-theme="dark"]` (`style.css:9-172`).
- **Vanilla JavaScript (`app/static/js/*.js` + inline `<script>` blocks):** Handles modals, tabs, client-side validation, `fetch()` API calls, webcam QR scanning (`Html5Qrcode`), and offline `localStorage` caching/queuing without any frontend framework.

---

## 3.2 Complete Frontend File Reference

### 1. Shared Layout — `app/templates/base.html` (210 lines)
- **Purpose:** Master layout inherited by all 5 role dashboards (`{% extends "base.html" %}`). Defines blocks `title`, `extra_head`, `page_title`, `content`, and `extra_scripts`.
- **Anti-FOUC Theme Script (`L9-22`):** Runs synchronously before CSS paints, reading `localStorage.getItem("campus_theme")` or OS `prefers-color-scheme: dark` and applying `data-theme` to `<html>`.
- **Jinja2 Data Received:** `user` (`full_name`, `role.value`, `email`), optional `closing_reminder` / `closing_time`, `request.url.path` (highlights active Admin link).
- **Important DOM IDs:** `#live-portal-clock`, `#notif-badge-count`, `#notif-dropdown`, `#notif-list-container`, `#user-menu-dropdown`, `#closing-reminder-banner`, `#portal-sidebar`, `#toast-container`.
- **Loads:** Google Fonts CDN, `/static/css/style.css`, `/static/css/dashboard.css`, `/static/js/main.js`.

### 2. Login & Recovery — `login.html` (248 lines) & `forgot_password.html` (142 lines)
- **Standalone Structure:** Neither extends `base.html`; both include anti-FOUC script, fonts, stylesheets, theme toggle, `#toast-container`, and `/static/js/main.js`.
- **`login.html`:**
  - Receives `show_demo_quickfill` (`True` only in development when `ENABLE_DEMO_SEED` is enabled).
  - `#login-form` (`handleLogin(event)` at `L211-245`): sends `FormData` (`username_or_email`, `password`, `remember_me`) to `POST /api/auth/login`. Redirects to `data.redirect_url` after 800ms.
  - Functions: `togglePasswordVisibility()`, `quickFill(user, pwd)`, `handleLogin(e)`.
- **`forgot_password.html`:**
  - Form (`handleForgotSubmit(event)` at `L101-139`): sends `username_or_email`, `roll_or_emp_id`, `reason` to `POST /api/auth/forgot-password` -> toast -> redirect `/login`. (*Note:* L106 uses `.animate-spin` SVG class, which has no CSS `@keyframes spin` defined.)

### 3. Student Portal — `app/templates/student_dashboard.html` (729 lines)
- **Displays:** Active `AUTH-...` QR banner (`auth_qr_b64`, validity formatted via `| format_auth_datetime`), 4-step live approval timeline (`latest_pass`), Digital Student ID Card (`qr_b64`, `profile.photo_url` with `default.png` `onerror` fallback), pending passes table with Cancel button (`data-outpass-id`), movement feed, and history table.
- **Modals & Forms:**
  - `#modal-new-outpass` / `#form-new-outpass` (`submitOutPass(e)`): `exit_date` (`#input-exit-date`, initialized to IST via `Asia/Kolkata`), `exit_time`, `expected_return_time`, `reason_category`, `reason_details`, `document` (`.pdf,.png,.jpg,.jpeg`), `parent_contact_required`. Client check rejects `returnMins <= exitMins` before calling `POST /student/api/outpass`.
  - `#modal-emergency-outpass` / `#form-emergency-outpass` (`submitEmergencyOutPass(e)`): `reason_details` -> `POST /student/api/emergency-outpass`.
  - `cancelOutpass(outpassId)` -> `confirm()` -> `POST /student/api/cancel-outpass/${outpassId}`.
- **Key Functions:** `parseTimeMinutes24`, `formatTime12h`, `updateOutPassTimePreview`, `submitOutPass`, `submitEmergencyOutPass`, `cancelOutpass`.
- **Known UI Discrepancy (`PARTIALLY IMPLEMENTED`):** Timeline & pending badge checks lack explicit styling for `OutPassStatus.FORWARDED_TO_HOD` (which `student_routes.py:156` includes in `pending_passes`).

### 4. Faculty / Class In-Charge Portal — `app/templates/incharge_dashboard.html` (614 lines)
- **Displays:** Emergency requests queue, pending normal requests (with supporting proof link `/incharge/outpass/{{ p.id }}/document`), recent headcount entries, and reviewed history.
- **Modals & JS:**
  - `openParentModalFromButton(this)` (`data-outpass-id`, `data-student-name`, `data-parent-name`, `data-parent-phone`) -> `submitParentVerify` -> `POST /incharge/api/parent-verify/${id}`.
  - `openReviewModalFromButton(this)` (`data-action` `RECOMMEND`/`REJECT`) -> `submitReview` -> `POST /incharge/api/review/${id}`.
  - `#modal-headcount` -> `onClassSelected` sets hidden `#headcount-dept-id` (`data-dept`) and `#headcount-expected` (`data-enrolled`), `calcDiscrepancy` computes live delta, `submitHeadcountForm` calls `POST /incharge/api/headcount` and triggers `alert(data.warning)` on discrepancy.
- **Known Bugs (`PARTIALLY IMPLEMENTED`):** `#headcount-date` initializes via UTC `toISOString()` (`L461`) rather than IST; `RECOMMENDED` emergency items still render `Recommend` buttons (`L93-103`).

### 5. HOD Console — `app/templates/hod_dashboard.html` (336 lines)
- **Displays:** Backup HOD badge (`is_backup`), CSV export links, emergency & recommended sanction tables, department movement feed, `#modal-hod-decision` (`submitHODDecision` -> `POST /hod/api/decision/${id}`).
- **Known Bugs (`PARTIALLY IMPLEMENTED`):**
  1. CSV links (`L22, 25`) omit `?dept_id=`, causing HODs to export all departments (`report_routes.py:20,78`).
  2. Decision buttons (`L101, 104, 167, 170`) interpolate `full_name` inline inside single-quoted JS (`'{{ e.student.user.full_name }}'`), breaking on apostrophes.

### 6. Security Gate Console — `app/templates/security_dashboard.html` (271 lines)
- **External Script:** `https://unpkg.com/html5-qrcode@2.3.8/html5-qrcode.min.js` (`L8`).
- **Controls:** Gate status pill (`#gate-status-pill`), pending badge (`#pending-sync-badge`), `#btn-sync-now`, `#toggle-offline-btn`, `#reader` camera box, `#manual-scan-input` + `Verify`, conditional `{% if show_demo_scanner %}` demo keystrokes (`L64-75`), `Refresh Cache`, `#student-verification-container`, `#modal-emergency-exit` (`submitEmergencyExitForm` -> online `/gate/api/emergency-offline-exit` or offline `OfflineSyncManager.queueOfflineMovement`).
- **Known Discrepancy:** Offline emergency queue call (`L228-244`) omits `supervisor_note` from `offlineRecord`.

### 7. Admin Console — `app/templates/admin_dashboard.html` (1025 lines)
- **6 Tabs (`switchAdminTab`):** `users` (filterable `#users-table` + `toggleUserStatus`), `movements` (filterable `#movements-table`), `approvers` (`openApproverConfigModalFromButton`), `closing` (`submitClosingTime`), `audit` (`audit_logs` + `/reports/audit/csv`), `reports` (4 CSV links).
- **3 Modals:**
  - `#modal-correct-movement` -> `POST /admin/api/correct-movement`
  - `#modal-add-user` -> `onRoleChanged(role)` dynamically requires `#new-user-department` and `#new-user-roll-number` only for `STUDENT`; `submitAddUser(e)` validates and surfaces `data.message || data.detail` from `POST /admin/api/users/create`.
  - `#modal-config-approvers` -> `POST /admin/api/assign-approvers`.
- **Known Bugs:** `openApproverConfigModal()` (`L904-907`) does not clear `<select>` elements for `null` approvers; movement table (`L307-311`) renders `RE_ENTRY` as `↑ EXIT`; `submitApprovers` and `submitClosingTime` ignore `data.message` on error.

### 8. Shared, Scanner & Offline JS (`app/static/js/`)
- **`main.js` (228L):** `toggleTheme()`, `toggleSidebar()`, `toggleNotificationsDropdown()`, `loadNotifications()` (`GET /api/notifications`), `markAllNotificationsRead()`, `toggleUserMenu()`, `showToast()`, `openModal()`/`closeModal()`, `dismissReminder()`, `updateLiveClock()`, `escapeHtml()`. (*Note:* `loadNotifications()` is not called on `DOMContentLoaded`.)
- **`scanner.js` (411L):**
  - `performStudentLookup(query)`: if `OfflineSyncManager.isOffline()`, calls `lookupLocally()`; otherwise fetches `/gate/api/lookup` with offline catch fallback.
  - `renderStudentNotFound()`: builds DOM safely via `document.createElement` + `textContent` (`XSS`-safe).
  - `updateMovementButtonsState()`: enables `#btn-record-entry` (`UNKNOWN`/`VERIFICATION_REQUIRED`), `#btn-record-exit` (`INSIDE && is_exit_permitted`), `#btn-record-reentry` (`OUTSIDE`) ONLY when `#check-identity-confirmed.checked === true`.
  - `submitGateMovement(movementType)`: validates `#check-identity-confirmed`, exact `auth_code` (`scanned_auth_code || auth.auth_code`) for `EXIT`, blocks duplicate queued `EXIT` offline, and posts `FormData` online to `/gate/api/record-movement`.
  - `initCameraScanner()`: starts `Html5Qrcode("reader")` at `10 fps`, `qrbox: 220x220`.
- **`offline_sync.js` (417L):** `OfflineSyncManager` managing `localStorage` keys (`gate_authorizations_cache`, `gate_students_cache`, `gate_cache_synced_at`, `pending_offline_sync`, unused `recent_offline_conflicts`), `parseUtcDate()`, `getPendingOfflineMovement()`, `isAuthQueuedOffline()`, `queueOfflineMovement()`, `syncPendingQueue()` (JSON batch -> `synced_ids` updates student cache & prunes auth cache; `flagged_ids` drops conflict from queue without mutating confirmed status; `errors` preserved for retry), and `lookupLocally()`.

### 9. Stylesheets (`style.css` 1611L & `dashboard.css` 379L)
- **Breakpoints:** `@media (max-width: 1024px)` (`style.css:853`, stacks `.grid-2` and `.grid-sidebar-layout`); `@media (max-width: 900px)` (`style.css:785` mobile sidebar drawer; `dashboard.css:264` vertical login split).
- **Unused CSS:** `.grid-3` (`style.css:833`), `--bg-card-hover` (`style.css:26,108`).

---

## 3.3 Practical Learning Path, Demo & Debugging

1. **Recommended Learning Order:** `base.html` -> `style.css` (`:root` + `[data-theme="dark"]`) -> `main.js` -> `login.html` -> `student_dashboard.html` -> `incharge_dashboard.html` & `hod_dashboard.html` -> `security_dashboard.html` -> `scanner.js` & `offline_sync.js` -> `admin_dashboard.html`.
2. **Practical Feature to Demonstrate:** Scan a QR or toggle dark mode / `Simulate Offline` on `/gate/dashboard`, show `#btn-record-exit` locked until `#check-identity-confirmed` is ticked, and show `#pending-sync-badge` updating in real time.
3. **Debugging Frontend Issues:**
   - Syntax check JS: `node --check app/static/js/scanner.js`
   - Run DOM/VM JS unit tests: `node tests/test_offline_sync.js` and `node tests/test_offline_auth_security.js`
   - Inspect Chrome DevTools → **Console** (JS errors), **Network** (HTTP status + `FormData`), **Application → Local Storage** (`campus_theme`, `pending_offline_sync`).

### Frontend Team Checklist
- [ ] Every `<input>`/`<select>` `name=` attribute matches the backend `Form(...)` parameter.
- [ ] Untrusted strings rendered via JS use `escapeHtml()` or `textContent`.
- [ ] Tested in both light & dark themes and at `<= 900px` mobile width.
- [ ] `node --check` passes for all modified `.js` files.
- [ ] Production flags (`show_demo_quickfill`, `show_demo_scanner`) are never bypassed in HTML.
