import asyncio
import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import app.config as config
import app.main as app_main
import app.storage_service as storage_service
from app.database import Base
from app.models import (
    CampusStatus,
    Department,
    OutPassRequest,
    OutPassStatus,
    StudentProfile,
    User,
    UserRole,
)
from app.routers.incharge_routes import view_outpass_document
from app.routers.student_routes import create_outpass


class FakeClientError(Exception):
    def __init__(self, code: str, http_status: int):
        super().__init__(code)
        self.response = {
            "Error": {"Code": code},
            "ResponseMetadata": {"HTTPStatusCode": http_status},
        }


class FakeStreamingBody:
    def __init__(self, payload: bytes, fail_after_first_chunk: bool = False):
        self.payload = payload
        self.fail_after_first_chunk = fail_after_first_chunk
        self.chunk_sizes = []
        self.closed = False

    def iter_chunks(self, chunk_size: int = 65536):
        self.chunk_sizes.append(chunk_size)
        for idx in range(0, len(self.payload), chunk_size):
            yield self.payload[idx: idx + chunk_size]
            if self.fail_after_first_chunk:
                raise RuntimeError("Simulated stream interruption")

    def close(self):
        self.closed = True


class FakeS3Client:
    def __init__(self):
        self.objects = {}
        self.put_calls = []
        self.delete_calls = []
        self.get_error = None
        self.fail_stream = False

    def put_object(self, **kwargs):
        self.put_calls.append(kwargs)
        self.objects[kwargs["Key"]] = {
            "Body": kwargs["Body"],
            "ContentType": kwargs.get("ContentType"),
        }
        return {"ETag": "fake-etag"}

    def get_object(self, Bucket: str, Key: str):
        if self.get_error is not None:
            raise self.get_error
        if Key not in self.objects:
            raise FakeClientError("NoSuchKey", 404)
        payload = self.objects[Key]["Body"]
        body = FakeStreamingBody(payload, fail_after_first_chunk=self.fail_stream)
        return {"Body": body, "ContentLength": len(payload), "_fake_body": body}

    def delete_object(self, Bucket: str, Key: str):
        self.delete_calls.append({"Bucket": Bucket, "Key": Key})
        self.objects.pop(Key, None)
        return {}


def _install_fake_boto3(fake_client: FakeS3Client):
    captured_client_args = []
    boto3_mod = types.ModuleType("boto3")
    botocore_mod = types.ModuleType("botocore")
    botocore_cfg_mod = types.ModuleType("botocore.config")

    class FakeConfig:
        def __init__(self, signature_version=None, **kwargs):
            self.signature_version = signature_version

    def fake_client_factory(service_name, **kwargs):
        captured_client_args.append((service_name, kwargs))
        return fake_client

    boto3_mod.client = fake_client_factory
    botocore_cfg_mod.Config = FakeConfig
    botocore_mod.config = botocore_cfg_mod

    orig_boto3 = sys.modules.get("boto3")
    orig_botocore = sys.modules.get("botocore")
    orig_botocore_cfg = sys.modules.get("botocore.config")
    sys.modules["boto3"] = boto3_mod
    sys.modules["botocore"] = botocore_mod
    sys.modules["botocore.config"] = botocore_cfg_mod

    def restore():
        for name, orig in (
            ("boto3", orig_boto3),
            ("botocore", orig_botocore),
            ("botocore.config", orig_botocore_cfg),
        ):
            if orig is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = orig

    return captured_client_args, restore


def _make_memory_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = Session()

    inc1 = User(username="inc1", email="inc1@t.edu", hashed_password="x", full_name="Inc 1", role=UserRole.FACULTY)
    inc2 = User(username="inc2", email="inc2@t.edu", hashed_password="x", full_name="Inc 2", role=UserRole.FACULTY)
    stu_u = User(username="stu1", email="stu1@t.edu", hashed_password="x", full_name="Stu 1", role=UserRole.STUDENT)
    db.add_all([inc1, inc2, stu_u])
    db.flush()

    d1 = Department(code="CSE", name="CSE", primary_incharge_id=inc1.id)
    d2 = Department(code="ECE", name="ECE", primary_incharge_id=inc2.id)
    db.add_all([d1, d2])
    db.flush()

    stu = StudentProfile(
        user_id=stu_u.id,
        roll_number="22CS01",
        department_id=d1.id,
        qr_token="QR-22CS01",
        current_campus_status=CampusStatus.INSIDE,
        parent_name="Parent",
        parent_phone="9999999999",
    )
    db.add(stu)
    db.commit()
    return db, stu_u, inc1, inc2


