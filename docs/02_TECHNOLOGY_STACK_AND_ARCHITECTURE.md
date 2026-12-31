# 2. Technology Stack and Architecture

## 2.1 Plain-English Guide to Technical Terms

- **Programming Language:** The core syntax used to write instructions (**Python `3.11.7`** on the server, **HTML/CSS/JavaScript** in the browser).
- **Framework:** A structured foundation that routes URLs and enforces conventions (**FastAPI** handles HTTP routes, form parsing, and dependencies; **SQLAlchemy** maps classes to SQL).
- **Library / Package:** Reusable code imported to perform a focused task (e.g., **`bcrypt`** hashes passwords, **`qrcode`** draws QR codes, **`html5-qrcode`** decodes webcam QR frames).
- **Database:** Persistent structured storage where tables live (**SQLite** file locally; **TiDB Cloud** MySQL-compatible server in production).
- **ASGI Server:** The network program listening on a TCP port and feeding HTTP requests into Python (**Uvicorn**).
- **Development / Testing Tool:** Utilities used by programmers and QA, not required by end users at runtime (**Node.js** for JS unit tests, **`pytest` + `httpx`** for FastAPI `TestClient` tests, **Git** for version control).

---

## 2.2 Complete Verified Dependency & Technology Table

| Technology / Package | Declaration & Version Evidence | Exact Import / Usage Location | Installed Status (`venv` vs Global) | Timing & Criticality | Why Chosen & Alternatives |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Python** | Runtime (`venv`: `3.11.7`) | All `.py` files (`run.py`, `app/`, `tests/`) | Installed (`venv` & global) | Runtime, Dev, Test — **Essential** | `zoneinfo` IST support + FastAPI async; alt: Node.js, Java |
| **FastAPI** | `requirements.txt:1` (`>=0.110.0`), installed `0.146.0` | `app/main.py:3-5`, `app/auth.py:5-6`, `app/templates_env.py:3`, all 7 files in `app/routers/` | Directly installed (`venv`) | Runtime — **Essential** | Automatic `Form`/`UploadFile` DI, Pydantic validation; alt: Flask, Django |
| **Uvicorn** | `requirements.txt:2` (`>=0.28.0`), installed `0.54.0` | `run.py:1,13`; Render start command (`README.md:150`) | Directly installed (`venv`) | Runtime — **Essential** | Lightweight ASGI server with `--proxy-headers`; alt: Gunicorn+Uvicorn |
| **SQLAlchemy** | `requirements.txt:3` (`>=2.0.0`), installed `2.1.5` | `app/database.py:2-3`, `app/models.py:3-6`, `app/seed_data.py:3-4`, all 7 routers | Directly installed (`venv`) | Runtime — **Essential** | Single ORM works with SQLite & TiDB MySQL; alt: raw SQL, Tortoise ORM |
| **Jinja2** | `requirements.txt:5` (`>=3.1.3`), installed `3.1.6` | Indirect via `Jinja2Templates` in `app/templates_env.py:3,9`; renders `app/templates/*.html` | Directly listed, imported via FastAPI | Runtime — **Essential** | Server-side HTML without SPA build pipeline; alt: React, Vue |
| **Pydantic** | `requirements.txt:9` (`>=2.0.0`), installed `2.14.1` | `app/schemas.py:2` (`BaseModel`, `EmailStr` unused); used by `gate_routes.py:16` (`OfflineSyncBatchRequest`) | Direct (`venv` + FastAPI req) | Runtime — **Essential** | Validates nested JSON offline sync batches; alt: Marshmallow |
| **python-multipart** | `requirements.txt:4` (`>=0.0.9`), installed `0.0.32` | Indirect runtime requirement for FastAPI `Form(...)` & `UploadFile` across 6 routers | Indirect (installed in `venv`) | Runtime — **Essential** | FastAPI refuses form/file endpoints without it |
| **bcrypt** | `requirements.txt:8` (`>=4.0.0`), installed `5.0.0` | `app/auth.py:4,16-17,23` (`gensalt`, `hashpw`, `checkpw`) | Direct (`venv`) | Runtime — **Essential** | Salted slow hashing (12 rounds); alt: `argon2-cffi` |
| **qrcode** | `requirements.txt:6` (`>=7.4.2`), installed `8.2` | `app/qr_service.py:4-55` | Direct (`venv`) | Runtime — **Essential** | Generates disk PNGs + inline Base64 QR PNGs; alt: `segno` |
| **Pillow (`PIL`)** | `requirements.txt:7` (`>=10.0.0`), installed `13.0.0` | `app/create_avatars.py:1`, `app/qr_service.py:5`, plus `qrcode` PNG backend | Direct & Indirect (`venv`) | Runtime — **Essential** | Draws avatars & renders QR images |
| **PyMySQL** | `requirements.txt:10` (`>=1.1.0`) | Indirect via `"mysql+pymysql://"` in `app/config.py:60-126` & `app/database.py:10` | Global `1.2.3`; **Missing in `venv`** | Runtime (Prod TiDB) — **Optional locally / Essential in prod** | Pure-Python MySQL driver needing no OS C compiler; alt: `mysqlclient` |
| **cryptography** | `requirements.txt:11` (`>=42.0.0`) | Indirect runtime requirement of `PyMySQL` for TiDB TLS & SHA2 auth | Global `50.0.2`; **Missing in `venv`** | Runtime (Prod TiDB) — **Optional locally / Essential in prod** | Required for `caching_sha2_password` & TLS handshakes |
| **certifi** | `requirements.txt:12` (`>=2024.0.0`) | Lazy `import certifi` in `app/config.py:44-47` (`try/except ImportError`) | Global `2026.10.19`; **Missing in `venv`** | Runtime (Prod TiDB) — **Optional** (falls back to OS CAs) | Supplies trusted CA bundle on Windows/Linux containers |
| **boto3** | `requirements.txt:13` (`>=1.34.0`) | Lazy `import boto3`, `botocore.config.Config` in `app/storage_service.py:139-148` | **Not installed locally** | Runtime (Prod R2 only) — **Optional** (mocked in tests; bypassed by ephemeral local opt-in) | S3 SigV4 client for private Cloudflare R2; alt: AWS S3, local disk |
| **SQLite** | Python stdlib `sqlite3` | Default URL in `app/config.py:124`, `app/database.py:8`, 6 test files | Built into Python | Runtime (Dev) & Testing — **Essential locally** | Zero-setup file & `:memory:` DB |
| **TiDB Cloud** | Env config (`DATABASE_URL` / `TIDB_*`) | Configured in `app/config.py:86-157`, `app/database.py:10-17` | External SaaS (**CONFIGURED**) | Runtime (Prod) — **Essential in prod** | MySQL-compatible cloud DB persisting data across Render restarts |
| **Cloudflare R2** | Env config (`R2_*`) | `app/storage_service.py` (**CONFIGURED / Mock-tested**) | External SaaS | Runtime (Optional Prod) | Private zero-egress object storage (disabled by user due to billing gate) |
| **HTML5 / CSS3 / Vanilla JS** | Browser standards | 8 templates, `style.css`, `dashboard.css`, `main.js`, `scanner.js`, `offline_sync.js` | Browser built-in | Runtime — **Essential** | Fast, zero-build UI with direct DOM & `localStorage` control |
| **html5-qrcode** | `2.3.8` via `unpkg.com` CDN | `app/templates/security_dashboard.html:8`, `app/static/js/scanner.js:370` | External CDN | Runtime (Gate Camera) — **Optional fallback exists** | Decodes 2D QR codes via webcam |
| **Google Fonts** | CDN link & CSS `@import` | `base.html:24-26`, `login.html`, `forgot_password.html`, `style.css:6` | External CDN | Runtime — **Optional (cosmetic)** | `Plus Jakarta Sans` & `Inter` typography |
| **Node.js** | `v24.12.0` | `tests/test_offline_sync.js`, `tests/test_offline_auth_security.js`, `create_test_student.py:330` | Installed locally | Dev/Test-Only — **Optional at runtime** | Tests browser JS logic in mocked DOM/VM |
| **pytest & httpx** | Global `pytest 9.1.1`, `httpx 0.28.1` | `tests/test_workflows.py:4-5` | Global only; **Missing in `venv`** | Dev/Test-Only | Required only if executing `test_workflows.py` |
| **Transitive Packages** | `venv` `pip list` | Installed automatically | `starlette 1.9.0`, `pydantic_core 2.50.1`, `anyio 4.15.1`, `h11 0.16.0`, `click 8.5.0`, `MarkupSafe 3.0.4`, `annotated-doc`, `annotated-types`, `idna`, `colorama`, `opentelemetry-api`, `typing_extensions`, `typing-inspection` | Runtime internal deps | Automatically pulled by direct packages |

