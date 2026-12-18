"""
Safe, isolated in-memory tests for campus IST -> UTC storage, boundary checks,
IST display formatting, legacy HOD-IST display compatibility, and invalid date/time rejection.

Uses sqlite:///:memory: only; never reads or modifies campus_management.db.
"""
import asyncio
import json
import os
import sys
from datetime import datetime, timedelta

from fastapi import Request
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.database import Base
from app.models import (
    CampusStatus,
    CollegeConfig,
    Department,
    GateAuthorization,
    OutPassRequest,
    OutPassStatus,
    StudentProfile,
    User,
    UserRole,
)
from app.routers.gate_routes import (
    _evaluate_authorization_status,
    _serialize_authorization,
    gate_lookup,
    get_sync_cache,
)
from app.routers.hod_routes import hod_decision
from app.routers import student_routes
from app.routers.student_routes import (
    check_closing_reminder,
    create_emergency_outpass,
    create_outpass,
    student_dashboard,
)
from app.templates_env import format_auth_datetime, format_datetime
from app.timezone_utils import (
    CAMPUS_TZ,
    is_legacy_ist_authorization,
    ist_to_utc_naive,
    parse_ist_outpass_datetime,
    utc_naive_to_ist,
)


def _make_memory_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return Session()


def _make_dummy_request() -> Request:
    return Request(scope={"type": "http", "headers": [], "client": ("127.0.0.1", 0)})


def _seed_users_and_student(db):
    hod_user = User(
        username="hod_tz",
        email="hod@tz.test",
        hashed_password="x",
        full_name="HOD TZ",
        role=UserRole.HOD,
    )
    sec_user = User(
        username="sec_tz",
        email="sec@tz.test",
        hashed_password="x",
        full_name="Security TZ",
        role=UserRole.SECURITY,
    )
    stu_user = User(
        username="stu_tz",
        email="stu@tz.test",
        hashed_password="x",
        full_name="Student TZ",
        role=UserRole.STUDENT,
    )
    db.add_all([hod_user, sec_user, stu_user])
    db.flush()

    dept = Department(code="CSE", name="Computer Science", primary_hod_id=hod_user.id)
    db.add(dept)
    db.flush()

    student = StudentProfile(
        user_id=stu_user.id,
        roll_number="TZ001",
        department_id=dept.id,
        qr_token="STU-QR-TZ001",
        current_campus_status=CampusStatus.INSIDE,
        parent_name="Parent TZ",
        parent_phone="9999999990",
    )
    db.add(student)
    db.commit()
    return hod_user, sec_user, stu_user, student


