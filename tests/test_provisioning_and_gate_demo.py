import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi import Request
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import app.config as config
import app.seed_data as seed_data
from app.auth import hash_password
from app.database import Base
from app.models import Department, FacultyProfile, StudentProfile, User, UserRole
from app.routers.admin_routes import admin_dashboard, create_user
from app.routers.gate_routes import security_dashboard


def _make_memory_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return Session()


def _dummy_request(path: str = "/admin/api/users/create") -> Request:
    return Request(scope={"type": "http", "path": path, "headers": [], "client": ("127.0.0.1", 0)})


def _seed_admin_and_security(db):
    seed_data.ensure_default_departments(db)
    admin_user = User(
        username="admin_prov",
        email="admin.prov@college.edu",
        hashed_password=hash_password("Pass@1234"),
        full_name="Admin Prov",
        role=UserRole.ADMIN,
        is_active=True,
    )
    sec_user = User(
        username="sec_prov",
        email="sec.prov@college.edu",
        hashed_password=hash_password("Pass@1234"),
        full_name="Security Prov",
        role=UserRole.SECURITY,
        is_active=True,
    )
    db.add_all([admin_user, sec_user])
    db.commit()
    dept = db.query(Department).filter(Department.code == "CSE").first()
    return admin_user, sec_user, dept


def test_student_creation_requires_roll_number_and_department():
    db = _make_memory_db()
    try:
        admin_user, _, dept = _seed_admin_and_security(db)
        initial_user_count = db.query(User).count()

        # Missing / blank roll numbers rejected before User creation
        for bad_roll in (None, "", "   "):
            res = create_user(
                request=_dummy_request(),
                username="stu_noroll",
                email="stu.noroll@college.edu",
                password="Password@123",
                full_name="No Roll Student",
                role="STUDENT",
                phone=None,
                roll_number=bad_roll,
                department_id=str(dept.id),
                class_id=None,
                parent_name="Parent",
                parent_phone="+91 9999999999",
                user=admin_user,
                db=db,
            )
            assert res.status_code == 400
            payload = json.loads(res.body.decode("utf-8"))
            assert payload["success"] is False
            assert "Roll number is required" in payload["message"]
            assert db.query(User).count() == initial_user_count
            assert db.query(StudentProfile).count() == 0

        # Missing / blank / invalid department rejected before User creation
        for bad_dept, expected_status in ((None, 400), ("", 400), ("   ", 400), ("abc", 400), ("99999", 404)):
            res = create_user(
                request=_dummy_request(),
                username="stu_nodept",
                email="stu.nodept@college.edu",
                password="Password@123",
                full_name="No Dept Student",
                role="STUDENT",
                phone=None,
                roll_number="24CS001",
                department_id=bad_dept,
                class_id=None,
                parent_name="Parent",
                parent_phone="+91 9999999999",
                user=admin_user,
                db=db,
            )
            assert res.status_code == expected_status
            payload = json.loads(res.body.decode("utf-8"))
            assert payload["success"] is False
            assert db.query(User).count() == initial_user_count
            assert db.query(StudentProfile).count() == 0
    finally:
        db.close()


def test_valid_student_creation_and_non_student_provisioning():
    db = _make_memory_db()
    try:
        admin_user, _, dept = _seed_admin_and_security(db)
        with tempfile.TemporaryDirectory() as tmpdir:
            qr_dir = Path(tmpdir) / "qrcodes"
            qr_dir.mkdir(parents=True, exist_ok=True)
            with patch("app.qr_service.QR_CODE_DIR", qr_dir):
                res = create_user(
                    request=_dummy_request(),
                    username="stu_valid",
                    email="stu.valid@college.edu",
                    password="Password@123",
                    full_name="Valid Student",
                    role="STUDENT",
                    phone="+91 9876543210",
                    roll_number=" 24cs002 ",
                    department_id=str(dept.id),
                    class_id=None,
                    parent_name="Guardian",
                    parent_phone="+91 9999999999",
                    user=admin_user,
                    db=db,
                )
                assert res.status_code == 200
                created_user = db.query(User).filter(User.username == "stu_valid").first()
                assert created_user is not None
                profile = db.query(StudentProfile).filter(StudentProfile.user_id == created_user.id).first()
                assert profile is not None
                assert profile.roll_number == "24CS002"
                assert profile.department_id == dept.id
                assert profile.qr_token.startswith("STU-QR-24CS002-")
                assert (qr_dir / "24CS002_qr.png").is_file()

        # Non-student roles continue succeeding without roll_number or department_id
        for uname, role_name, dept_val in (
            ("sec_new", "SECURITY", ""),
            ("adm_new", "ADMIN", None),
            ("fac_nodept", "FACULTY", ""),
            ("hod_withdept", "HOD", str(dept.id)),
        ):
            r = create_user(
                request=_dummy_request(),
                username=uname,
                email=f"{uname}@college.edu",
                password="Password@123",
                full_name=uname,
                role=role_name,
                phone=None,
                roll_number=None,
                department_id=dept_val,
                class_id=None,
                parent_name="Parent",
                parent_phone="+91 9999999999",
                user=admin_user,
                db=db,
            )
            assert r.status_code == 200

        hod_u = db.query(User).filter(User.username == "hod_withdept").first()
        assert db.query(FacultyProfile).filter(FacultyProfile.user_id == hod_u.id).first() is not None

        # Admin dashboard HTML marks department and roll number required initially for STUDENT
        dash_html = admin_dashboard(_dummy_request("/admin/dashboard"), user=admin_user, db=db).body.decode("utf-8")
        assert 'id="new-user-department" class="form-control" required' in dash_html
        assert 'id="new-user-roll-number" class="form-control"' in dash_html
        assert "Please select a department for student accounts." in dash_html
        assert "Roll number is required for student accounts." in dash_html
    finally:
        db.close()


def test_demo_scanner_buttons_hidden_in_production_and_visible_in_development():
    db = _make_memory_db()
    try:
        _, sec_user, _ = _seed_admin_and_security(db)

        with patch.object(config, "APP_ENV", "production"):
            prod_html = security_dashboard(_dummy_request("/gate/dashboard"), user=sec_user, db=db).body.decode("utf-8")
            assert "Demo Scanner Keystrokes:" not in prod_html
            assert "22A91A0542" not in prod_html
            assert "22A91A1208" not in prod_html
            assert 'id="reader"' in prod_html
            assert 'id="manual-scan-input"' in prod_html
            assert "performStudentLookup" in prod_html
            assert "/static/js/scanner.js" in prod_html

        with patch.object(config, "APP_ENV", "development"):
            dev_html = security_dashboard(_dummy_request("/gate/dashboard"), user=sec_user, db=db).body.decode("utf-8")
            assert "Demo Scanner Keystrokes:" in dev_html
            assert "quickLookup('22A91A0501')" in dev_html
            assert "quickLookup('22A91A0542')" in dev_html
            assert "quickLookup('22A91A1208')" in dev_html
            assert 'id="reader"' in dev_html
            assert 'id="manual-scan-input"' in dev_html
    finally:
        db.close()


if __name__ == "__main__":
    test_student_creation_requires_roll_number_and_department()
    test_valid_student_creation_and_non_student_provisioning()
    test_demo_scanner_buttons_hidden_in_production_and_visible_in_development()
    print("ALL PROVISIONING AND GATE DEMO TESTS PASSED!")
