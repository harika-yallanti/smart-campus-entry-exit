import os
import re
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import app.seed_data as seed_data
from fastapi import Request
from app.auth import hash_password, require_roles
from app.database import Base
from app.models import Department, FacultyProfile, StudentProfile, User, UserRole
from app.routers.admin_routes import admin_dashboard, create_user


def _make_memory_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return Session()


def _dummy_request(path: str = "/admin/dashboard") -> Request:
    return Request(scope={"type": "http", "path": path, "headers": [], "client": ("127.0.0.1", 0)})


def test_ensure_default_departments_is_idempotent_and_preserves_existing():
    db = _make_memory_db()
    try:
        seed_data.ensure_default_departments(db)
        depts = db.query(Department).order_by(Department.id.asc()).all()
        assert [(d.code, d.name) for d in depts] == [
            ("CSE", "Computer Science and Engineering"),
            ("IT", "Information Technology"),
            ("ECE", "Electronics and Communication Engineering"),
            ("EEE", "Electrical and Electronics Engineering"),
        ]

        # Re-running does not duplicate
        seed_data.ensure_default_departments(db)
        assert db.query(Department).count() == 4
    finally:
        db.close()

    # Existing custom names, approvers, case variants, and extra departments remain intact
    db2 = _make_memory_db()
    try:
        hod = User(
            username="hod_existing",
            email="hod@t.edu",
            hashed_password="x",
            full_name="Existing HOD",
            role=UserRole.HOD,
            is_active=True,
        )
        stu_u = User(
            username="stu_existing",
            email="stu@t.edu",
            hashed_password="x",
            full_name="Existing Student",
            role=UserRole.STUDENT,
            is_active=True,
        )
        db2.add_all([hod, stu_u])
        db2.flush()

        existing_cse = Department(
            code="CSE",
            name="Computer Science & Engineering",
            description="Existing custom description",
            primary_hod_id=hod.id,
        )
        existing_ece = Department(
            code="ece",
            name="Existing Lowercase ECE",
        )
        existing_mech = Department(
            code="MECH",
            name="Mechanical Engineering",
        )
        db2.add_all([existing_cse, existing_ece, existing_mech])
        db2.flush()

        stu = StudentProfile(
            user_id=stu_u.id,
            roll_number="22ME01",
            department_id=existing_mech.id,
            qr_token="QR-22ME01",
            parent_name="Parent",
            parent_phone="9999999999",
        )
        db2.add(stu)
        db2.commit()

        seed_data.ensure_default_departments(db2)
        all_depts = db2.query(Department).order_by(Department.id.asc()).all()
        assert len(all_depts) == 5
        by_code = {d.code: d for d in all_depts}
        assert by_code["CSE"].name == "Computer Science & Engineering"
        assert by_code["CSE"].primary_hod_id == hod.id
        assert by_code["ece"].name == "Existing Lowercase ECE"
        assert "ECE" not in by_code
        assert by_code["MECH"].name == "Mechanical Engineering"
        assert by_code["IT"].name == "Information Technology"
        assert by_code["EEE"].name == "Electrical and Electronics Engineering"
        assert db2.query(StudentProfile).filter(StudentProfile.id == stu.id).first().department_id == existing_mech.id
    finally:
        db2.close()


def test_bootstrap_production_admin_initializes_departments_on_empty_and_existing_db():
    db = _make_memory_db()
    try:
        env = {
            "BOOTSTRAP_ADMIN_USERNAME": "prod_admin",
            "BOOTSTRAP_ADMIN_EMAIL": "admin@college.edu",
            "BOOTSTRAP_ADMIN_PASSWORD": "StrongAdminPassword!1",
            "BOOTSTRAP_ADMIN_FULL_NAME": "Campus Administrator",
        }
        with patch.dict(os.environ, env, clear=False):
            seed_data.bootstrap_production_admin(db)

        assert db.query(User).count() == 1
        assert db.query(Department).count() == 4

        # Simulate an already-bootstrapped database that had an admin user but missing ECE/EEE
        db.query(Department).filter(Department.code.in_(["ECE", "EEE"])).delete(synchronize_session=False)
        db.commit()
        assert db.query(Department).count() == 2

        with patch.dict(os.environ, {}, clear=False):
            seed_data.bootstrap_production_admin(db)

        codes = [d.code for d in db.query(Department).order_by(Department.id.asc()).all()]
        assert codes == ["CSE", "IT", "ECE", "EEE"]
        assert db.query(User).count() == 1
    finally:
        db.close()