def test_ist_to_utc_conversion_and_boundaries():
    db = _make_memory_session()
    try:
        hod_user, sec_user, _, student = _seed_users_and_student(db)
        req = _make_dummy_request()

        # 15:00 IST exit -> valid_from is 14:30 IST = 09:00 UTC; 17:30 IST return -> valid_until is 12:00 UTC
        outpass = OutPassRequest(
            request_number="OP-TZ-001",
            student_id=student.id,
            reason_category="Medical",
            reason_details="IST conversion test",
            exit_date="2026-12-11",
            exit_time="15:00",
            expected_return_time="17:30",
            status=OutPassStatus.RECOMMENDED,
        )
        db.add(outpass)
        db.commit()
        db.refresh(outpass)

        resp = hod_decision(
            outpass_id=outpass.id,
            request=req,
            decision="APPROVED",
            remarks="Approved in IST",
            is_backup_action=False,
            user=hod_user,
            db=db,
        )
        assert resp.status_code == 200
        assert json.loads(resp.body)["success"] is True

        auth = db.query(GateAuthorization).filter(GateAuthorization.outpass_id == outpass.id).first()
        assert auth is not None
        assert auth.valid_from == datetime(2026, 12, 11, 9, 0, 0), f"Expected 09:00 UTC, got {auth.valid_from}"
        assert auth.valid_until == datetime(2026, 12, 11, 12, 0, 0), f"Expected 12:00 UTC, got {auth.valid_until}"
        assert is_legacy_ist_authorization(auth) is False

        # Boundary checks in naive UTC
        status_before, msg_before, perm_before = _evaluate_authorization_status(
            auth, datetime(2026, 12, 11, 8, 59, 59)
        )
        assert status_before == "NOT_YET_VALID"
        assert perm_before is False
        assert "02:30 PM" in msg_before

        status_start, _, perm_start = _evaluate_authorization_status(
            auth, datetime(2026, 12, 11, 9, 0, 0)
        )
        assert status_start == "APPROVED_VALID"
        assert perm_start is True

        status_end, _, perm_end = _evaluate_authorization_status(
            auth, datetime(2026, 12, 11, 12, 0, 0)
        )
        assert status_end == "APPROVED_VALID"
        assert perm_end is True

        status_after, msg_after, perm_after = _evaluate_authorization_status(
            auth, datetime(2026, 12, 11, 12, 0, 1)
        )
        assert status_after == "EXPIRED"
        assert perm_after is False
        assert "05:30 PM" in msg_after

        # IST display formatting
        serialized = _serialize_authorization(auth)
        assert serialized["valid_from"] == "11-Dec-2026 02:30 PM"
        assert serialized["valid_until"] == "11-Dec-2026 05:30 PM"
        assert format_auth_datetime(auth, "valid_from") == "11-Dec-2026 02:30 PM"
        assert format_auth_datetime(auth, "valid_until") == "11-Dec-2026 05:30 PM"
        assert format_datetime(datetime(2026, 12, 11, 3, 0, 0), "%I:%M %p") == "08:30 AM"

        # Offline sync-cache remains explicit UTC ('Z')
        cache_resp = get_sync_cache(user=sec_user, db=db)
        cache_data = json.loads(cache_resp.body)
        cached_item = next(a for a in cache_data["active_authorizations"] if a["auth_code"] == auth.auth_code)
        assert cached_item["valid_from"] == "2026-12-11T09:00:00Z"
        assert cached_item["valid_until"] == "2026-12-11T12:00:00Z"

        # Student dashboard excludes expired 2026-12-11 pass and renders non-expired auth in IST
        stu_user = db.query(User).filter(User.id == student.user_id).first()
        expired_dash_html = student_dashboard(request=req, user=stu_user, db=db).body.decode("utf-8")
        assert auth.auth_code not in expired_dash_html

        future_date = (datetime.utcnow() + timedelta(days=2)).strftime("%Y-%m-%d")
        op_active = OutPassRequest(
            request_number="OP-TZ-DASH",
            student_id=student.id,
            reason_category="Medical",
            reason_details="Dashboard IST render test",
            exit_date=future_date,
            exit_time="15:00",
            expected_return_time="17:30",
            status=OutPassStatus.RECOMMENDED,
        )
        db.add(op_active)
        db.commit()
        db.refresh(op_active)
        assert hod_decision(
            outpass_id=op_active.id,
            request=req,
            decision="APPROVED",
            remarks="Approved",
            is_backup_action=False,
            user=hod_user,
            db=db,
        ).status_code == 200
        expected_day_label = datetime.strptime(future_date, "%Y-%m-%d").strftime("%d-%b-%Y")
        dash_resp = student_dashboard(request=req, user=stu_user, db=db)
        assert dash_resp.status_code == 200
        dash_html = dash_resp.body.decode("utf-8")
        assert f"{expected_day_label} 02:30 PM" in dash_html
        assert f"{expected_day_label} 05:30 PM" in dash_html

        # HOD approval without expected_return_time falls back to valid_from + 4h in UTC
        op_no_ret = OutPassRequest(
            request_number="OP-TZ-NORET",
            student_id=student.id,
            reason_category="Personal",
            reason_details="4h fallback test",
            exit_date="2026-12-11",
            exit_time="14:30",
            expected_return_time=None,
            status=OutPassStatus.RECOMMENDED,
        )
        db.add(op_no_ret)
        db.commit()
        db.refresh(op_no_ret)

        resp_no_ret = hod_decision(
            outpass_id=op_no_ret.id,
            request=req,
            decision="APPROVED",
            remarks="",
            is_backup_action=False,
            user=hod_user,
            db=db,
        )
        assert resp_no_ret.status_code == 200
        auth_no_ret = db.query(GateAuthorization).filter(GateAuthorization.outpass_id == op_no_ret.id).first()
        assert auth_no_ret.valid_from == datetime(2026, 12, 11, 8, 30, 0)
        assert auth_no_ret.valid_until == datetime(2026, 12, 11, 12, 30, 0)
    finally:
        db.close()