def _make_upload(filename: str, content: bytes) -> UploadFile:
    tmp = tempfile.SpooledTemporaryFile()
    tmp.write(content)
    tmp.seek(0)
    return UploadFile(filename=filename, file=tmp)


def _dummy_request() -> Request:
    return Request(scope={"type": "http", "headers": [], "client": ("127.0.0.1", 0)})


def test_local_development_upload_download_and_validation():
    with tempfile.TemporaryDirectory() as tmpdir:
        upload_dir = Path(tmpdir) / "docs"
        upload_dir.mkdir(parents=True, exist_ok=True)
        db, stu_u, inc1, inc2 = _make_memory_db()
        req = _dummy_request()

        try:
            with patch.object(config, "APP_ENV", "development"), \
                 patch.object(config, "DOCUMENT_STORAGE_BACKEND", "local"), \
                 patch.object(config, "UPLOAD_DIR", upload_dir):
                storage_service.validate_storage_config()

                # Unsupported extension, oversized, empty, wrong signature, long filename rejected before storage
                async def _invalid_cases():
                    r_ext = await create_outpass(req, "Medical", "Test", "2026-12-20", "11:00", "15:00", False, _make_upload("malware.exe", b"%PDF-1.4"), stu_u, db)
                    assert r_ext.status_code == 400
                    r_empty = await create_outpass(req, "Medical", "Test", "2026-12-20", "11:00", "15:00", False, _make_upload("empty.pdf", b""), stu_u, db)
                    assert r_empty.status_code == 400
                    r_sig = await create_outpass(req, "Medical", "Test", "2026-12-20", "11:00", "15:00", False, _make_upload("fake.pdf", b"not-a-pdf"), stu_u, db)
                    assert r_sig.status_code == 400
                    r_long = await create_outpass(req, "Medical", "Test", "2026-12-20", "11:00", "15:00", False, _make_upload(("x" * 252) + ".pdf", b"%PDF-1.4"), stu_u, db)
                    assert r_long.status_code == 400
                    r_big = await create_outpass(req, "Medical", "Test", "2026-12-20", "11:00", "15:00", False, _make_upload("big.pdf", b"%PDF-" + (b"a" * (5 * 1024 * 1024))), stu_u, db)
                    assert r_big.status_code == 400

                asyncio.run(_invalid_cases())
                assert list(upload_dir.iterdir()) == []

                pdf_bytes = b"%PDF-1.4 sample document content"
                res = asyncio.run(create_outpass(
                    req, "Medical", "Doctor visit", "2026-12-20", "11:00", "15:00", False,
                    _make_upload("../dir/Doctor Slip (2026).pdf", pdf_bytes), stu_u, db
                ))
                assert res.status_code == 200
                op = db.query(OutPassRequest).first()
                assert op.supporting_doc_path.endswith(".pdf")
                assert "/" not in op.supporting_doc_path and "\\" not in op.supporting_doc_path
                assert op.supporting_doc_name == "Doctor Slip (2026).pdf"
                saved_file = upload_dir / op.supporting_doc_path
                assert saved_file.is_file() and saved_file.read_bytes() == pdf_bytes

                # Unassigned faculty denied
                try:
                    view_outpass_document(op.id, inc2, db)
                    raise AssertionError("Expected 403")
                except HTTPException as exc:
                    assert exc.status_code == 403

                dl = view_outpass_document(op.id, inc1, db)
                assert isinstance(dl, FileResponse)
                assert dl.headers["x-content-type-options"] == "nosniff"
                assert "inline;" in dl.headers["content-disposition"]
                assert "Doctor Slip (2026).pdf" in dl.headers["content-disposition"]
        finally:
            db.close()


