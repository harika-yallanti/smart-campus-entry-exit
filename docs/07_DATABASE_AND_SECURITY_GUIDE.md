# 7. Database and Security Guide

## 7.1 How SQLAlchemy Maps Models & Connects to SQLite / TiDB

- **ORM Mapping (`app/models.py`):** Every Python class inherits from `Base` (`app/database.py:25`), declaring `__tablename__`, `Column(...)`, `ForeignKey(...)`, and Python `relationship(...)`. `Base.metadata.create_all(bind=engine)` (`app/main.py:36`) creates missing tables at startup without dropping existing rows.
- **SQLite vs. TiDB Cloud Connection (`app/database.py:7-21`, `app/config.py:57-157`):**
  - **Local Default (`DATABASE_URL` unset):** `sqlite:///<BASE_DIR>/campus_management.db` with `check_same_thread=False`.
  - **Production TiDB Cloud (`mysql://` normalized to `mysql+pymysql://`):** Verified TLS (`ssl.CERT_REQUIRED`, `check_hostname=True`), `pool_pre_ping=True`, `pool_recycle=280`, `pool_size=5`, `max_overflow=5`.

---

## 7.2 Complete Database Schema (All 13 Tables Verified in `app/models.py`)

### Enums (`app/models.py:10-46`)
- `UserRole`: `STUDENT`, `FACULTY`, `HOD`, `SECURITY`, `ADMIN`
- `CampusStatus`: `INSIDE`, `OUTSIDE`, `UNKNOWN`, `VERIFICATION_REQUIRED`
- `OutPassStatus`: `PENDING`, `RECOMMENDED`, `FORWARDED_TO_HOD`, `APPROVED`, `REJECTED`, `CANCELLED`, `EXPIRED`, `USED`
- `MovementType`: `ENTRY`, `EXIT`, `RE_ENTRY`
- `RecordSource`: `ONLINE`, `OFFLINE_SYNC`, `MANUAL_CORRECTION`, `EMERGENCY_EXIT`

### Tables, Keys, Indexes, Relationships & Access Map