def test_historical_authorization_display_compatibility():
    db = _make_memory_session()
    try:
        hod_user, _, _, student = _seed_users_and_student(db)

        # 1. Legacy pre-fix HOD-created row stored as naive IST (14:00..17:30)
        op_legacy = OutPassRequest(
            request_number="OP-LEG-001",
            student_id=student.id,
            reason_category="Personal",
            reason_details="Legacy IST row",
            exit_date="2026-10-18",
            exit_time="14:30",
            expected_return_time="17:30",
            status=OutPassStatus.APPROVED,
            hod_id=hod_user.id,
            hod_decision="APPROVED",
        )
        db.add(op_legacy)
        db.flush()

        auth_legacy = GateAuthorization(
            outpass_id=op_legacy.id,
            student_id=student.id,
            auth_code="AUTH-LEG-IST",
            valid_from=datetime(2026, 10, 18, 14, 0, 0),
            valid_until=datetime(2026, 10, 18, 17, 30, 0),
            is_used=False,
        )
        db.add(auth_legacy)

        # 2. Seeded UTC row stored as naive UTC (05:29:59.006381 .. 10:29:59.006381 UTC -> 10:59 AM .. 03:59 PM IST)
        op_seeded = OutPassRequest(
            request_number="OP-SEED-001",
            student_id=student.id,
            reason_category="Medical",
            reason_details="Seeded UTC row",
            exit_date="2026-10-18",
            exit_time="06:29",
            expected_return_time="09:29",
            status=OutPassStatus.APPROVED,
            hod_id=hod_user.id,
            hod_decision="APPROVED",
        )
        db.add(op_seeded)
        db.flush()

        auth_seeded = GateAuthorization(
            outpass_id=op_seeded.id,
            student_id=student.id,
            auth_code="AUTH-PASS-1-SEED",
            valid_from=datetime(2026, 10, 18, 5, 29, 59, 6381),
            valid_until=datetime(2026, 10, 18, 10, 29, 59, 6381),
            is_used=False,
        )
        db.add(auth_seeded)

        # 3. Legacy HOD-IST row without expected_return_time (valid_from + 4h)
        op_legacy_noret = OutPassRequest(
            request_number="OP-LEG-NORET",
            student_id=student.id,
            reason_category="Personal",
            reason_details="Legacy IST 4h row",
            exit_date="2026-10-18",
            exit_time="14:30",
            expected_return_time=None,
            status=OutPassStatus.APPROVED,
            hod_id=hod_user.id,
            hod_decision="APPROVED",
        )
        db.add(op_legacy_noret)
        db.flush()

        auth_legacy_noret = GateAuthorization(
            outpass_id=op_legacy_noret.id,
            student_id=student.id,
            auth_code="AUTH-LEG-NORET",
            valid_from=datetime(2026, 10, 18, 14, 0, 0),
            valid_until=datetime(2026, 10, 18, 18, 0, 0),
            is_used=False,
        )
        db.add(auth_legacy_noret)

        # 4. Seeded UTC row with zero seconds/microseconds and hod_id=None
        op_utc_zero_us = OutPassRequest(
            request_number="OP-UTC-ZERO",
            student_id=student.id,
            reason_category="Medical",
            reason_details="UTC zero-microsecond row",
            exit_date="2026-10-18",
            exit_time="14:30",
            expected_return_time="17:30",
            status=OutPassStatus.APPROVED,
            hod_id=None,
        )
        db.add(op_utc_zero_us)
        db.flush()

        auth_utc_zero_us = GateAuthorization(
            outpass_id=op_utc_zero_us.id,
            student_id=student.id,
            auth_code="AUTH-UTC-ZERO",
            valid_from=datetime(2026, 10, 18, 9, 0, 0),
            valid_until=datetime(2026, 10, 18, 12, 0, 0),
            is_used=False,
        )
        db.add(auth_utc_zero_us)
        db.commit()

        assert is_legacy_ist_authorization(auth_legacy) is True
        legacy_ser = _serialize_authorization(auth_legacy)
        assert legacy_ser["valid_from"] == "18-Oct-2026 02:00 PM"
        assert legacy_ser["valid_until"] == "18-Oct-2026 05:30 PM"
        assert format_auth_datetime(auth_legacy, "valid_from") == "18-Oct-2026 02:00 PM"

        assert is_legacy_ist_authorization(auth_seeded) is False
        seeded_ser = _serialize_authorization(auth_seeded)
        assert seeded_ser["valid_from"] == "18-Oct-2026 10:59 AM"
        assert seeded_ser["valid_until"] == "18-Oct-2026 03:59 PM"
        assert format_auth_datetime(auth_seeded, "valid_from") == "18-Oct-2026 10:59 AM"

        assert is_legacy_ist_authorization(auth_legacy_noret) is True
        legacy_noret_ser = _serialize_authorization(auth_legacy_noret)
        assert legacy_noret_ser["valid_from"] == "18-Oct-2026 02:00 PM"
        assert legacy_noret_ser["valid_until"] == "18-Oct-2026 06:00 PM"

        assert is_legacy_ist_authorization(auth_utc_zero_us) is False
        utc_zero_ser = _serialize_authorization(auth_utc_zero_us)
        assert utc_zero_ser["valid_from"] == "18-Oct-2026 02:30 PM"
        assert utc_zero_ser["valid_until"] == "18-Oct-2026 05:30 PM"
    finally:
        db.close()


