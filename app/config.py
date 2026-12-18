import os
import ssl
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit, urlunsplit

BASE_DIR = Path(__file__).resolve().parent.parent

DEFAULT_UPLOAD_DIR = (BASE_DIR / "private_uploads" / "docs").resolve()
DEFAULT_QR_CODE_DIR = (BASE_DIR / "app" / "static" / "uploads" / "qrcodes").resolve()
DEFAULT_AVATAR_DIR = (BASE_DIR / "app" / "static" / "uploads" / "avatars").resolve()

SYSTEM_CA_CANDIDATES = (
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/cert.pem",
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",
)


def _resolve_dir(env_name: str, default_path: Path, create: bool = True) -> Path:
    raw_value = os.environ.get(env_name, "").strip()
    target = Path(raw_value).expanduser() if raw_value else default_path
    if not target.is_absolute():
        target = BASE_DIR / target
    target = target.resolve()
    if create:
        target.mkdir(parents=True, exist_ok=True)
    return target


def _resolve_explicit_ca_file(raw_ca: str) -> Path:
    ca_path = Path(raw_ca.strip()).expanduser()
    if not ca_path.is_absolute():
        ca_path = BASE_DIR / ca_path
    ca_path = ca_path.resolve()
    if not ca_path.is_file():
        raise FileNotFoundError(f"Configured DB SSL CA file not found: {ca_path}")
    return ca_path


def _find_default_ca_file() -> Optional[Path]:
    try:
        import certifi
        certifi_ca = Path(certifi.where()).resolve()
        if certifi_ca.is_file():
            return certifi_ca
    except ImportError:
        pass
    for candidate in SYSTEM_CA_CANDIDATES:
        candidate_path = Path(candidate)
        if candidate_path.is_file():
            return candidate_path
    return None


def normalize_database_url(raw_url: str) -> tuple[str, Optional[str]]:
    url_str = raw_url.strip()
    parsed = urlsplit(url_str)
    if parsed.scheme not in ("mysql", "mysql+pymysql"):
        return url_str, None

    scheme = "mysql+pymysql"
    url_ca = None
    kept_query = []
    for key, val in parse_qsl(parsed.query, keep_blank_values=True):
        lower_key = key.lower()
        lower_val = val.strip().lower()
        if lower_key in ("ssl_verify_cert", "ssl_verify_identity") and lower_val in ("0", "false", "no", "off"):
            raise ValueError(f"Insecure MySQL TLS parameter '{key}={val}' is not permitted.")
        if lower_key in ("ssl-mode", "ssl_mode"):
            if lower_val != "verify_identity":
                raise ValueError(f"Insecure MySQL TLS mode '{key}={val}' is not permitted; VERIFY_IDENTITY is required.")
            continue
        if lower_key in ("ssl_verify_cert", "ssl_verify_identity"):
            continue
        if lower_key == "ssl_ca":
            url_ca = val.strip() or None
            continue
        kept_query.append((key, val))

    normalized = urlunsplit((scheme, parsed.netloc, parsed.path, urlencode(kept_query), parsed.fragment))
    return normalized, url_ca


def _build_tidb_url_from_env() -> Optional[str]:
    host = os.environ.get("TIDB_HOST", "").strip()
    user = os.environ.get("TIDB_USER", "").strip()
    password = os.environ.get("TIDB_PASSWORD", "")
    database = os.environ.get("TIDB_DATABASE", "").strip()
    raw_port = os.environ.get("TIDB_PORT", "4000").strip() or "4000"

    if not any((host, user, password.strip(), database)):
        return None

    missing = [
        name for name, val in (
            ("TIDB_HOST", host),
            ("TIDB_USER", user),
            ("TIDB_PASSWORD", password),
            ("TIDB_DATABASE", database),
        ) if not val
    ]
    if missing:
        raise ValueError(f"Incomplete TiDB environment configuration; missing: {', '.join(missing)}")

    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ValueError(f"Invalid TIDB_PORT value: {raw_port}") from exc
    if not 1 <= port <= 65535:
        raise ValueError(f"TIDB_PORT out of range: {port}")

    return f"mysql+pymysql://{quote_plus(user)}:{quote_plus(password)}@{host}:{port}/{quote_plus(database)}"


def _load_database_settings() -> tuple[str, Optional[str]]:
    raw_url = os.environ.get("DATABASE_URL", "").strip()
    url_ca = None
    if raw_url:
        db_url, url_ca = normalize_database_url(raw_url)
    else:
        tidb_url = _build_tidb_url_from_env()
        db_url = tidb_url if tidb_url else f"sqlite:///{BASE_DIR}/campus_management.db"

    if not db_url.startswith("mysql+pymysql://"):
        return db_url, None

    explicit_ca = os.environ.get("DB_SSL_CA", "").strip() or os.environ.get("TIDB_SSL_CA", "").strip() or (url_ca or "")
    resolved_ca: Optional[str] = None
    if explicit_ca:
        resolved_ca = str(_resolve_explicit_ca_file(explicit_ca))
    else:
        default_ca = _find_default_ca_file()
        if default_ca is not None:
            resolved_ca = str(default_ca)

    return db_url, resolved_ca