---

## 2.3 System Architecture

```mermaid
flowchart LR
    subgraph Browser["Browser & Gate Hardware"]
        T["Jinja2 HTML Templates"]
        JS["main.js / scanner.js / offline_sync.js"]
        LS["localStorage\n(campus_theme, gate_*_cache,\npending_offline_sync)"]
        SCAN["Webcam (html5-qrcode)\n+ Hardware 2D Scanner"]
    end

    subgraph WebServer["Render / Local ASGI"]
        UV["Uvicorn"]
        FA["FastAPI (app/main.py)\nLifespan + Static Mounts + 7 Routers"]
        AUTH["app/auth.py\nbcrypt + DB UserSession + RBAC"]
        SVC["qr_service + storage_service\n+ timezone_utils + seed_data"]
    end

    subgraph Persistence["Storage Layer"]
        DB["SQLAlchemy -> SQLite (Dev)\nOR TiDB Cloud SSL (Prod)"]
        FS["Private UPLOAD_DIR\n+ AVATAR_DIR + QR_CODE_DIR"]
        R2["Optional Cloudflare R2\n(Private S3v4 Bucket)"]
    end

    SCAN --> JS
    T --> JS
    JS <--> LS
    T & JS -->|HTTPS Cookie / FormData / JSON| UV --> FA
    FA --> AUTH --> DB
    FA --> SVC
    SVC --> DB
    SVC --> FS
    SVC --> R2
```