def test_production_startup_validation():
    py = sys.executable

    def _run_lifespan(env_extra):
        env = os.environ.copy()
        for k in (
            "APP_ENV", "DOCUMENT_STORAGE_BACKEND", "ALLOW_EPHEMERAL_LOCAL_STORAGE",
            "R2_ACCOUNT_ID", "R2_ENDPOINT_URL",
            "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET_NAME", "R2_KEY_PREFIX",
            "BOOTSTRAP_ADMIN_USERNAME", "BOOTSTRAP_ADMIN_EMAIL", "BOOTSTRAP_ADMIN_PASSWORD",
            "DATABASE_URL", "UPLOAD_DIR", "QR_CODE_DIR", "AVATAR_DIR",
        ):
            env.pop(k, None)
        env.update(env_extra)
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        code = (
            f"import asyncio, sys\nsys.path.insert(0, {project_root!r})\n"
            "from app.main import app, lifespan, Base\n"
            "called = []\n"
            "orig = Base.metadata.create_all\n"
            "Base.metadata.create_all = lambda *a, **k: (called.append(True), orig(*a, **k))\n"
            "async def go():\n"
            "  try:\n"
            "    async with lifespan(app): pass\n"
            "  except Exception as e:\n"
            "    print('ERR:', type(e).__name__, e, 'DDL_CALLED:', bool(called))\n"
            "    raise\n"
            "asyncio.run(go())"
        )
        return subprocess.run([py, "-c", code], env=env, capture_output=True, text=True)

    with tempfile.TemporaryDirectory() as tmpdir:
        base = Path(tmpdir)
        common = {
            "APP_ENV": "production",
            "DATABASE_URL": f"sqlite:///{(base / 't1.db').as_posix()}",
            "UPLOAD_DIR": str(base / "docs"),
            "QR_CODE_DIR": str(base / "qr"),
            "AVATAR_DIR": str(base / "av"),
            "BOOTSTRAP_ADMIN_USERNAME": "adm",
            "BOOTSTRAP_ADMIN_EMAIL": "adm@t.edu",
            "BOOTSTRAP_ADMIN_PASSWORD": "SecretBootPassword!9",
        }

        # Production rejects explicit local storage without ephemeral opt-in before DDL
        r_local = _run_lifespan({**common, "DOCUMENT_STORAGE_BACKEND": "local"})
        assert r_local.returncode != 0
        assert "DDL_CALLED: False" in r_local.stdout
        assert "R2 storage is required" in r_local.stdout

        # Production rejects explicit local storage when opt-in is false
        r_local_false = _run_lifespan({
            **common,
            "DOCUMENT_STORAGE_BACKEND": "local",
            "ALLOW_EPHEMERAL_LOCAL_STORAGE": "false",
        })
        assert r_local_false.returncode != 0
        assert "DDL_CALLED: False" in r_local_false.stdout
        assert "R2 storage is required" in r_local_false.stdout

        # Production still defaults to R2 when DOCUMENT_STORAGE_BACKEND is unset, even if opt-in is true
        r_default_r2 = _run_lifespan({
            **common,
            "ALLOW_EPHEMERAL_LOCAL_STORAGE": "true",
        })
        assert r_default_r2.returncode != 0
        assert "DDL_CALLED: False" in r_default_r2.stdout
        assert "R2_BUCKET_NAME" in r_default_r2.stdout

        # Production allows local storage only with explicit opt-in and creates private UPLOAD_DIR
        ephemeral_docs = base / "ephemeral_docs"
        r_ephemeral = _run_lifespan({
            **common,
            "DATABASE_URL": f"sqlite:///{(base / 't_ephem.db').as_posix()}",
            "UPLOAD_DIR": str(ephemeral_docs),
            "DOCUMENT_STORAGE_BACKEND": "local",
            "ALLOW_EPHEMERAL_LOCAL_STORAGE": "true",
        })
        assert r_ephemeral.returncode == 0, r_ephemeral.stderr + r_ephemeral.stdout
        assert ephemeral_docs.is_dir()

        # Missing R2 credentials fail before DDL without leaking secrets
        r_missing = _run_lifespan({**common, "R2_ACCESS_KEY_ID": "only-key", "R2_SECRET_ACCESS_KEY": "super-secret-value-xyz"})
        assert r_missing.returncode != 0
        assert "DDL_CALLED: False" in r_missing.stdout
        assert "R2_BUCKET_NAME" in r_missing.stdout
        assert "super-secret-value-xyz" not in r_missing.stdout + r_missing.stderr

        # Valid R2 config passes startup validation without making network calls
        r_ok = _run_lifespan({
            **common,
            "DATABASE_URL": f"sqlite:///{(base / 't2.db').as_posix()}",
            "R2_ACCOUNT_ID": "acct123",
            "R2_BUCKET_NAME": "private-docs",
            "R2_ACCESS_KEY_ID": "ak123",
            "R2_SECRET_ACCESS_KEY": "sk123",
            "R2_KEY_PREFIX": "/campus/docs/",
        })
        assert r_ok.returncode == 0, r_ok.stderr + r_ok.stdout