| Table (`Model`) | PK | Columns, Data Types & Constraints | Foreign Keys | Unique / Indexes | Read / Write Modules |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `users` (`User`) | `id` | `username` `String(50)` NN, `email` `String(100)` NN, `hashed_password` `String(255)` NN, `full_name` `String(100)` NN, `phone` `String(20)`, `role` `SQLEnum(UserRole)` NN, `is_active` `Boolean`, `created_at`, `updated_at` | None | `username` (U, idx), `email` (U, idx) | R: all routers, `auth.py` / W: `admin_routes`, `seed_data` |
| `user_sessions` (`UserSession`) | `id` | `session_token` `String(128)` NN, `ip_address` `String(45)`, `user_agent` `String(255)`, `created_at`, `expires_at` `DateTime` NN, `is_active` `Boolean` | `user_id -> users.id` (`CASCADE`, NN) | `session_token` (U, idx) | R/W: `auth.py` |
| `departments` (`Department`) | `id` | `code` `String(20)` NN, `name` `String(100)` NN, `description` `String(255)` | `primary_incharge_id`, `backup_incharge_id`, `primary_hod_id`, `backup_hod_id -> users.id` | `code` (U) | R: all role routers / W: `seed_data`, `admin_routes` |
| `classes` (`CollegeClass`) | `id` | `name` `String(50)` NN, `year_level` `String(20)` NN, `section` `String(10)`, `total_enrolled` Int (def 60) | `department_id -> departments.id` NN | `id` | R: `admin`, `incharge` / W: `seed_data` |
| `student_profiles` (`StudentProfile`) | `id` | `roll_number` `String(30)` NN, `year_of_study` `String(20)`, `photo_url` `String(255)`, `qr_token` `String(128)` NN, `current_campus_status` `SQLEnum`, `latest_movement_id` Int, `parent_name` `String(100)` NN, `parent_phone` `String(20)` NN, `parent_email` `String(100)`, `address` `Text`, `is_hostelite` `Boolean`, `emergency_contact` `String(20)` | `user_id -> users.id` (`CASCADE`, U, NN), `department_id -> departments.id` NN, `class_id -> classes.id` | `roll_number` (U, idx), `qr_token` (U, idx) | R: all routers / W: `admin_routes`, `gate_routes`, `seed_data` |
| `faculty_profiles` (`FacultyProfile`) | `id` | `employee_id` `String(30)` NN, `designation` `String(100)`, `office_cabin` `String(50)` | `user_id -> users.id` (`CASCADE`, U, NN), `department_id -> departments.id` NN | `employee_id` (U, idx) | W: `admin_routes`, `seed_data` |
| `outpass_requests` (`OutPassRequest`) | `id` | `request_number` `String(30)` NN, `request_type` `String(20)`, `reason_category` `String(50)` NN, `reason_details` `Text` NN, `exit_date` `String(10)` NN, `exit_time` `String(5)` NN, `expected_return_time` `String(5)`, `supporting_doc_path` `String(255)`, `supporting_doc_name` `String(255)`, `status` `SQLEnum`, `parent_*`, `incharge_*`, `hod_*`, `is_backup_approver`, `created_at`, `updated_at` | `student_id -> student_profiles.id` NN, `parent_verified_by_id`, `incharge_id`, `hod_id -> users.id` | `request_number` (U, idx), `status` (idx) | R: `student`, `incharge`, `hod`, `gate`, `admin`, `report` / W: `student`, `incharge`, `hod`, `gate`, `seed_data` |
| `gate_authorizations` (`GateAuthorization`) | `id` | `auth_code` `String(50)` NN, `valid_from` `DateTime` NN, `valid_until` `DateTime` NN, `is_used` `Boolean`, `used_at` `DateTime`, `created_at` | `outpass_id -> outpass_requests.id` (U, NN), `student_id -> student_profiles.id` NN, `used_by_security_id -> users.id` | `auth_code` (U, idx) | R: `student`, `gate`, `timezone_utils` / W: `hod_routes`, `gate_routes`, `seed_data` |
| `gate_movements` (`GateMovementRecord`) | `id` | `movement_type` `SQLEnum` NN, `timestamp` `DateTime`, `gate_name` `String(50)`, `record_source` `SQLEnum`, `is_emergency`, `emergency_reason` `String(255)`, `supervisor_note` `Text`, `is_flagged_for_review`, `review_notes` `Text`, `is_corrected`, `correction_reason` `Text`, `corrected_at`, `original_movement_type` `String(20)`, `sync_batch_id` `String(64)`, `synced_at` | `student_id -> student_profiles.id` NN, `related_outpass_id -> outpass_requests.id`, `security_staff_id`, `corrected_by_admin_id -> users.id` | `timestamp` (idx) | R: `student`, `incharge`, `hod`, `admin`, `report`, `gate` / W: `gate_routes`, `admin_routes`, `seed_data` |
| `attendance_headcounts` (`AttendanceHeadcount`) | `id` | `record_date` `String(10)` NN, `period_time` `String(30)` NN, `expected_count` Int NN, `actual_count` Int NN, `discrepancy` Int NN, `outside_with_outpass_count` Int, `notes` `Text`, `flagged_for_verification` `Boolean`, `created_at` | `faculty_id -> users.id` NN, `department_id -> departments.id` NN, `class_id -> classes.id` NN | `id` | R: `incharge`, `admin`, `report` / W: `incharge_routes`, `seed_data` |
| `notifications` (`Notification`) | `id` | `title` `String(150)` NN, `message` `Text` NN, `category` `String(30)`, `link_url` `String(255)`, `is_read` `Boolean`, `created_at` | `user_id -> users.id` (`CASCADE`, NN) | `id` | R/W: `auth_routes`, `auth.py`, `student`, `incharge`, `hod`, `gate`, `seed_data` |
| `audit_logs` (`AuditLog`) | `id` | `user_id` Int, `username` `String(50)`, `role` `String(20)`, `action` `String(100)` NN, `target_entity` `String(50)`, `target_id` `String(50)`, `details` `Text`, `ip_address` `String(45)`, `timestamp` | None | `id` | R: `admin`, `report` / W: `auth.py`, `seed_data` |
| `college_configs` (`CollegeConfig`) | `id` | `config_key` `String(50)` NN, `config_value` `String(255)` NN, `description` `String(255)`, `updated_at` | `updated_by_id -> users.id` | `config_key` (U, idx) | R: `student`, `admin` / W: `admin_routes`, `seed_data` |

