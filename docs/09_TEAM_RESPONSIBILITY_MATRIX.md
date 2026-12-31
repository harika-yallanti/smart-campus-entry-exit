# 9. Team Responsibility Matrix & Collaboration Workflow

## 9.1 Team Responsibility Matrix (By Functional Role)

| Aspect | 1. Frontend Development | 2. Backend Development | 3. Testing | 4. Frontend–Backend Integration |
| :--- | :--- | :--- | :--- | :--- |
| **Exact Files Handled** | `app/templates/*.html`, `app/static/css/*.css`, `app/static/js/main.js`, UI parts of `scanner.js` | `run.py`, `app/*.py`, `app/routers/*.py` (all 7 routers) | `tests/*.py` (7 files), `tests/*.js` (2 files), `create_test_student.py` | `app/templates_env.py`, `fetch()` calls across templates & `scanner.js` / `offline_sync.js`, router JSON/template contracts |
| **Core Responsibilities** | Layout (`base.html`), forms/modals, light/dark CSS themes, responsive design, camera/scanner DOM | FastAPI routes, SQLAlchemy models, `bcrypt` sessions, RBAC, IST/UTC math, QR & storage services | Isolated Python/JS test suites, edge-case security verification, manual browser checklists | Aligning `FormData`/JSON field names, status codes, UTC `'Z'` parsing, `localStorage` & server sync |
| **Receives From Other Roles** | Context dict keys & API endpoints (Backend/Integration) | Input field requirements (Frontend); defect reports (Testing) | Feature specs & endpoints (Frontend/Backend/Integration) | Template DOM specs (Frontend) + API schemas (Backend) |
| **Delivers To Other Roles** | Responsive templates, DOM IDs, clean UX flows | Secure HTTP endpoints, validated DB persistence, Jinja context data | Automated test results, bug repro steps, manual test sign-off | End-to-end working user journeys & stable API contracts |
| **Dependencies** | Backend Jinja context & route URLs | Database schema (`models.py`) & `config.py` | Clean isolated DB fixtures & Node/Python runtimes | Stable frontend forms + backend JSON/redirect shapes |
| **Common Pitfalls** | Changing form `name=`/`id=`, raw `innerHTML` XSS, hardcoding hex colors | Mixing naive IST & UTC, skipping server-side checks, unguarded string lengths | Mutating live `campus_management.db` via `test_workflows.py` | `422` `detail` vs `data.message` errors, missing `?dept_id=`, omitting `'Z'` in UTC dates |

### Separate Note on Git Authorship Evidence
Inspection of `git log` confirms all 4 repository commits (`61c45fd`, `2e089b3`, `215ae49`, `3fa9b5d`) were pushed under a single Git author (`harika-yallanti <harika29042005@gmail.com>`). **Individual student authorship cannot be inferred from Git logs or from this role matrix.**

---

## 9.2 Team Collaboration, Shared Files & Safe Git Workflow

1. **Decisions to Freeze Before Coding:**
   - Exact URL prefixes (`/student/api/*`, `/incharge/api/*`, `/hod/api/*`, `/gate/api/*`, `/admin/api/*`, `/reports/*`) and HTTP methods.
   - Uniform JSON response envelope (`{"success": true/false, "message": "..."}`).
   - Database column names/lengths (`models.py`) and UTC `'Z'` wire format (`timezone_utils.py` <-> `offline_sync.js`).
2. **Files Edited by Multiple Roles (Coordinate Carefully):**
   - `app/templates/*_dashboard.html` (Frontend owns HTML/CSS; Integration owns inline `fetch()` JS & Jinja bindings).
   - `app/static/js/scanner.js` & `offline_sync.js` (Frontend owns DOM rendering/styles; Integration owns `/gate/api/*` payloads & cache structures).
   - `app/routers/*.py` (Backend owns DB & security; Integration verifies context keys & error shapes).
3. **Safe Git Practices for This Repo:**
   - Create feature branches per task (`git checkout -b feat/outpass-ui`, `feat/gate-sync`) instead of editing directly on `main` simultaneously.
   - Pull/rebase frequently, review `git diff --check` before staging (prevents trailing whitespace), and run the 7 isolated Python/Node suites before committing.
   - Never force-add files matched by `.gitignore` (`campus_management.db`, `.env`, `private_uploads/`, `app/static/uploads/`).

---

## 9.3 Practical Example: How All 4 Roles Build One Feature Together (*Out-Pass Creation -> Approved Gate Exit*)

- **Frontend:** Builds `#modal-new-outpass` in `student_dashboard.html`, `#modal-hod-decision` in `hod_dashboard.html`, and `#student-verification-container` + `#check-identity-confirmed` in `security_dashboard.html` / `scanner.js`.
- **Backend:** Implements `POST /student/api/outpass` (IST parsing + file validation), `POST /hod/api/decision/{id}` (UTC window + `AUTH-...` generation), and `POST /gate/api/record-movement` (ownership + single-use lock).
- **Integration:** Ensures `FormData` names (`exit_date`, `auth_code`, `identity_confirmed`) match FastAPI `Form(...)`, `auth_qr_b64` displays cleanly, and `scanner.js` sends exact `scanned_auth_code` on `EXIT`.
- **Testing:** Verifies IST->UTC boundary conversion (`test_timezone_consistency.py`), file upload security (`test_document_storage.py`), identity-check blocking (`test_offline_sync_security.py`, `test_offline_auth_security.js`), and manual webcam scan.