def test_r2_upload_streaming_fallback_and_rollback():
    with tempfile.TemporaryDirectory() as tmpdir:
        upload_dir = Path(tmpdir) / "docs"
        upload_dir.mkdir(parents=True, exist_ok=True)
        existing_local = upload_dir / "legacy-doc-001.pdf"
        existing_local.write_bytes(b"%PDF-1.4 legacy local content")

        fake_s3 = FakeS3Client()
        captured_clients, restore_boto3 = _install_fake_boto3(fake_s3)
        db, stu_u, inc1, _ = _make_memory_db()
        req = _dummy_request()

        try:
            with patch.object(config, "APP_ENV", "production"), \
                 patch.object(config, "DOCUMENT_STORAGE_BACKEND", "r2"), \
                 patch.object(config, "UPLOAD_DIR", upload_dir), \
                 patch.object(config, "R2_ACCOUNT_ID", "acct999"), \
                 patch.object(config, "R2_ENDPOINT_URL", "https://acct999.r2.cloudflarestorage.com"), \
                 patch.object(config, "R2_BUCKET_NAME", "campus-private-bucket"), \
                 patch.object(config, "R2_ACCESS_KEY_ID", "key999"), \
                 patch.object(config, "R2_SECRET_ACCESS_KEY", "secret999"), \
                 patch.object(config, "R2_KEY_PREFIX", "outpass_docs/"):

                # 1. R2 upload uses generated UUID key + prefix, private bucket, no public ACL, DB keeps flat name
                payload = b"%PDF-1.7 " + (b"B" * (storage_service.STREAM_CHUNK_SIZE + 512))
                res = asyncio.run(create_outpass(
                    req, "Medical", "R2 upload", "2026-12-20", "11:00", "15:00", False,
                    _make_upload("prescription.pdf", payload), stu_u, db
                ))
                assert res.status_code == 200
                op = db.query(OutPassRequest).first()
                assert op.supporting_doc_path.endswith(".pdf")
                assert not op.supporting_doc_path.startswith("outpass_docs/")
                assert op.supporting_doc_name == "prescription.pdf"
                assert not (upload_dir / op.supporting_doc_path).exists()

                assert len(fake_s3.put_calls) == 1
                put_kw = fake_s3.put_calls[0]
                assert "ACL" not in put_kw
                assert put_kw["Bucket"] == "campus-private-bucket"
                assert put_kw["Key"] == f"outpass_docs/{op.supporting_doc_path}"
                assert put_kw["ContentType"] == "application/pdf"

                svc_name, cli_kw = captured_clients[-1]
                assert svc_name == "s3"
                assert cli_kw["region_name"] == "auto"
                assert cli_kw["endpoint_url"] == "https://acct999.r2.cloudflarestorage.com"
                assert cli_kw["config"].signature_version == "s3v4"

                # 2. Streaming download reads bounded chunks and closes body reliably
                dl_res = view_outpass_document(op.id, inc1, db)
                assert isinstance(dl_res, StreamingResponse)
                assert dl_res.headers["x-content-type-options"] == "nosniff"
                assert dl_res.headers["content-disposition"].startswith("inline;")

                async def _consume_stream():
                    chunks = []
                    async for part in dl_res.body_iterator:
                        chunks.append(part)
                    return b"".join(chunks)

                streamed = asyncio.run(_consume_stream())
                assert streamed == payload

                # Verify close on interrupted stream / client disconnect
                fake_s3.fail_stream = True
                chunk_gen, _ = storage_service.open_r2_document_stream(op.supporting_doc_path)
                first_chunk = next(chunk_gen)
                assert len(first_chunk) <= storage_service.STREAM_CHUNK_SIZE
                chunk_gen.close()
                fake_s3.fail_stream = False

                # Verify FakeStreamingBody.close() called when stream raises mid-read
                tracked_bodies = []
                orig_get = fake_s3.get_object

                def _tracking_get(**kw):
                    r = orig_get(**kw)
                    tracked_bodies.append(r["_fake_body"])
                    return r

                fake_s3.get_object = _tracking_get
                fake_s3.fail_stream = True
                bad_gen, _ = storage_service.open_r2_document_stream(op.supporting_doc_path)
                try:
                    list(bad_gen)
                    raise AssertionError("Expected interruption error")
                except RuntimeError:
                    pass
                assert tracked_bodies[-1].closed is True
                fake_s3.fail_stream = False
                fake_s3.get_object = orig_get

                # 3. Legacy fallback only when R2 reports missing object
                op_legacy = OutPassRequest(
                    request_number="OP-LEG-DOC-1",
                    student_id=op.student_id,
                    reason_category="Medical",
                    reason_details="Legacy doc",
                    exit_date="2026-12-20",
                    exit_time="11:00",
                    supporting_doc_path="legacy-doc-001.pdf",
                    supporting_doc_name="Legacy Report.pdf",
                    status=OutPassStatus.PENDING,
                )
                db.add(op_legacy)
                db.commit()

                leg_res = view_outpass_document(op_legacy.id, inc1, db)
                assert isinstance(leg_res, FileResponse)
                assert Path(leg_res.path) == existing_local.resolve()
                assert existing_local.is_file()

                # 4. Non-missing R2 error (AccessDenied) must NOT fall back to local storage or leak bucket/key
                fake_s3.get_error = FakeClientError("AccessDenied", 403)
                try:
                    view_outpass_document(op_legacy.id, inc1, db)
                    raise AssertionError("Expected 500")
                except HTTPException as exc:
                    assert exc.status_code == 500
                    assert "campus-private-bucket" not in exc.detail
                    assert "secret999" not in exc.detail
                    assert "legacy-doc-001.pdf" not in exc.detail
                fake_s3.get_error = None

                # 5. Failed DB commit cleans up ONLY the newly uploaded R2 object, preserving existing files
                fake_s3.delete_calls.clear()
                pre_keys = set(fake_s3.objects.keys())
                with patch.object(db, "commit", side_effect=RuntimeError("Simulated DB commit failure")):
                    try:
                        asyncio.run(create_outpass(
                            req, "Medical", "Rollback test", "2026-12-20", "11:00", "15:00", False,
                            _make_upload("rollback.pdf", b"%PDF-1.4 new upload"), stu_u, db
                        ))
                        raise AssertionError("Expected RuntimeError")
                    except RuntimeError as exc:
                        assert "Simulated DB commit failure" in str(exc)

                assert len(fake_s3.delete_calls) == 1
                deleted_key = fake_s3.delete_calls[0]["Key"]
                assert deleted_key not in pre_keys
                assert set(fake_s3.objects.keys()) == pre_keys
                assert existing_local.is_file()
        finally:
            restore_boto3()
            db.close()