def test_invalid_datetime_rejection_no_silent_fallback():
    db = _make_memory_session()
    try:
        hod_user, _, stu_user, student = _seed_users_and_student(db)
        req = _make_dummy_request()

        # 1. Invalid exit_date/exit_time in hod_decision -> 400 and NO GateAuthorization created
        bad_cases = [
            ("not-a-date", "14:30", None),
            ("2026-12-11", "25:99", None),
            ("", "14:30", None),
            ("2026-12-11", "15:00", "bad-time"),
            ("2026-12-11", "15:00", "14:00"),  # return <= valid_from (14:30)
        ]
        for idx, (d, t, r) in enumerate(bad_cases):
            op = OutPassRequest(
                request_number=f"OP-BAD-{idx}",
                student_id=student.id,
                reason_category="Other",
                reason_details="Bad date test",
                exit_date=d,
                exit_time=t,
                expected_return_time=r,
                status=OutPassStatus.RECOMMENDED,
            )
            db.add(op)
            db.commit()
            db.refresh(op)

            resp = hod_decision(
                outpass_id=op.id,
                request=req,
                decision="APPROVED",
                remarks="",
                is_backup_action=False,
                user=hod_user,
                db=db,
            )
            assert resp.status_code == 400
            assert json.loads(resp.body)["success"] is False
            db.refresh(op)
            assert op.status == OutPassStatus.RECOMMENDED
            assert db.query(GateAuthorization).filter(GateAuthorization.outpass_id == op.id).first() is None

        # 2. Invalid date/time in student create_outpass -> 400
        async def _run_student_bad():
            r1 = await create_outpass(
                request=req,
                reason_category="Medical",
                reason_details="Bad date",
                exit_date="2026-13-45",
                exit_time="14:30",
                expected_return_time="17:30",
                parent_contact_required=False,
                document=None,
                user=stu_user,
                db=db,
            )
            assert r1.status_code == 400
            r2 = await create_outpass(
                request=req,
                reason_category="Medical",
                reason_details="Return before exit",
                exit_date="2026-12-11",
                exit_time="15:00",
                expected_return_time="14:00",
                parent_contact_required=False,
                document=None,
                user=stu_user,
                db=db,
            )
            assert r2.status_code == 400

        asyncio.run(_run_student_bad())

        # Direct helper sanity
        dt_ist = parse_ist_outpass_datetime("2026-12-11", "14:30")
        assert dt_ist.tzinfo == CAMPUS_TZ
        assert ist_to_utc_naive(dt_ist) == datetime(2026, 12, 11, 9, 0, 0)
        assert utc_naive_to_ist(datetime(2026, 12, 11, 12, 0, 0)).strftime("%H:%M") == "17:30"
    finally:
        db.close()


