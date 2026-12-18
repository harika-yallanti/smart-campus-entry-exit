import re
from pathlib import Path
from typing import Iterator, Optional
from urllib.parse import quote, urlsplit

import app.config as config

ALLOWED_DOCUMENT_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}

STREAM_CHUNK_SIZE = 65536
_R2_BUCKET_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])$")
_R2_ACCOUNT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class DocumentNotFoundError(Exception):
    pass


class DocumentStorageError(Exception):
    pass


def _get_normalized_backend() -> str:
    return (getattr(config, "DOCUMENT_STORAGE_BACKEND", "local") or "").strip().lower()


def _validate_flat_filename(filename: str) -> str:
    clean_name = (filename or "").strip()
    if not clean_name or Path(clean_name).name != clean_name or "/" in clean_name or "\\" in clean_name:
        raise ValueError("Invalid document filename.")
    return clean_name


def _validate_r2_bucket(bucket: str) -> str:
    clean_bucket = (bucket or "").strip()
    if not _R2_BUCKET_RE.fullmatch(clean_bucket):
        raise RuntimeError("Invalid R2_BUCKET_NAME configuration.")
    return clean_bucket


def _validate_r2_prefix(raw_prefix: str) -> str:
    if raw_prefix is None:
        return ""
    if "\\" in raw_prefix or "\x00" in raw_prefix or "\r" in raw_prefix or "\n" in raw_prefix:
        raise RuntimeError("Invalid R2_KEY_PREFIX configuration.")
    trimmed = raw_prefix.strip()
    if not trimmed:
        return ""
    stripped = trimmed.strip("/")
    if not stripped:
        raise RuntimeError("Invalid R2_KEY_PREFIX configuration.")
    segments = stripped.split("/")
    for seg in segments:
        if seg in ("", ".", "..") or any(ch.isspace() for ch in seg):
            raise RuntimeError("Invalid R2_KEY_PREFIX configuration.")
    return "/".join(segments) + "/"


def _validate_r2_endpoint(endpoint: str) -> str:
    clean_endpoint = (endpoint or "").strip().rstrip("/")
    if not clean_endpoint or "?" in clean_endpoint or "#" in clean_endpoint or any(ch.isspace() for ch in clean_endpoint):
        raise RuntimeError("Invalid R2 endpoint configuration; a valid HTTPS URL is required.")
    parsed = urlsplit(clean_endpoint)
    try:
        _ = parsed.port
    except ValueError as exc:
        raise RuntimeError("Invalid R2 endpoint configuration; a valid HTTPS URL is required.") from exc
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError("Invalid R2 endpoint configuration; a valid HTTPS URL is required.")
    return clean_endpoint


def _get_validated_r2_endpoint() -> str:
    raw_endpoint = (getattr(config, "R2_ENDPOINT_URL", "") or "").strip()
    if raw_endpoint:
        return _validate_r2_endpoint(raw_endpoint)
    account_id = (getattr(config, "R2_ACCOUNT_ID", "") or "").strip()
    if not _R2_ACCOUNT_ID_RE.fullmatch(account_id):
        raise RuntimeError("Invalid R2_ACCOUNT_ID configuration.")
    return _validate_r2_endpoint(f"https://{account_id}.r2.cloudflarestorage.com")


def validate_storage_config() -> None:
    backend = _get_normalized_backend()
    app_env = (getattr(config, "APP_ENV", "development") or "").strip().lower()
    allow_ephemeral_local = getattr(config, "ALLOW_EPHEMERAL_LOCAL_STORAGE", False) is True

    if backend not in ("local", "r2"):
        raise RuntimeError("Unsupported DOCUMENT_STORAGE_BACKEND configuration.")

    if app_env == "production" and backend != "r2":
        if not (backend == "local" and allow_ephemeral_local):
            raise RuntimeError(
                "DOCUMENT_STORAGE_BACKEND=local is not permitted in production; R2 storage is required "
                "(or set ALLOW_EPHEMERAL_LOCAL_STORAGE=true to opt in explicitly)."
            )

    if backend == "local":
        return

    bucket = (getattr(config, "R2_BUCKET_NAME", "") or "").strip()
    access_key = (getattr(config, "R2_ACCESS_KEY_ID", "") or "").strip()
    secret_key = (getattr(config, "R2_SECRET_ACCESS_KEY", "") or "").strip()
    account_id = (getattr(config, "R2_ACCOUNT_ID", "") or "").strip()
    raw_endpoint = (getattr(config, "R2_ENDPOINT_URL", "") or "").strip()

    missing = []
    if not bucket:
        missing.append("R2_BUCKET_NAME")
    if not access_key:
        missing.append("R2_ACCESS_KEY_ID")
    if not secret_key:
        missing.append("R2_SECRET_ACCESS_KEY")
    if not raw_endpoint and not account_id:
        missing.append("R2_ENDPOINT_URL or R2_ACCOUNT_ID")
    if missing:
        raise RuntimeError(f"Incomplete R2 storage configuration; missing: {', '.join(missing)}")

    _validate_r2_bucket(bucket)
    _get_validated_r2_endpoint()
    _validate_r2_prefix(getattr(config, "R2_KEY_PREFIX", "") or "")


