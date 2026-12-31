# 1. Complete Project Overview

## 1.1 What This Project Is
The **Smart College Entry & Exit Portal** (`Smart College Entry & Exit Management System`) is a multi-role web application designed for college campuses to digitally manage student campus movement (entry, approved exit, re-entry, and emergency exit) alongside class headcount verification.

### Academic Context vs. Demo Identity
- **Academic Project:** Developed as a B.Tech Major Project divided into four team functions: Frontend Development, Backend Development, Testing, and Frontend–Backend Integration.
- **Simulated Campus Identity Inside the App:** The configuration defaults (`app/config.py:218-219`, `app/templates/base.html:48`, `app/seed_data.py:20`) use a placeholder institution name — **"Apex Institute of Technology & Science" (`AITS-ENG-HYD`)** operating in **Hyderabad, India (`Asia/Kolkata`, IST)** — along with demonstration accounts (`admin`, `hod_cse`, `hod_backup`, `incharge_cse`, `incharge_backup`, `security_main`, `student1`, `student2`, `student3`). In production (`APP_ENV=production`), demo seeding and quick-fill controls are automatically disabled so real campus administrators bootstrap and provision real users.

---

## 1.2 Why It Was Developed & Problem Statement

### How the Traditional Campus Process Works
1. A student needing to leave campus during college hours writes a paper out-pass slip.
2. The Class In-Charge or Faculty advisor reviews the slip, optionally calls a parent on a personal phone without a centralized log, and signs the slip.
3. The Head of Department (HOD) countersigns the slip if available in their office.
4. At the main gate, the student displays a physical ID card and hands over the paper slip to the security guard.
5. The guard manually writes the student's roll number, exit time, and return time in a bound physical register.

### Problems in the Traditional Process
- **Easy Forgery & Reuse:** Paper slips can be photocopied, edited, or shown multiple times at different gate shifts.
- **No Time-Window Enforcement:** Paper passes lack automatic checks for "not yet valid" vs. "expired" timings.
- **Zero Physical-Identity Enforcement Audit:** Guards have no digital checklist tying the physical student, ID card, and registered photo together.
- **Approver Bottlenecks:** If the primary HOD is absent, requests stall; emergencies lack instant escalation notifications.
- **Internet Outages at the Gate:** Purely cloud-dependent gate apps become unusable when Wi-Fi/cellular coverage drops near campus gates.
- **Slow Attendance Reconciliation & Auditing:** Detecting whether missing students in a classroom exited campus legally or remained inside campus requires manual cross-checking.

### How the Proposed System Solves Them
- **Two-QR Security Architecture:**
  - **Permanent Digital Student ID QR (`STU-QR-<ROLL>-<HEX12>`):** Identifies the student (`app/qr_service.py:9-12`) and displays current `INSIDE`/`OUTSIDE` status, but **cannot** authorize campus `EXIT` on its own.
  - **Single-Use Out-Pass Authorization QR (`AUTH-<OUTPASS_ID>-<HEX8>`):** Generated upon HOD sanction (`app/routers/hod_routes.py:177`), valid only within a strict IST-to-UTC time window (`valid_from` starts 30 minutes before requested exit time), owned exclusively by that student, and marked `is_used=True` immediately upon `EXIT`.
- **Two-Tier Approval with Backup Delegation & Parent Log:** Class In-Charges record parent phone call outcomes (`VERIFIED`, `REJECTED_BY_PARENT`, `UNREACHABLE`) and review private supporting documents before forwarding to the HOD (or Backup HOD). Emergency requests alert both In-Charge and HOD immediately.
- **Mandatory 3-Way Gate Verification & State Machine:** Security guards must explicitly confirm card-photo-face match (`identity_confirmed=True`) before any `ENTRY`, `EXIT`, or `RE_ENTRY` button unlocks, and the backend enforces legal transitions (`UNKNOWN -> ENTRY -> INSIDE -> EXIT -> OUTSIDE -> RE_ENTRY -> INSIDE`).
- **Offline Gate Continuity + Post-Sync Conflict Flagging:** `OfflineSyncManager` (`app/static/js/offline_sync.js`) caches active passes and student directory in browser `localStorage`, blocks duplicate offline `EXIT` queuing, preserves confirmed status until sync, and flags post-sync anomalies (e.g., already-used or cancelled pass) to the HOD.
- **Headcount Cross-Checking & Audit Trail:** Faculty log classroom headcounts showing discrepancies against enrolled students and how many students are officially `OUTSIDE` on approved out-passes; every key action writes to `audit_logs`.

---

## 1.3 Main Objectives & Features

### Objectives
1. Digitize the end-to-end student out-pass request, review, parent verification, and HOD sanction pipeline.
2. Separate student identity (`STU-QR-...`) from single-use time-bounded exit authorization (`AUTH-...`).
3. Ensure uninterrupted gate verification during offline periods without weakening post-sync authorization rules.
4. Provide private, authenticated storage for supporting medical/personal documents.
5. Maintain tamper-evident movement records, administrative corrections, and downloadable CSV reports.