def test_student_submissions_and_closing_reminder_ist():
    db = _make_memory_session()
    try:
        _, _, stu_user, student = _seed_users_and_student(db)
        req = _make_dummy_request()

        db.add_all([
            CollegeConfig(config_key="COLLEGE_CLOSING_TIME", config_value="16:30"),
            CollegeConfig(config_key="CLOSING_REMINDER_MINUTES", config_value="30"),
        ])
        db.commit()

        orig_campus_now = student_routes.campus_now_ist
        try:
            # 23:15 IST (17:45 UTC): verify emergency out-pass records IST date/time, not UTC
            fixed_emergency_ist = datetime(2026, 12, 11, 23, 15, 0, tzinfo=CAMPUS_TZ)
            student_routes.campus_now_ist = lambda: fixed_emergency_ist

            async def _run_valid_submissions():
                normal_resp = await create_outpass(
                    request=req,
                    reason_category="Medical Appointment",
                    reason_details="Normal out-pass IST submission",
                    exit_date="2026-12-11",
                    exit_time="15:00",
                    expected_return_time="17:30",
                    parent_contact_required=False,
                    document=None,
                    user=stu_user,
                    db=db,
                )
                assert normal_resp.status_code == 200
                normal_data = json.loads(normal_resp.body)
                assert normal_data["success"] is True

                emg_resp = await create_emergency_outpass(
                    request=req,
                    reason_details="Acute medical emergency test",
                    user=stu_user,
                    db=db,
                )
                assert emg_resp.status_code == 200
                emg_data = json.loads(emg_resp.body)
                assert emg_data["success"] is True
                return normal_data["request_number"], emg_data["request_number"]

            normal_req_no, emg_req_no = asyncio.run(_run_valid_submissions())
            normal_op = db.query(OutPassRequest).filter(OutPassRequest.request_number == normal_req_no).first()
            assert normal_op.exit_date == "2026-12-11"
            assert normal_op.exit_time == "15:00"
            assert normal_op.expected_return_time == "17:30"

            emg_op = db.query(OutPassRequest).filter(OutPassRequest.request_number == emg_req_no).first()
            assert emg_op.request_type == "EMERGENCY"
            assert emg_op.exit_date == "2026-12-11"
            assert emg_op.exit_time == "23:15"

            # Closing reminder check in IST: 16:15 IST -> True; 10:45 IST -> False
            student_routes.campus_now_ist = lambda: datetime(2026, 12, 11, 16, 15, 0, tzinfo=CAMPUS_TZ)
            assert check_closing_reminder(db, student) is True

            student_routes.campus_now_ist = lambda: datetime(2026, 12, 11, 10, 45, 0, tzinfo=CAMPUS_TZ)
            assert check_closing_reminder(db, student) is False
        finally:
            student_routes.campus_now_ist = orig_campus_now
    finally:
        db.close()