def test_production_ephemeral_local_preserves_private_access_and_validation():
    with tempfile.TemporaryDirectory() as tmpdir:
        upload_dir = Path(tmpdir) / "prod_ephemeral_docs"
        upload_dir.mkdir(parents=True, exist_ok=True)
        db, stu_u, inc1, inc2 = _make_memory_db()
        req = _dummy_request()

        try:
            with patch.object(config, "APP_ENV", "production"), \
                 patch.object(config, "DOCUMENT_STORAGE_BACKEND", "local"), \
                 patch.object(config, "ALLOW_EPHEMERAL_LOCAL_STORAGE", True), \
                 patch.object(config, "UPLOAD_DIR", upload_dir):
                storage_service.validate_storage_config()

                # Validation still rejects invalid files in opted-in production local mode
                r_bad = asyncio.run(create_outpass(
                    req, "Medical", "Bad sig", "2026-12-20", "11:00", "15:00", False,
                    _make_upload("fake.pdf", b"not-a-pdf"), stu_u, db
                ))
                assert r_bad.status_code == 400
                assert list(upload_dir.iterdir()) == []

                pdf_bytes = b"%PDF-1.4 production ephemeral doc"
                res = asyncio.run(create_outpass(
                    req, "Medical", "Clinic visit", "2026-12-20", "11:00", "15:00", False,
                    _make_upload("clinic.pdf", pdf_bytes), stu_u, db
                ))
                assert res.status_code == 200
                op = db.query(OutPassRequest).first()
                assert (upload_dir / op.supporting_doc_path).is_file()

                # Unassigned faculty remains blocked
                try:
                    view_outpass_document(op.id, inc2, db)
                    raise AssertionError("Expected 403")
                except HTTPException as exc:
                    assert exc.status_code == 403

                # Assigned faculty downloads through authenticated FileResponse
                dl = view_outpass_document(op.id, inc1, db)
                assert isinstance(dl, FileResponse)
                assert dl.headers["x-content-type-options"] == "nosniff"
                assert "inline;" in dl.headers["content-disposition"]

                # Private upload dir is never mounted publicly
                mount_paths = {getattr(r, "path", None) for r in app_main.app.routes}
                assert "/private_uploads" not in mount_paths
                assert "/uploads" not in mount_paths
        finally:
            db.close()


if __name__ == "__main__":
    test_local_development_upload_download_and_validation()
    test_production_startup_validation()
    test_production_ephemeral_local_preserves_private_access_and_validation()
    test_r2_upload_streaming_fallback_and_rollback()
    print("ALL DOCUMENT STORAGE TESTS PASSED!")