### Feature Status Summary (Verified Against Source)
- **IMPLEMENTED AND VERIFIED:** Cookie-session login/logout, 5-role RBAC, Admin user provisioning (with strict student roll & department validation), idempotent 4-department bootstrap (`CSE`, `IT`, `ECE`, `EEE`), Digital ID + dynamic Base64 QRs, Normal & Emergency out-passes, <= 5 MB magic-byte private document uploads (local or R2 + `ALLOW_EPHEMERAL_LOCAL_STORAGE`), parent call log, HOD/Backup HOD sanctioning, IST<->UTC conversion, camera/hardware/manual gate scanning, mandatory 3-way identity check, state-transition enforcement, offline queue/cache/conflict sync, in-portal notifications, headcount logs, Admin status corrections, and 4 CSV exports.
- **PARTIALLY IMPLEMENTED:** Student UI `FORWARDED_TO_HOD` timeline badge, HOD CSV `?dept_id=` query parameter in `hod_dashboard.html`, Admin `RE_ENTRY` badge text & approver modal reset/filtering, offline Emergency `supervisor_note` retention, `scanner.js` dark-mode styling, and initial page-load notification count polling.
- **NOT FOUND:** Self-service user registration, runtime department/class creation UI, automated email/SMS alerts, multi-day overnight out-passes (`return_date`), profile editing UI.

---

## 1.4 Scope, Limitations, and Future Improvements

- **Scope:** Single-institution portal supporting 5 distinct roles across web desktop and mobile browsers, local SQLite development, and cloud TiDB + Render Free deployment.
- **Limitations:**
  1. **Same-Day Out-Passes Only:** `expected_return_time` pairs with `exit_date` (`app/routers/student_routes.py:281-290`), rejecting overnight return times earlier than `exit_time`.
  2. **In-Portal Alerts Only:** Notifications live in the database `notifications` table; no SMTP email or SMS API is integrated, and Forgot Password logs an audit entry for manual Admin handling (`app/routers/auth_routes.py:171-181`).
  3. **Fixed Student Modal Defaults:** Admin user creation hardcodes `year_of_study="3rd Year"` and leaves `class_id=None` (`app/routers/admin_routes.py:418-420`).
  4. **Ephemeral Render Local Filesystem:** Without Cloudflare R2 (`ALLOW_EPHEMERAL_LOCAL_STORAGE=true`), uploaded PDFs/images live on Render's temporary disk and disappear on restart/redeploy (`README.md:124-125`). (Student ID QR scanning still works across restarts because DB `qr_token` in TiDB renders dynamically via Base64.)
- **Future Improvements:** Add `return_date` for overnight passes; integrate SMTP/SMS OTP parent alerts; add Admin CRUD UI for departments, classes, and password resets; add explicit CSRF tokens and login rate limiting.

---

## 1.5 Complete User Roles & Interaction Map

| Role (`UserRole`) | Primary Dashboard | What They CAN Do | What They CANNOT Do |
| :--- | :--- | :--- | :--- |
| **Student** (`STUDENT`) | `/student/dashboard` | View Digital ID + `STU-QR-...`; view active `AUTH-...` QR; apply for Normal (<= 5 MB proof) & Emergency out-passes; cancel non-used passes; view tracking timeline, movements, notifications, closing-time reminder | Approve passes; access In-Charge, HOD, Security, or Admin portals; view other students' profiles or proof documents; alter campus `INSIDE`/`OUTSIDE` status |
| **Faculty / In-Charge** (`FACULTY`) | `/incharge/dashboard` | View emergency & pending passes for assigned departments; view/download private supporting proofs; record parent phone call outcome; recommend or decline passes; submit class headcount discrepancy entries; export department out-pass & headcount CSVs | Issue final exit `GateAuthorization` (HOD/Admin only); view documents/passes of unassigned departments; access Gate or Admin tools |
| **HOD / Backup HOD** (`HOD`) | `/hod/dashboard` | View emergency & recommended passes for assigned departments; sanction (generating single-use `GateAuthorization`) or reject passes; record Backup HOD approvals (`is_backup_approver=True`); monitor dept movements; export CSV reports | Provision users, edit closing-time settings, override gate statuses, or record physical gate movements |
| **Security Guard** (`SECURITY`) | `/gate/dashboard` | Scan `AUTH-...`, `STU-QR-...`, roll number, or username (camera, 2D USB scanner, or manual); confirm 3-way physical identity; record `ENTRY`, `EXIT`, `RE_ENTRY`; run online/offline Emergency Exits; refresh local sync cache; toggle offline mode & sync queue | Approve/reject out-passes; authorize `EXIT` without valid `AUTH-...` (except audited Emergency Exit); alter historical records |
| **Administrator** (`ADMIN`) | `/admin/dashboard` | View system-wide metrics; access all 5 dashboards; provision accounts & toggle user active state; assign Primary/Backup In-Charges & HODs per department; configure closing-time reminders; override campus status with mandatory reason (`MANUAL_CORRECTION`); view & export all 4 CSVs (including `audit_logs`) | Still bound by gate `EXIT` authorization & identity checks if using Gate Console |

### How Roles Interact
```text
Admin ──(provisions accounts & assigns dept approvers)──▶ Student, Faculty, HOD, Security
Student ──(submits pass + proof)──▶ Faculty In-Charge ──(parent check + recommend)──▶ HOD / Backup HOD
HOD ──(approves & issues AUTH-... token)──▶ Student (shows QR) ──▶ Security Guard (verifies & logs EXIT/RE_ENTRY)
Security (Emergency Exit / Offline Conflict) ──(high-priority alert)──▶ HOD & AuditLog ──▶ Admin Review
```