def test_normal_outpass_time_comparisons():
    db = _make_memory_session()
    try:
        hod_user, _, stu_user, _ = _seed_users_and_student(db)
        req = _make_dummy_request()

        async def _submit(exit_date, exit_time, expected_return_time):
            return await create_outpass(
                request=req,
                reason_category="Medical Appointment",
                reason_details="Time validation test",
                exit_date=exit_date,
                exit_time=exit_time,
                expected_return_time=expected_return_time,
                parent_contact_required=False,
                document=None,
                user=stu_user,
                db=db,
            )

        async def _run_cases():
            # 11:00 AM to 3:00 PM (both 24h and 12h inputs) must succeed and store canonical HH:MM
            for e_in, r_in in [("11:00", "15:00"), ("11:00 AM", "3:00 PM")]:
                res = await _submit("2026-12-12", e_in, r_in)
                assert res.status_code == 200
                payload = json.loads(res.body)
                assert payload["success"] is True
                op = db.query(OutPassRequest).filter(OutPassRequest.request_number == payload["request_number"]).first()
                assert op.exit_time == "11:00"
                assert op.expected_return_time == "15:00"
                hod_resp = hod_decision(
                    outpass_id=op.id,
                    request=req,
                    decision="APPROVED",
                    remarks="OK",
                    is_backup_action=False,
                    user=hod_user,
                    db=db,
                )
                assert hod_resp.status_code == 200

            # 11:00 AM to 10:00 AM and 11:00 AM to 11:00 AM must fail
            for e_bad, r_bad in [("11:00", "10:00"), ("11:00 AM", "10:00 AM"), ("11:00", "11:00"), ("11:00 AM", "11:00 AM")]:
                res = await _submit("2026-12-12", e_bad, r_bad)
                assert res.status_code == 400
                assert "Expected return time must be later than exit time" in json.loads(res.body)["message"]

            # Noon (12:00 PM -> 12:00) and Midnight (12:00 AM -> 00:00) handling
            valid_noon_midnight = [
                ("12:00 AM", "11:00 AM", "00:00", "11:00"),
                ("00:00", "11:00", "00:00", "11:00"),
                ("11:00 AM", "12:00 PM", "11:00", "12:00"),
                ("12:00 PM", "3:00 PM", "12:00", "15:00"),
            ]
            for e_in, r_in, e_exp, r_exp in valid_noon_midnight:
                res = await _submit("2026-12-12", e_in, r_in)
                assert res.status_code == 200
                req_no = json.loads(res.body)["request_number"]
                op = db.query(OutPassRequest).filter(OutPassRequest.request_number == req_no).first()
                assert op.exit_time == e_exp
                assert op.expected_return_time == r_exp

            invalid_noon_midnight = [
                ("11:00 AM", "12:00 AM"),
                ("12:00 PM", "12:00 AM"),
                ("12:00 PM", "12:00 PM"),
                ("12:00", "00:00"),
            ]
            for e_in, r_in in invalid_noon_midnight:
                res = await _submit("2026-12-12", e_in, r_in)
                assert res.status_code == 400

            # Missing or malformed date/time values must fail cleanly
            malformed = [
                ("", "11:00", "15:00"),
                ("2026-12-12", "", "15:00"),
                ("2026-12-12", "13:00 PM", "15:00"),
                ("2026-12-12", "00:00 AM", "15:00"),
                ("2026-12-12", "11:00", "bad-time"),
                ("2026-13-45", "11:00", "15:00"),
            ]
            for d_in, e_in, r_in in malformed:
                res = await _submit(d_in, e_in, r_in)
                assert res.status_code == 400

        asyncio.run(_run_cases())
    finally:
        db.close()