### Layered Request Walkthrough (Example: Security Guard Recording Approved Exit)
1. **Scan Trigger:** Guard scans `AUTH-78-C03F8946` in `security_dashboard.html` via webcam (`Html5Qrcode` callback in `scanner.js:377`) or keyboard-wedge scanner (`#manual-scan-input` Enter listener at `scanner.js:402`).
2. **Lookup Call:** `performStudentLookup()` sends `GET /gate/api/lookup?query=AUTH-78-C03F8946` (`scanner.js:42`).
3. **Backend Lookup:** `gate_lookup()` (`gate_routes.py:148`) validates `SECURITY`/`ADMIN` role via cookie session, finds exact `GateAuthorization` row, verifies student link, evaluates validity window in UTC (`_evaluate_authorization_status()`), formats IST timestamps (`format_authorization_datetime()`), and returns JSON with `is_exit_permitted: true`.
4. **3-Way Check & Action:** `renderStudentCard()` displays photo, status, and **unchecked** `#check-identity-confirmed`. Once guard checks the box, `updateMovementButtonsState()` enables `#btn-record-exit` (`scanner.js:120`).
5. **Commit Movement:** Guard clicks `Record Approved Exit` -> `submitGateMovement("EXIT")` POSTs `FormData` (`student_id`, `movement_type="EXIT"`, `identity_confirmed="true"`, `auth_code="AUTH-78-C03F8946"`) to `POST /gate/api/record-movement` (`gate_routes.py:289`). Backend re-verifies everything, marks `auth.is_used=True`, `outpass.status=USED`, `student.current_campus_status=OUTSIDE`, inserts `GateMovementRecord`, logs `AuditLog`, returns JSON -> UI shows success toast and reloads after 1.5s.
