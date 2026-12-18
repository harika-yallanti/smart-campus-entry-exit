"""
Safe, isolated in-memory tests for offline sync UTC consistency, ownership validation,
validity window enforcement, and invalid movement type rejection.

Uses sqlite:///:memory: only; never reads or modifies campus_management.db.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

from fastapi import Request
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.database import Base
from app.models import (
    AuditLog,
    CampusStatus,
    Department,
    GateAuthorization,
    GateMovementRecord,
    Notification,
    OutPassRequest,
    OutPassStatus,
    RecordSource,
    StudentProfile,
    User,
    UserRole,
)
from app.routers.gate_routes import (
    _parse_utc_naive,
    _to_utc_iso,
    emergency_offline_exit,
    get_sync_cache,
    record_movement,
    sync_offline_records,
)
from app.schemas import OfflineSyncBatchRequest, OfflineSyncItem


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


def _seed_memory_fixtures(db):
    hod_user = User(
        username="hod_mem",
        email="hod@mem.test",
        hashed_password="x",
        full_name="HOD Officer",
        role=UserRole.HOD,
    )
    sec_user = User(
        username="sec_mem",
        email="sec@mem.test",
        hashed_password="x",
        full_name="Security Officer",
        role=UserRole.SECURITY,
    )
    stu1_user = User(
        username="stu1_mem",
        email="stu1@mem.test",
        hashed_password="x",
        full_name="Student One",
        role=UserRole.STUDENT,
    )
    stu2_user = User(
        username="stu2_mem",
        email="stu2@mem.test",
        hashed_password="x",
        full_name="Student Two",
        role=UserRole.STUDENT,
    )
    stu3_user = User(
        username="stu3_mem",
        email="stu3@mem.test",
        hashed_password="x",
        full_name="Student Three",
        role=UserRole.STUDENT,
    )
    db.add_all([hod_user, sec_user, stu1_user, stu2_user, stu3_user])
    db.flush()

    dept = Department(code="CSE", name="Computer Science", primary_hod_id=hod_user.id)
    db.add(dept)
    db.flush()

    stu1 = StudentProfile(
        user_id=stu1_user.id,
        roll_number="MEM001",
        department_id=dept.id,
        qr_token="STU-QR-MEM001",
        current_campus_status=CampusStatus.INSIDE,
        parent_name="Parent One",
        parent_phone="9999999991",
    )
    stu2 = StudentProfile(
        user_id=stu2_user.id,
        roll_number="MEM002",
        department_id=dept.id,
        qr_token="STU-QR-MEM002",
        current_campus_status=CampusStatus.INSIDE,
        parent_name="Parent Two",
        parent_phone="9999999992",
    )
    stu3 = StudentProfile(
        user_id=stu3_user.id,
        roll_number="MEM003",
        department_id=dept.id,
        qr_token="STU-QR-MEM003",
        current_campus_status=CampusStatus.UNKNOWN,
        parent_name="Parent Three",
        parent_phone="9999999993",
    )
    db.add_all([stu1, stu2, stu3])
    db.flush()

    now = datetime.utcnow().replace(microsecond=0)

    # 1. Valid active pass for stu1
    op_valid = OutPassRequest(
        request_number="OP-MEM-001",
        student_id=stu1.id,
        reason_category="Medical",
        reason_details="Valid window",
        exit_date=now.strftime("%Y-%m-%d"),
        exit_time=now.strftime("%H:%M"),
        status=OutPassStatus.APPROVED,
    )
    # 2. Not-yet-valid pass for stu1
    op_future = OutPassRequest(
        request_number="OP-MEM-002",
        student_id=stu1.id,
        reason_category="Personal",
        reason_details="Future window",
        exit_date=now.strftime("%Y-%m-%d"),
        exit_time=now.strftime("%H:%M"),
        status=OutPassStatus.APPROVED,
    )
    # 3. Expired pass for stu2
    op_expired = OutPassRequest(
        request_number="OP-MEM-003",
        student_id=stu2.id,
        reason_category="Other",
        reason_details="Expired window",
        exit_date=now.strftime("%Y-%m-%d"),
        exit_time=now.strftime("%H:%M"),
        status=OutPassStatus.APPROVED,
    )
    db.add_all([op_valid, op_future, op_expired])
    db.flush()

    auth_valid = GateAuthorization(
        outpass_id=op_valid.id,
        student_id=stu1.id,
        auth_code="AUTH-MEM-VALID",
        valid_from=now - timedelta(hours=1),
        valid_until=now + timedelta(hours=2),
        is_used=False,
    )
    auth_future = GateAuthorization(
        outpass_id=op_future.id,
        student_id=stu1.id,
        auth_code="AUTH-MEM-FUTURE",
        valid_from=now + timedelta(hours=2),
        valid_until=now + timedelta(hours=4),
        is_used=False,
    )
    auth_expired = GateAuthorization(
        outpass_id=op_expired.id,
        student_id=stu2.id,
        auth_code="AUTH-MEM-EXPIRED",
        valid_from=now - timedelta(hours=4),
        valid_until=now - timedelta(hours=1),
        is_used=False,
    )
    db.add_all([auth_valid, auth_future, auth_expired])
    db.commit()

    return hod_user, sec_user, stu1_user, stu1, stu2, stu3, auth_valid, auth_future, auth_expired, now


def test_utc_helpers_and_sync_cache():
    naive = datetime(2026, 12, 11, 10, 30, 0)
    assert _to_utc_iso(naive) == "2026-12-11T10:30:00Z"

    parsed_z = _parse_utc_naive("2026-12-11T10:30:00.000Z")
    assert parsed_z.tzinfo is None
    assert parsed_z == naive

    parsed_offset = _parse_utc_naive("2026-12-11T16:00:00+05:30")
    assert parsed_offset.tzinfo is None
    assert parsed_offset == naive

    db = _make_memory_session()
    try:
        _, sec_user, *_ = _seed_memory_fixtures(db)
        cache_resp = get_sync_cache(user=sec_user, db=db)
        body = json.loads(cache_resp.body)
        assert body["synced_at"].endswith("Z")
        assert len(body["active_authorizations"]) == 3
        for item in body["active_authorizations"]:
            assert item["valid_from"].endswith("Z")
            assert item["valid_until"].endswith("Z")
    finally:
        db.close()


def test_sync_offline_records_security_checks():
    db = _make_memory_session()
    try:
        _, sec_user, _, stu1, stu2, stu3, auth_valid, auth_future, auth_expired, now = _seed_memory_fixtures(db)
        req = _make_dummy_request()
        z_now = now.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")

        batch = OfflineSyncBatchRequest(
            batch_id="BATCH-MEM-1",
            records=[
                OfflineSyncItem(
                    local_id="LOC-BAD-TYPE",
                    student_id=stu1.id,
                    roll_number=stu1.roll_number,
                    movement_type="TELEPORT",
                    auth_code=auth_valid.auth_code,
                    timestamp=z_now,
                    identity_confirmed=True,
                ),
                OfflineSyncItem(
                    local_id="LOC-MISMATCH",
                    student_id=stu2.id,
                    roll_number=stu2.roll_number,
                    movement_type="EXIT",
                    auth_code=auth_valid.auth_code,
                    timestamp=z_now,
                    identity_confirmed=True,
                ),
                OfflineSyncItem(
                    local_id="LOC-NOT-YET-VALID",
                    student_id=stu1.id,
                    roll_number=stu1.roll_number,
                    movement_type="EXIT",
                    auth_code=auth_future.auth_code,
                    timestamp=z_now,
                    identity_confirmed=True,
                ),
                OfflineSyncItem(
                    local_id="LOC-EXPIRED",
                    student_id=stu2.id,
                    roll_number=stu2.roll_number,
                    movement_type="EXIT",
                    auth_code=auth_expired.auth_code,
                    timestamp=z_now,
                    identity_confirmed=True,
                ),
                OfflineSyncItem(
                    local_id="LOC-ENTRY",
                    student_id=stu3.id,
                    roll_number=stu3.roll_number,
                    movement_type="ENTRY",
                    auth_code=None,
                    timestamp=z_now,
                    identity_confirmed=True,
                ),
            ],
        )

        resp = sync_offline_records(payload=batch, request=req, user=sec_user, db=db)
        data = json.loads(resp.body)

        assert data["success"] is True
        assert data["synced_count"] == 1
        assert data["synced_ids"] == ["LOC-ENTRY"]
        assert data["conflict_count"] == 3
        assert set(data["flagged_ids"]) == {"LOC-MISMATCH", "LOC-NOT-YET-VALID", "LOC-EXPIRED"}
        assert len(data["errors"]) == 1
        assert "invalid movement type" in data["errors"][0].lower()

        db.refresh(auth_valid)
        db.refresh(auth_future)
        assert auth_valid.is_used is False, "Mismatched student must not consume auth_valid"
        assert auth_future.is_used is False, "Early exit must not consume auth_future"
    finally:
        db.close()


def test_identity_confirmation_enforced_online_and_offline():
    db = _make_memory_session()
    try:
        _, sec_user, _, stu1, _, _, auth_valid, auth_future, _, now = _seed_memory_fixtures(db)
        req = _make_dummy_request()
        z_now = now.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")

        # Online EXIT, ENTRY, RE_ENTRY with identity_confirmed=False must be rejected with zero DB writes
        for m_type, code in [("EXIT", auth_valid.auth_code), ("ENTRY", None), ("RE_ENTRY", None)]:
            resp = record_movement(
                request=req,
                student_id=stu1.id,
                movement_type=m_type,
                gate_name="Main Campus Gate",
                identity_confirmed=False,
                auth_code=code,
                notes="",
                user=sec_user,
                db=db,
            )
            assert resp.status_code == 400
            assert json.loads(resp.body)["success"] is False

        assert db.query(GateMovementRecord).count() == 0
        db.refresh(auth_valid)
        db.refresh(stu1)
        assert auth_valid.is_used is False
        assert auth_valid.outpass.status == OutPassStatus.APPROVED
        assert stu1.current_campus_status == CampusStatus.INSIDE

        # Offline sync batch containing any non-emergency item with identity_confirmed=False (or omitted) must reject atomically
        bad_batch = OfflineSyncBatchRequest(
            batch_id="BATCH-NO-IDENTITY",
            records=[
                OfflineSyncItem(
                    local_id="LOC-OK",
                    student_id=stu1.id,
                    roll_number=stu1.roll_number,
                    movement_type="ENTRY",
                    auth_code=None,
                    timestamp=z_now,
                    identity_confirmed=True,
                ),
                OfflineSyncItem(
                    local_id="LOC-UNCONFIRMED",
                    student_id=stu1.id,
                    roll_number=stu1.roll_number,
                    movement_type="EXIT",
                    auth_code=auth_valid.auth_code,
                    timestamp=z_now,
                    identity_confirmed=False,
                ),
            ],
        )
        sync_resp = sync_offline_records(payload=bad_batch, request=req, user=sec_user, db=db)
        assert sync_resp.status_code == 400
        assert json.loads(sync_resp.body)["success"] is False
        assert db.query(GateMovementRecord).count() == 0
        db.refresh(auth_valid)
        db.refresh(stu1)
        assert auth_valid.is_used is False
        assert stu1.current_campus_status == CampusStatus.INSIDE

        # Omitted identity_confirmed defaults to False and is also rejected
        omitted_batch = OfflineSyncBatchRequest(
            batch_id="BATCH-OMITTED-IDENTITY",
            records=[
                OfflineSyncItem(
                    local_id="LOC-OMITTED",
                    student_id=stu1.id,
                    roll_number=stu1.roll_number,
                    movement_type="ENTRY",
                    auth_code=None,
                    timestamp=z_now,
                ),
            ],
        )
        omitted_resp = sync_offline_records(payload=omitted_batch, request=req, user=sec_user, db=db)
        assert omitted_resp.status_code == 400
        assert db.query(GateMovementRecord).count() == 0

        # Online EXIT with identity_confirmed=True still rejects invalid/not-yet-valid auth without mutation
        early_resp = record_movement(
            request=req,
            student_id=stu1.id,
            movement_type="EXIT",
            gate_name="Main Campus Gate",
            identity_confirmed=True,
            auth_code=auth_future.auth_code,
            notes="",
            user=sec_user,
            db=db,
        )
        assert early_resp.status_code == 400
        assert db.query(GateMovementRecord).count() == 0

        # Online EXIT with identity_confirmed=True and valid authorization succeeds in isolated memory DB
        ok_resp = record_movement(
            request=req,
            student_id=stu1.id,
            movement_type="EXIT",
            gate_name="Main Campus Gate",
            identity_confirmed=True,
            auth_code=auth_valid.auth_code,
            notes="",
            user=sec_user,
            db=db,
        )
        assert ok_resp.status_code == 200
        assert json.loads(ok_resp.body)["new_status"] == "OUTSIDE"
        db.refresh(auth_valid)
        assert auth_valid.is_used is True
    finally:
        db.close()


def test_emergency_offline_sync_security():
    db = _make_memory_session()
    try:
        hod_user, sec_user, stu1_user, stu1, _, _, _, _, _, now = _seed_memory_fixtures(db)
        req = _make_dummy_request()
        z_now = now.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")

        # Unauthorized role rejected on emergency offline sync and online emergency exit
        unauth_batch = OfflineSyncBatchRequest(
            batch_id="BATCH-EMG-UNAUTH",
            records=[
                OfflineSyncItem(
                    local_id="LOC-EMG-UNAUTH",
                    student_id=stu1.id,
                    roll_number=stu1.roll_number,
                    movement_type="EXIT",
                    timestamp=z_now,
                    is_emergency=True,
                    emergency_reason="Medical emergency",
                )
            ],
        )
        r_unauth_sync = sync_offline_records(payload=unauth_batch, request=req, user=stu1_user, db=db)
        assert r_unauth_sync.status_code == 403
        r_unauth_online = emergency_offline_exit(
            request=req, roll_number=stu1.roll_number, emergency_reason="Medical", user=hod_user, db=db
        )
        assert r_unauth_online.status_code == 403
        assert db.query(GateMovementRecord).count() == 0

        # Missing/blank emergency reason rejected
        for bad_reason in (None, "", "   "):
            no_reason_batch = OfflineSyncBatchRequest(
                batch_id="BATCH-EMG-NOREASON",
                records=[
                    OfflineSyncItem(
                        local_id="LOC-EMG-NOREASON",
                        student_id=stu1.id,
                        roll_number=stu1.roll_number,
                        movement_type="EXIT",
                        timestamp=z_now,
                        is_emergency=True,
                        emergency_reason=bad_reason,
                    )
                ],
            )
            r_no_reason = sync_offline_records(payload=no_reason_batch, request=req, user=sec_user, db=db)
            assert r_no_reason.status_code == 400
            assert db.query(GateMovementRecord).count() == 0

        # Emergency non-EXIT movement rejected
        for bad_mtype in ("ENTRY", "RE_ENTRY"):
            bad_mtype_batch = OfflineSyncBatchRequest(
                batch_id="BATCH-EMG-NONEXIT",
                records=[
                    OfflineSyncItem(
                        local_id="LOC-EMG-NONEXIT",
                        student_id=stu1.id,
                        roll_number=stu1.roll_number,
                        movement_type=bad_mtype,
                        timestamp=z_now,
                        is_emergency=True,
                        emergency_reason="Medical",
                    )
                ],
            )
            r_bad_mtype = sync_offline_records(payload=bad_mtype_batch, request=req, user=sec_user, db=db)
            assert r_bad_mtype.status_code == 400
            assert db.query(GateMovementRecord).count() == 0

        # Valid emergency offline EXIT succeeds with review flag, HOD notification, and audit log
        ok_emg_batch = OfflineSyncBatchRequest(
            batch_id="BATCH-EMG-OK",
            records=[
                OfflineSyncItem(
                    local_id="LOC-EMG-OK",
                    student_id=stu1.id,
                    roll_number=stu1.roll_number,
                    movement_type="EXIT",
                    timestamp=z_now,
                    is_emergency=True,
                    emergency_reason="Acute medical transport",
                )
            ],
        )
        r_ok = sync_offline_records(payload=ok_emg_batch, request=req, user=sec_user, db=db)
        assert r_ok.status_code == 200
        d_ok = json.loads(r_ok.body)
        assert d_ok["synced_ids"] == ["LOC-EMG-OK"]

        db.refresh(stu1)
        assert stu1.current_campus_status == CampusStatus.OUTSIDE
        rec = db.query(GateMovementRecord).first()
        assert rec.record_source == RecordSource.EMERGENCY_EXIT
        assert rec.is_emergency is True
        assert rec.is_flagged_for_review is True
        assert rec.emergency_reason == "Acute medical transport"

        notif = db.query(Notification).filter(Notification.user_id == hod_user.id).first()
        assert notif is not None
        assert notif.category == "EMERGENCY"
        assert db.query(AuditLog).filter(AuditLog.action == "EMERGENCY_GATE_EXIT").count() == 1
    finally:
        db.close()


def test_campus_state_transitions_online_and_offline():
    db = _make_memory_session()
    try:
        _, sec_user, _, stu1, stu2, stu3, auth_valid, _, _, now = _seed_memory_fixtures(db)
        req = _make_dummy_request()
        z_now = now.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")

        # Online rejections for invalid transitions (stu1 starts INSIDE)
        dup_entry = record_movement(
            request=req, student_id=stu1.id, movement_type="ENTRY",
            gate_name="Main Campus Gate", identity_confirmed=True, notes="", user=sec_user, db=db
        )
        assert dup_entry.status_code == 400

        bad_reentry = record_movement(
            request=req, student_id=stu1.id, movement_type="RE_ENTRY",
            gate_name="Main Campus Gate", identity_confirmed=True, notes="", user=sec_user, db=db
        )
        assert bad_reentry.status_code == 400

        # Online valid sequence on stu3 (UNKNOWN -> ENTRY -> INSIDE)
        ok_entry = record_movement(
            request=req, student_id=stu3.id, movement_type="ENTRY",
            gate_name="Main Campus Gate", identity_confirmed=True, notes="", user=sec_user, db=db
        )
        assert ok_entry.status_code == 200
        db.refresh(stu3)
        assert stu3.current_campus_status == CampusStatus.INSIDE

        # Online EXIT while OUTSIDE rejected without consuming auth
        stu2.current_campus_status = CampusStatus.OUTSIDE
        op_stu2 = OutPassRequest(
            request_number="OP-MEM-STU2",
            student_id=stu2.id,
            reason_category="Medical",
            reason_details="Valid auth on outside student",
            exit_date=now.strftime("%Y-%m-%d"),
            exit_time=now.strftime("%H:%M"),
            status=OutPassStatus.APPROVED,
        )
        db.add(op_stu2)
        db.flush()
        auth_stu2 = GateAuthorization(
            outpass_id=op_stu2.id,
            student_id=stu2.id,
            auth_code="AUTH-MEM-STU2-VALID",
            valid_from=now - timedelta(hours=1),
            valid_until=now + timedelta(hours=2),
            is_used=False,
        )
        db.add(auth_stu2)
        db.commit()

        bad_exit_outside = record_movement(
            request=req, student_id=stu2.id, movement_type="EXIT",
            gate_name="Main Campus Gate", identity_confirmed=True, auth_code=auth_stu2.auth_code, notes="", user=sec_user, db=db
        )
        assert bad_exit_outside.status_code == 400
        db.refresh(auth_stu2)
        assert auth_stu2.is_used is False

        # Offline sequence validation: stu3 (currently INSIDE) -> valid EXIT -> valid RE_ENTRY -> invalid duplicate RE_ENTRY
        op_stu3 = OutPassRequest(
            request_number="OP-MEM-STU3",
            student_id=stu3.id,
            reason_category="Medical",
            reason_details="Sequence test",
            exit_date=now.strftime("%Y-%m-%d"),
            exit_time=now.strftime("%H:%M"),
            status=OutPassStatus.APPROVED,
        )
        db.add(op_stu3)
        db.flush()
        auth_stu3 = GateAuthorization(
            outpass_id=op_stu3.id,
            student_id=stu3.id,
            auth_code="AUTH-MEM-STU3-SEQ",
            valid_from=now - timedelta(hours=1),
            valid_until=now + timedelta(hours=2),
            is_used=False,
        )
        db.add(auth_stu3)
        db.commit()

        seq_batch = OfflineSyncBatchRequest(
            batch_id="BATCH-SEQ",
            records=[
                OfflineSyncItem(
                    local_id="SEQ-1-EXIT",
                    student_id=stu3.id,
                    roll_number=stu3.roll_number,
                    movement_type="EXIT",
                    auth_code=auth_stu3.auth_code,
                    timestamp=z_now,
                    identity_confirmed=True,
                ),
                OfflineSyncItem(
                    local_id="SEQ-2-REENTRY",
                    student_id=stu3.id,
                    roll_number=stu3.roll_number,
                    movement_type="RE_ENTRY",
                    timestamp=z_now,
                    identity_confirmed=True,
                ),
                OfflineSyncItem(
                    local_id="SEQ-3-BAD-REENTRY",
                    student_id=stu3.id,
                    roll_number=stu3.roll_number,
                    movement_type="RE_ENTRY",
                    timestamp=z_now,
                    identity_confirmed=True,
                ),
                # stu2 is OUTSIDE: offline EXIT must flag conflict without consuming auth_stu2 or changing status
                OfflineSyncItem(
                    local_id="SEQ-4-EXIT-OUTSIDE",
                    student_id=stu2.id,
                    roll_number=stu2.roll_number,
                    movement_type="EXIT",
                    auth_code=auth_stu2.auth_code,
                    timestamp=z_now,
                    identity_confirmed=True,
                ),
                # stu1 is INSIDE: duplicate ENTRY must flag conflict without corrupting status
                OfflineSyncItem(
                    local_id="SEQ-5-DUP-ENTRY",
                    student_id=stu1.id,
                    roll_number=stu1.roll_number,
                    movement_type="ENTRY",
                    timestamp=z_now,
                    identity_confirmed=True,
                ),
            ],
        )
        seq_resp = sync_offline_records(payload=seq_batch, request=req, user=sec_user, db=db)
        seq_data = json.loads(seq_resp.body)
        assert seq_data["synced_ids"] == ["SEQ-1-EXIT", "SEQ-2-REENTRY"]
        assert set(seq_data["flagged_ids"]) == {"SEQ-3-BAD-REENTRY", "SEQ-4-EXIT-OUTSIDE", "SEQ-5-DUP-ENTRY"}

        db.refresh(stu3)
        db.refresh(stu2)
        db.refresh(stu1)
        db.refresh(auth_stu2)
        db.refresh(auth_stu3)
        assert stu3.current_campus_status == CampusStatus.INSIDE
        assert stu2.current_campus_status == CampusStatus.OUTSIDE
        assert stu1.current_campus_status == CampusStatus.INSIDE
        assert auth_stu2.is_used is False
        assert auth_stu3.is_used is True

        # Online valid EXIT -> OUTSIDE -> RE_ENTRY -> INSIDE on stu1
        ok_exit = record_movement(
            request=req, student_id=stu1.id, movement_type="EXIT",
            gate_name="Main Campus Gate", identity_confirmed=True, auth_code=auth_valid.auth_code, notes="", user=sec_user, db=db
        )
        assert ok_exit.status_code == 200
        db.refresh(stu1)
        assert stu1.current_campus_status == CampusStatus.OUTSIDE

        ok_reentry = record_movement(
            request=req, student_id=stu1.id, movement_type="RE_ENTRY",
            gate_name="Main Campus Gate", identity_confirmed=True, notes="", user=sec_user, db=db
        )
        assert ok_reentry.status_code == 200
        db.refresh(stu1)
        assert stu1.current_campus_status == CampusStatus.INSIDE
    finally:
        db.close()


if __name__ == "__main__":
    test_utc_helpers_and_sync_cache()
    test_sync_offline_records_security_checks()
    test_identity_confirmation_enforced_online_and_offline()
    test_emergency_offline_sync_security()
    test_campus_state_transitions_online_and_offline()
    print("ALL PYTHON OFFLINE SYNC SECURITY TESTS PASSED!")