def test_seed_database_includes_all_four_departments_without_breaking_demo_approvers():
    db = _make_memory_db()
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            qr_dir = Path(tmpdir) / "qrcodes"
            qr_dir.mkdir(parents=True, exist_ok=True)
            with patch("app.qr_service.QR_CODE_DIR", qr_dir):
                seed_data.seed_database(db)

        depts = {d.code: d for d in db.query(Department).all()}
        assert set(["CSE", "IT", "ECE", "EEE"]).issubset(depts.keys())
        assert depts["CSE"].primary_hod_id is not None
        assert depts["IT"].primary_hod_id is not None
    finally:
        db.close()


def test_admin_dropdown_renders_all_four_departments_and_provisioning_works():
    db = _make_memory_db()
    try:
        seed_data.ensure_default_departments(db)
        admin_user = User(
            username="admin_dd",
            email="admin_dd@college.edu",
            hashed_password=hash_password("Pass@1234"),
            full_name="Admin DD",
            role=UserRole.ADMIN,
            is_active=True,
        )
        student_user = User(
            username="stu_dd",
            email="stu_dd@college.edu",
            hashed_password=hash_password("Pass@1234"),
            full_name="Student DD",
            role=UserRole.STUDENT,
            is_active=True,
        )
        db.add_all([admin_user, student_user])
        db.commit()

        # Role guard rejects non-admin access
        admin_guard = require_roles([UserRole.ADMIN])
        try:
            admin_guard(_dummy_request(), user=student_user)
            raise AssertionError("Expected 307 redirect for non-admin user")
        except HTTPException as exc:
            assert exc.status_code == 307
            assert exc.headers["Location"] == "/student/dashboard"

        resp = admin_dashboard(_dummy_request(), user=admin_user, db=db)
        html = resp.body.decode("utf-8")
        select_match = re.search(
            r'<select[^>]*id="new-user-department"[^>]*>(.*?)</select>',
            html,
            flags=re.DOTALL,
        )
        assert select_match is not None
        select_html = select_match.group(1)

        depts = db.query(Department).order_by(Department.id.asc()).all()
        for d in depts:
            expected_option = f'<option value="{d.id}">{d.code} - {d.name}</option>'
            assert expected_option in select_html

        # Provision faculty into ECE using the dropdown department ID
        ece = next(d for d in depts if d.code == "ECE")
        res = create_user(
            request=_dummy_request(),
            username="ece_hod",
            email="ece.hod@college.edu",
            password="StrongPassword!1",
            full_name="Dr. ECE HOD",
            role="HOD",
            phone=None,
            roll_number=None,
            department_id=ece.id,
            class_id=None,
            parent_name="Parent",
            parent_phone="+91 9999999999",
            user=admin_user,
            db=db,
        )
        assert res.status_code == 200
        created_hod = db.query(User).filter(User.username == "ece_hod").first()
        fac_profile = db.query(FacultyProfile).filter(FacultyProfile.user_id == created_hod.id).first()
        assert fac_profile is not None and fac_profile.department_id == ece.id
    finally:
        db.close()


if __name__ == "__main__":
    test_ensure_default_departments_is_idempotent_and_preserves_existing()
    test_bootstrap_production_admin_initializes_departments_on_empty_and_existing_db()
    test_seed_database_includes_all_four_departments_without_breaking_demo_approvers()
    test_admin_dropdown_renders_all_four_departments_and_provisioning_works()
    print("ALL DEPARTMENT SETUP TESTS PASSED!")