### ER Diagram

```mermaid
erDiagram
    users ||--o{ user_sessions : owns
    users ||--o| student_profiles : has
    users ||--o| faculty_profiles : has
    users ||--o{ notifications : receives
    departments ||--o{ classes : groups
    departments ||--o{ student_profiles : enrolls
    departments ||--o{ faculty_profiles : assigns
    classes ||--o{ student_profiles : contains
    student_profiles ||--o{ outpass_requests : submits
    outpass_requests ||--o| gate_authorizations : issues
    student_profiles ||--o{ gate_authorizations : authorizes
    student_profiles ||--o{ gate_movements : records
    users ||--o{ attendance_headcounts : logs
    departments ||--o{ attendance_headcounts : scopes
    classes ||--o{ attendance_headcounts : measures
```

---

## 7.3 Security Controls Matrix

| Control Area | Status | Implementation File & Mechanism | Threat Prevented |
| :--- | :--- | :--- | :--- |
| **Password Hashing** | **IMPLEMENTED AND VERIFIED** | `app/auth.py:14-25` (`bcrypt`, 12 rounds; 72-byte UTF-8 ceiling in v5) | Credential exposure if DB leaks |
| **Session & Cookie Security** | **IMPLEMENTED AND VERIFIED** | `app/auth.py:28-57`, `auth_routes.py:100-107` (`48-byte` random token in `user_sessions`, `HttpOnly`, `SameSite=lax`, `secure=SESSION_COOKIE_SECURE`) | Cookie theft via XSS, stale JWT reuse after logout |
| **RBAC & Object Scoping** | **IMPLEMENTED AND VERIFIED** | `auth.py:101-125` (`require_roles`), `incharge_routes.py`, `hod_routes.py`, `student_routes.py`, `report_routes.py`, `gate_routes.py` | Horizontal/vertical privilege escalation |
| **CSRF Protection** | **PARTIALLY IMPLEMENTED** (Cookie `SameSite=lax` only; explicit CSRF tokens **NOT FOUND**) | `auth_routes.py:105` (`SameSite=lax`) | Cross-site POSTs blocked on modern browsers; explicit CSRF tokens remain a recommendation |
| **Input & Column Length Validation** | **IMPLEMENTED AND VERIFIED** | Router `strip()`/length guards, `schemas.py`, `timezone_utils.py` | TiDB strict-mode truncation/500 crashes, injection |
| **File Upload & Private Storage** | **IMPLEMENTED AND VERIFIED** | `student_routes.py:322-375`, `storage_service.py`, `incharge_routes.py:85-213` (ext + <=5MB + magic bytes + UUID key + `nosniff`, no `/static` upload mount) | Malicious uploads, path traversal, unauthenticated document leaks |
| **QR & 3-Way Identity Controls** | **IMPLEMENTED AND VERIFIED** | `qr_service.py`, `scanner.js`, `gate_routes.py:304-384,566-755` (`identity_confirmed=True`, single-use `AUTH-...`, state machine, online/offline sync validation) | Proxy exits, reused passes, spoofed offline syncs |
| **Database & Secret Hygiene** | **IMPLEMENTED AND VERIFIED** | `config.py:69-157`, `.gitignore`, `seed_data.py:37-78` (TiDB `CERT_REQUIRED` + `check_hostname=True`, bootstrap env vars, no demo creds in prod) | MITM DB interception, committed secrets, default prod admin password |
| **Rate Limiting & Email Reset** | **NOT FOUND** (Recommendations only) | `auth_routes.py:157-181` logs `PASSWORD_RESET_REQUESTED` only | Brute-force throttling & automated resets remain future improvements |