def build_mysql_ssl_context(ca_path: Optional[str] = None) -> ssl.SSLContext:
    resolved_ca: Optional[Path] = None
    if ca_path and ca_path.strip():
        resolved_ca = _resolve_explicit_ca_file(ca_path)
    else:
        resolved_ca = _find_default_ca_file()

    try:
        ctx = ssl.create_default_context(cafile=str(resolved_ca) if resolved_ca else None)
    except (OSError, ssl.SSLError) as exc:
        raise ValueError(f"Invalid MySQL/TiDB SSL CA certificate configuration: {exc}") from exc

    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.check_hostname = True
    if not ctx.get_ca_certs():
        raise ValueError("No valid CA certificates loaded for MySQL/TiDB TLS verification. Set DB_SSL_CA.")
    return ctx


def _parse_port(raw_port: str, default: int = 8000) -> int:
    value = raw_port.strip()
    if not value:
        return default
    try:
        port = int(value)
    except ValueError as exc:
        raise ValueError(f"Invalid PORT value: {raw_port}") from exc
    if not 1 <= port <= 65535:
        raise ValueError(f"PORT out of range: {port}")
    return port


def _parse_bool_env(env_name: str, default: bool) -> bool:
    raw_value = os.environ.get(env_name, "").strip().lower()
    if not raw_value:
        return default
    if raw_value in ("1", "true", "yes", "on"):
        return True
    if raw_value in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"Invalid boolean value for {env_name}: {raw_value}")


def _normalize_r2_prefix(raw_prefix: str) -> str:
    cleaned = raw_prefix.strip().strip("/\\")
    return f"{cleaned}/" if cleaned else ""


def _resolve_r2_endpoint(raw_endpoint: str, account_id: str) -> str:
    cleaned = raw_endpoint.strip().rstrip("/")
    if cleaned:
        return cleaned
    if account_id:
        return f"https://{account_id}.r2.cloudflarestorage.com"
    return ""


def _resolve_document_storage_backend(app_env: str) -> str:
    raw_backend = os.environ.get("DOCUMENT_STORAGE_BACKEND", "").strip().lower()
    if not raw_backend:
        return "r2" if app_env == "production" else "local"
    if raw_backend not in ("local", "r2"):
        raise ValueError(f"Unsupported DOCUMENT_STORAGE_BACKEND: {raw_backend}")
    return raw_backend


UPLOAD_DIR = _resolve_dir("UPLOAD_DIR", DEFAULT_UPLOAD_DIR, create=False)
QR_CODE_DIR = _resolve_dir("QR_CODE_DIR", DEFAULT_QR_CODE_DIR)
AVATAR_DIR = _resolve_dir("AVATAR_DIR", DEFAULT_AVATAR_DIR)

DATABASE_URL, DB_SSL_CA = _load_database_settings()

APP_ENV = os.environ.get("APP_ENV", "development").strip().lower() or "development"
HOST = os.environ.get("HOST", "127.0.0.1").strip() or "127.0.0.1"
PORT = _parse_port(os.environ.get("PORT", "8000"))

APP_NAME = "Smart College Entry & Exit Management System"
COLLEGE_NAME = "Apex Institute of Technology & Science"
COLLEGE_CODE = "AITS-ENG-HYD"

SECRET_KEY = os.environ.get("SECRET_KEY", "smart-campus-entry-exit-secret-key-v1-2026")
SESSION_COOKIE_NAME = "campus_session_token"
SESSION_EXPIRE_HOURS = 24
SESSION_COOKIE_SECURE = _parse_bool_env("SESSION_COOKIE_SECURE", APP_ENV == "production")
ENABLE_DEMO_SEED = False if APP_ENV == "production" else _parse_bool_env("ENABLE_DEMO_SEED", True)

DOCUMENT_STORAGE_BACKEND = _resolve_document_storage_backend(APP_ENV)
ALLOW_EPHEMERAL_LOCAL_STORAGE = _parse_bool_env("ALLOW_EPHEMERAL_LOCAL_STORAGE", False)
R2_ACCOUNT_ID = os.environ.get("R2_ACCOUNT_ID", "").strip()
R2_ENDPOINT_URL = _resolve_r2_endpoint(os.environ.get("R2_ENDPOINT_URL", ""), R2_ACCOUNT_ID)
R2_ACCESS_KEY_ID = os.environ.get("R2_ACCESS_KEY_ID", "").strip()
R2_SECRET_ACCESS_KEY = os.environ.get("R2_SECRET_ACCESS_KEY", "").strip()
R2_BUCKET_NAME = os.environ.get("R2_BUCKET_NAME", "").strip()
R2_KEY_PREFIX = _normalize_r2_prefix(os.environ.get("R2_KEY_PREFIX", ""))

DEFAULT_CLOSING_TIME = "16:30"
DEFAULT_REMINDER_MINUTES = 30