def _build_r2_object_key(stored_name: str) -> str:
    flat_name = _validate_flat_filename(stored_name)
    prefix = _validate_r2_prefix(getattr(config, "R2_KEY_PREFIX", "") or "")
    return f"{prefix}{flat_name}"


def _create_r2_client():
    validate_storage_config()
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=_get_validated_r2_endpoint(),
        aws_access_key_id=config.R2_ACCESS_KEY_ID.strip(),
        aws_secret_access_key=config.R2_SECRET_ACCESS_KEY.strip(),
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )


def _is_missing_r2_object_error(exc: Exception) -> bool:
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    error_code = str(response.get("Error", {}).get("Code", "")).strip()
    return error_code == "NoSuchKey"


def get_document_media_type(filename: str) -> Optional[str]:
    return ALLOWED_DOCUMENT_MEDIA_TYPES.get(Path(filename).suffix.lower())


def build_inline_content_disposition(filename: str) -> str:
    clean_name = Path(filename or "document").name.replace("\r", "").replace("\n", "") or "document"
    ascii_fallback = "".join(
        ch if 32 <= ord(ch) < 127 and ch not in ('"', "\\", ";") else "_"
        for ch in clean_name
    )
    utf8_encoded = quote(clean_name, safe="")
    return f'inline; filename="{ascii_fallback}"; filename*=UTF-8\'\'{utf8_encoded}'


def resolve_local_document_path(stored_name: str) -> Optional[Path]:
    try:
        flat_name = _validate_flat_filename(stored_name)
    except ValueError:
        return None
    upload_root = config.UPLOAD_DIR.resolve()
    file_path = (upload_root / flat_name).resolve()
    if file_path.parent != upload_root or not file_path.is_file():
        return None
    return file_path


def save_supporting_document(safe_filename: str, content: bytes, content_type: str) -> None:
    flat_name = _validate_flat_filename(safe_filename)
    validate_storage_config()
    backend = _get_normalized_backend()

    if backend == "local":
        upload_root = config.UPLOAD_DIR.resolve()
        upload_root.mkdir(parents=True, exist_ok=True)
        target_file = (upload_root / flat_name).resolve()
        if target_file.parent != upload_root:
            raise ValueError("Invalid document path.")

        created_file = False
        try:
            with open(target_file, "xb") as buffer:
                created_file = True
                buffer.write(content)
        except Exception:
            if created_file and target_file.parent == upload_root:
                try:
                    target_file.unlink(missing_ok=True)
                except Exception:
                    pass
            raise
        return

    client = _create_r2_client()
    bucket = _validate_r2_bucket(config.R2_BUCKET_NAME)
    object_key = _build_r2_object_key(flat_name)
    client.put_object(
        Bucket=bucket,
        Key=object_key,
        Body=content,
        ContentType=content_type,
    )


def delete_supporting_document_best_effort(safe_filename: str) -> None:
    try:
        flat_name = _validate_flat_filename(safe_filename)
        backend = _get_normalized_backend()
        if backend == "local":
            upload_root = config.UPLOAD_DIR.resolve()
            target_file = (upload_root / flat_name).resolve()
            if target_file.parent == upload_root and target_file.is_file() and not target_file.is_symlink():
                target_file.unlink(missing_ok=True)
            return
        if backend == "r2":
            client = _create_r2_client()
            bucket = _validate_r2_bucket(config.R2_BUCKET_NAME)
            client.delete_object(
                Bucket=bucket,
                Key=_build_r2_object_key(flat_name),
            )
    except Exception:
        pass


def open_r2_document_stream(stored_name: str) -> tuple[Iterator[bytes], Optional[int]]:
    validate_storage_config()
    bucket = _validate_r2_bucket(config.R2_BUCKET_NAME)
    object_key = _build_r2_object_key(stored_name)
    client = _create_r2_client()
    try:
        obj = client.get_object(Bucket=bucket, Key=object_key)
    except Exception as exc:
        if _is_missing_r2_object_error(exc):
            raise DocumentNotFoundError() from exc
        raise DocumentStorageError() from exc

    body = obj.get("Body")
    if body is None:
        raise DocumentStorageError()

    content_length = obj.get("ContentLength")

    def _chunk_iterator() -> Iterator[bytes]:
        try:
            if hasattr(body, "iter_chunks"):
                for chunk in body.iter_chunks(chunk_size=STREAM_CHUNK_SIZE):
                    if chunk:
                        yield chunk
            else:
                while True:
                    chunk = body.read(STREAM_CHUNK_SIZE)
                    if not chunk:
                        break
                    yield chunk
        finally:
            close_fn = getattr(body, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass

    return _chunk_iterator(), int(content_length) if isinstance(content_length, int) else None