def test_student_dashboard_and_gate_lookup_selection():
    req = _make_dummy_request()

    # 1. Identical valid_until: newer authorization wins in dashboard & gate_lookup; old pending does not shadow newer approved
    db = _make_memory_session()
    try:
        hod_user, sec_user, stu_user, student = _seed_users_and_student(db)
        now = datetime.utcnow()

        op_old_pending = OutPassRequest(
            request_number="OP-OLD-PEND",
            student_id=student.id,
            reason_category="Personal",
            reason_details="Stale pending pass",
            exit_date="2026-10-18",
            exit_time="14:30",
            status=OutPassStatus.PENDING,
            created_at=now - timedelta(days=30),
        )
        op_older_approved = OutPassRequest(
            request_number="OP-TIE-OLD",
            student_id=student.id,
            reason_category="Medical",
            reason_details="Older approved pass",
            exit_date="2026-12-12",
            exit_time="12:00",
            expected_return_time="15:00",
            status=OutPassStatus.APPROVED,
            hod_id=hod_user.id,
            created_at=now - timedelta(hours=2),
        )
        op_newer_approved = OutPassRequest(
            request_number="OP-TIE-NEW",
            student_id=student.id,
            reason_category="Medical",
            reason_details="Newer approved pass",
            exit_date="2026-12-12",
            exit_time="11:00",
            expected_return_time="15:00",
            status=OutPassStatus.APPROVED,
            hod_id=hod_user.id,
            created_at=now - timedelta(hours=1),
        )
        db.add_all([op_old_pending, op_older_approved, op_newer_approved])
        db.flush()

        shared_until = now + timedelta(hours=4)
        auth_old = GateAuthorization(
            outpass_id=op_older_approved.id,
            student_id=student.id,
            auth_code="AUTH-TIE-OLD",
            valid_from=now - timedelta(minutes=10),
            valid_until=shared_until,
            is_used=False,
        )
        auth_new = GateAuthorization(
            outpass_id=op_newer_approved.id,
            student_id=student.id,
            auth_code="AUTH-TIE-NEW",
            valid_from=now - timedelta(minutes=30),
            valid_until=shared_until,
            is_used=False,
        )
        db.add_all([auth_old, auth_new])
        db.commit()

        dash_html = student_dashboard(request=req, user=stu_user, db=db).body.decode("utf-8")
        assert "AUTH-TIE-NEW" in dash_html
        assert "AUTH-TIE-OLD" not in dash_html
        assert "Tracking Request: <strong>OP-TIE-NEW</strong>" in dash_html
        assert "Tracking Request: <strong>OP-OLD-PEND</strong>" not in dash_html
        assert "OP-OLD-PEND" in dash_html
        assert f'data-outpass-id="{op_old_pending.id}"' in dash_html

        lookup_data = json.loads(gate_lookup(query=student.qr_token, user=sec_user, db=db).body)
        assert lookup_data["authorization"]["auth_code"] == "AUTH-TIE-NEW"
    finally:
        db.close()

    # 2. Currently valid authorization preferred over upcoming authorization with later expiry
    db = _make_memory_session()
    try:
        hod_user, _, stu_user, student = _seed_users_and_student(db)
        now = datetime.utcnow()

        op_curr = OutPassRequest(
            request_number="OP-CURR",
            student_id=student.id,
            reason_category="Medical",
            reason_details="Active now",
            exit_date="2026-12-12",
            exit_time="11:00",
            status=OutPassStatus.APPROVED,
            hod_id=hod_user.id,
            created_at=now,
        )
        op_future = OutPassRequest(
            request_number="OP-FUTURE",
            student_id=student.id,
            reason_category="Personal",
            reason_details="Upcoming later",
            exit_date="2026-12-12",
            exit_time="16:00",
            status=OutPassStatus.APPROVED,
            hod_id=hod_user.id,
            created_at=now,
        )
        db.add_all([op_curr, op_future])
        db.flush()

        db.add_all([
            GateAuthorization(
                outpass_id=op_curr.id,
                student_id=student.id,
                auth_code="AUTH-CURR-ACTIVE",
                valid_from=now - timedelta(minutes=15),
                valid_until=now + timedelta(hours=2),
                is_used=False,
            ),
            GateAuthorization(
                outpass_id=op_future.id,
                student_id=student.id,
                auth_code="AUTH-FUTURE-LATER",
                valid_from=now + timedelta(hours=1),
                valid_until=now + timedelta(hours=5),
                is_used=False,
            ),
        ])
        db.commit()

        dash_html = student_dashboard(request=req, user=stu_user, db=db).body.decode("utf-8")
        assert "AUTH-CURR-ACTIVE" in dash_html
        assert "AUTH-FUTURE-LATER" not in dash_html
        # Deterministic id.desc() tie-breaker when created_at timestamps match
        assert "Tracking Request: <strong>OP-FUTURE</strong>" in dash_html
    finally:
        db.close()

    # 3. Upcoming authorization shown when none is currently valid; expired and used excluded
    db = _make_memory_session()
    try:
        hod_user, _, stu_user, student = _seed_users_and_student(db)
        now = datetime.utcnow()

        op_exp = OutPassRequest(
            request_number="OP-EXP",
            student_id=student.id,
            reason_category="Other",
            reason_details="Expired",
            exit_date="2026-12-11",
            exit_time="10:00",
            status=OutPassStatus.APPROVED,
            hod_id=hod_user.id,
            created_at=now - timedelta(days=1),
        )
        op_used = OutPassRequest(
            request_number="OP-USED",
            student_id=student.id,
            reason_category="Other",
            reason_details="Used",
            exit_date="2026-12-12",
            exit_time="09:00",
            status=OutPassStatus.APPROVED,
            hod_id=hod_user.id,
            created_at=now - timedelta(hours=3),
        )
        op_next = OutPassRequest(
            request_number="OP-NEXT",
            student_id=student.id,
            reason_category="Medical",
            reason_details="Next upcoming",
            exit_date="2026-12-12",
            exit_time="14:00",
            status=OutPassStatus.APPROVED,
            hod_id=hod_user.id,
            created_at=now - timedelta(hours=2),
        )
        op_later = OutPassRequest(
            request_number="OP-LATER",
            student_id=student.id,
            reason_category="Personal",
            reason_details="Later upcoming",
            exit_date="2026-12-12",
            exit_time="18:00",
            status=OutPassStatus.APPROVED,
            hod_id=hod_user.id,
            created_at=now - timedelta(hours=1),
        )
        db.add_all([op_exp, op_used, op_next, op_later])
        db.flush()

        db.add_all([
            GateAuthorization(
                outpass_id=op_exp.id,
                student_id=student.id,
                auth_code="AUTH-EXPIRED-OLD",
                valid_from=now - timedelta(hours=6),
                valid_until=now - timedelta(hours=1),
                is_used=False,
            ),
            GateAuthorization(
                outpass_id=op_used.id,
                student_id=student.id,
                auth_code="AUTH-USED-PASS",
                valid_from=now - timedelta(minutes=20),
                valid_until=now + timedelta(hours=2),
                is_used=True,
            ),
            GateAuthorization(
                outpass_id=op_next.id,
                student_id=student.id,
                auth_code="AUTH-NEXT-UPCOMING",
                valid_from=now + timedelta(minutes=30),
                valid_until=now + timedelta(hours=3),
                is_used=False,
            ),
            GateAuthorization(
                outpass_id=op_later.id,
                student_id=student.id,
                auth_code="AUTH-LATER-UPCOMING",
                valid_from=now + timedelta(hours=4),
                valid_until=now + timedelta(hours=7),
                is_used=False,
            ),
        ])
        db.commit()

        dash_html = student_dashboard(request=req, user=stu_user, db=db).body.decode("utf-8")
        assert "AUTH-NEXT-UPCOMING" in dash_html
        assert "AUTH-LATER-UPCOMING" not in dash_html
        assert "AUTH-EXPIRED-OLD" not in dash_html
        assert "AUTH-USED-PASS" not in dash_html

        # Cancel/expire remaining upcoming passes: only expired/used remain -> no active banner
        op_next.status = OutPassStatus.CANCELLED
        op_later.status = OutPassStatus.EXPIRED
        db.commit()

        dash_no_active = student_dashboard(request=req, user=stu_user, db=db).body.decode("utf-8")
        assert "OUT-PASS APPROVED &amp; SANCTIONED" not in dash_no_active
        assert "OUT-PASS APPROVED & SANCTIONED" not in dash_no_active
        assert "AUTH-EXPIRED-OLD" not in dash_no_active
    finally:
        db.close()


if __name__ == "__main__":
    test_ist_to_utc_conversion_and_boundaries()
    test_historical_authorization_display_compatibility()
    test_invalid_datetime_rejection_no_silent_fallback()
    test_student_submissions_and_closing_reminder_ist()
    test_normal_outpass_time_comparisons()
    test_student_dashboard_and_gate_lookup_selection()
    print("ALL TIMEZONE CONSISTENCY TESTS PASSED!")
