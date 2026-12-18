import os
import sys
from datetime import datetime, timedelta
import pytest
from fastapi.testclient import TestClient

# Ensure app is in path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.main import app
from app.database import SessionLocal, Base, engine
from app.models import (
    User, UserRole, StudentProfile, OutPassRequest, OutPassStatus,
    GateAuthorization, GateMovementRecord, MovementType, CampusStatus,
    AuditLog, Department
)
from app.seed_data import seed_database
from app.create_avatars import generate_all_avatars


@pytest.fixture(scope="module", autouse=True)
def setup_test_db():
    Base.metadata.create_all(bind=engine)
    generate_all_avatars()
    db = SessionLocal()
    seed_database(db)
    db.close()
    yield


@pytest.fixture
def client():
    return TestClient(app, follow_redirects=False)


def login_as(client, username, password):
    res = client.post("/api/auth/login", data={
        "username_or_email": username,
        "password": password
    })
    assert res.status_code == 200
    assert res.json()["success"] is True
    return client


# 1. Student Login
def test_student_login(client):
    res = client.post("/api/auth/login", data={
        "username_or_email": "student1",
        "password": "Student@123"
    })
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["role"] == "STUDENT"
    assert "redirect_url" in data


# 2. Invalid Login
def test_invalid_login(client):
    res = client.post("/api/auth/login", data={
        "username_or_email": "student1",
        "password": "WrongPassword999"
    })
    assert res.status_code == 401
    assert res.json()["success"] is False


# 3. Unauthorized Dashboard Access
def test_unauthorized_dashboard_access(client):
    # Log in as student
    login_as(client, "student1", "Student@123")

    # Try to access admin dashboard
    res = client.get("/admin/dashboard")
    # Should redirect student away from admin dashboard
    assert res.status_code in [302, 307]
    assert res.headers.get("Location") == "/student/dashboard"


# 4. Out-Pass Request Creation
def test_outpass_request_creation(client):
    login_as(client, "student1", "Student@123")
    res = client.post("/student/api/outpass", data={
        "reason_category": "Medical Appointment",
        "reason_details": "Orthopedic consultation at City Care Hospital.",
        "exit_date": datetime.utcnow().strftime("%Y-%m-%d"),
        "exit_time": "14:30",
        "expected_return_time": "17:30",
        "parent_contact_required": "true"
    })
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert "request_number" in data


# 5. In-Charge Recommendation
def test_incharge_recommendation(client):
    db = SessionLocal()
    # Find pending pass
    pending = db.query(OutPassRequest).filter(OutPassRequest.status == OutPassStatus.PENDING).first()
    assert pending is not None
    pass_id = pending.id
    db.close()

    # Log in as in-charge
    login_as(client, "incharge_cse", "Faculty@123")
    res = client.post(f"/incharge/api/review/{pass_id}", data={
        "recommendation": "RECOMMEND",
        "remarks": "Verified reason with class counselor. Recommended."
    })
    assert res.status_code == 200
    assert res.json()["success"] is True

    # Check status changed to RECOMMENDED
    db = SessionLocal()
    updated = db.query(OutPassRequest).filter(OutPassRequest.id == pass_id).first()
    assert updated.status == OutPassStatus.RECOMMENDED
    db.close()


# 6. HOD Approval & Gate Authorization Generation
def test_hod_approval(client):
    db = SessionLocal()
    rec = db.query(OutPassRequest).filter(OutPassRequest.status == OutPassStatus.RECOMMENDED).first()
    assert rec is not None
    pass_id = rec.id
    db.close()

    # Log in as HOD
    login_as(client, "hod_cse", "Hod@123")
    res = client.post(f"/hod/api/decision/{pass_id}", data={
        "decision": "APPROVED",
        "remarks": "Approved by HOD. Return by 5:30 PM.",
        "is_backup_action": "false"
    })
    assert res.status_code == 200
    assert res.json()["success"] is True

    # Check authorization was generated
    db = SessionLocal()
    auth = db.query(GateAuthorization).filter(GateAuthorization.outpass_id == pass_id).first()
    assert auth is not None
    assert auth.is_used is False
    assert auth.auth_code.startswith("AUTH-")
    db.close()


# 7. HOD Rejection
def test_hod_rejection(client):
    db = SessionLocal()
    student = db.query(StudentProfile).first()
    req = OutPassRequest(
        request_number=f"OP-TEST-REJ-{datetime.utcnow().microsecond}",
        student_id=student.id,
        reason_category="Personal Emergency",
        reason_details="Testing rejection flow",
        exit_date="2026-10-18",
        exit_time="15:00",
        status=OutPassStatus.RECOMMENDED
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    pass_id = req.id
    db.close()

    login_as(client, "hod_cse", "Hod@123")
    res = client.post(f"/hod/api/decision/{pass_id}", data={
        "decision": "REJECTED",
        "remarks": "Insufficient justification for early departure."
    })
    assert res.status_code == 200
    db = SessionLocal()
    rej = db.query(OutPassRequest).filter(OutPassRequest.id == pass_id).first()
    assert rej.status == OutPassStatus.REJECTED
    db.close()


# 8. Expired Authorization Check
def test_expired_authorization(client):
    db = SessionLocal()
    student = db.query(StudentProfile).filter(StudentProfile.roll_number == "22A91A0542").first()
    roll_num = student.roll_number
    stu_id = student.id

    # Invalidate other authorizations so the only unused one is our expired one
    existing = db.query(GateAuthorization).filter(GateAuthorization.student_id == stu_id).all()
    for e in existing:
        e.is_used = True
    db.commit()

    expired_req = OutPassRequest(
        request_number=f"OP-TEST-EXP-{datetime.utcnow().microsecond}",
        student_id=stu_id,
        reason_category="Medical",
        reason_details="Expired pass test",
        exit_date="2026-10-01",
        exit_time="08:00",
        status=OutPassStatus.APPROVED
    )
    db.add(expired_req)
    db.commit()
    db.refresh(expired_req)

    # Auth expired yesterday
    auth = GateAuthorization(
        outpass_id=expired_req.id,
        student_id=stu_id,
        auth_code=f"AUTH-EXPIRED-{expired_req.id}",
        valid_from=datetime.utcnow() - timedelta(days=2),
        valid_until=datetime.utcnow() - timedelta(days=1),
        is_used=False
    )
    db.add(auth)
    db.commit()
    db.close()

    login_as(client, "security_main", "Security@123")
    res = client.get(f"/gate/api/lookup?query={roll_num}")
    assert res.status_code == 200
    data = res.json()
    assert data["is_exit_permitted"] is False
    assert data["auth_status"] == "EXPIRED"


# 9. Correct QR Scanning
def test_correct_qr_scanning(client):
    db = SessionLocal()
    student = db.query(StudentProfile).filter(StudentProfile.roll_number == "22A91A0501").first()
    qr_token = student.qr_token
    db.close()

    login_as(client, "security_main", "Security@123")
    res = client.get(f"/gate/api/lookup?query={qr_token}")
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["student"]["roll_number"] == "22A91A0501"


# 10. Invalid QR Scanning
def test_invalid_qr_scanning(client):
    login_as(client, "security_main", "Security@123")
    res = client.get("/gate/api/lookup?query=NON_EXISTENT_QR_TOKEN_999")
    assert res.status_code == 404
    assert res.json()["success"] is False


# 11. Entry Recording
def test_entry_recording(client):
    db = SessionLocal()
    student = db.query(StudentProfile).first()
    stu_id = student.id
    db.close()

    login_as(client, "security_main", "Security@123")
    res = client.post("/gate/api/record-movement", data={
        "student_id": stu_id,
        "movement_type": "ENTRY",
        "gate_name": "Main Campus Gate",
        "identity_confirmed": "true"
    })
    assert res.status_code == 200
    assert res.json()["success"] is True
    assert res.json()["new_status"] == "INSIDE"


# 12. Approved Exit Recording & Single Use Enforcement
def test_approved_exit_recording_and_reuse_prevention(client):
    db = SessionLocal()
    # Use student2 (who currently has no active approved gate authorizations)
    student = db.query(StudentProfile).filter(StudentProfile.roll_number == "22A91A0542").first()
    stu_id = student.id

    # Invalidate any lingering authorizations for student2 to ensure exact single-use testing
    existing = db.query(GateAuthorization).filter(GateAuthorization.student_id == stu_id).all()
    for e in existing:
        e.is_used = True
    db.commit()

    outpass = OutPassRequest(
        request_number=f"OP-TEST-EXIT-{datetime.utcnow().microsecond}",
        student_id=stu_id,
        reason_category="Approved Leave",
        reason_details="Testing Exit Workflow",
        exit_date=datetime.utcnow().strftime("%Y-%m-%d"),
        exit_time=datetime.utcnow().strftime("%H:%M"),
        status=OutPassStatus.APPROVED
    )
    db.add(outpass)
    db.commit()
    db.refresh(outpass)

    auth = GateAuthorization(
        outpass_id=outpass.id,
        student_id=stu_id,
        auth_code=f"AUTH-EXIT-TEST-{outpass.id}",
        valid_from=datetime.utcnow() - timedelta(minutes=15),
        valid_until=datetime.utcnow() + timedelta(hours=2),
        is_used=False
    )
    db.add(auth)
    db.commit()
    db.close()

    login_as(client, "security_main", "Security@123")
    # 1st Exit: Should succeed
    res = client.post("/gate/api/record-movement", data={
        "student_id": stu_id,
        "movement_type": "EXIT",
        "gate_name": "Main Campus Gate",
        "identity_confirmed": "true"
    })
    assert res.status_code == 200
    assert res.json()["new_status"] == "OUTSIDE"

    # 2nd Exit Attempt: Should be denied (authorization already used and no other active authorization exists)
    res2 = client.post("/gate/api/record-movement", data={
        "student_id": stu_id,
        "movement_type": "EXIT",
        "gate_name": "Main Campus Gate",
        "identity_confirmed": "true"
    })
    assert res2.status_code == 400
    assert "DENIED" in res2.json()["message"]


# 13. Re-entry Recording
def test_reentry_recording(client):
    db = SessionLocal()
    student = db.query(StudentProfile).first()
    stu_id = student.id
    db.close()

    login_as(client, "security_main", "Security@123")
    res = client.post("/gate/api/record-movement", data={
        "student_id": stu_id,
        "movement_type": "RE_ENTRY",
        "gate_name": "Main Campus Gate",
        "identity_confirmed": "true"
    })
    assert res.status_code == 200
    assert res.json()["new_status"] == "INSIDE"


# 14. Emergency Offline Exit Procedure
def test_emergency_offline_exit(client):
    login_as(client, "security_main", "Security@123")
    res = client.post("/gate/api/emergency-offline-exit", data={
        "roll_number": "22A91A0501",
        "emergency_reason": "Acute Medical Illness / Hospital Transport",
        "supervisor_note": "Ambulance called, accompanied by college medical officer."
    })
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True

    # Check student status became OUTSIDE
    db = SessionLocal()
    stu = db.query(StudentProfile).filter(StudentProfile.roll_number == "22A91A0501").first()
    assert stu.current_campus_status == CampusStatus.OUTSIDE
    db.close()


# 15. Offline Batch Synchronization & Duplicate Prevention
def test_offline_sync_and_duplicate_prevention(client):
    login_as(client, "security_main", "Security@123")
    batch_payload = {
        "batch_id": f"TEST-BATCH-{datetime.utcnow().microsecond}",
        "records": [
            {
                "local_id": "LOC-001",
                "student_id": 1,
                "roll_number": "22A91A0501",
                "movement_type": "ENTRY",
                "auth_code": None,
                "timestamp": datetime.utcnow().isoformat(),
                "gate_name": "Main Campus Gate",
                "is_emergency": False
            }
        ]
    }

    # First sync: 1 synced, 0 duplicates
    res1 = client.post("/gate/api/sync-offline-records", json=batch_payload)
    assert res1.status_code == 200
    data1 = res1.json()
    assert data1["synced_count"] == 1
    assert data1["duplicate_count"] == 0

    # Second sync: duplicate prevention kicks in
    res2 = client.post("/gate/api/sync-offline-records", json=batch_payload)
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["synced_count"] == 0
    assert data2["duplicate_count"] == 1


# 16. Parent Verification Recording
def test_parent_verification_workflow(client):
    db = SessionLocal()
    pass_obj = db.query(OutPassRequest).first()
    pass_id = pass_obj.id
    db.close()

    login_as(client, "incharge_cse", "Faculty@123")
    res = client.post(f"/incharge/api/parent-verify/{pass_id}", data={
        "outcome": "VERIFIED",
        "notes": "Spoke with mother. Verified medical dentist appointment."
    })
    assert res.status_code == 200
    assert res.json()["success"] is True

    db = SessionLocal()
    updated = db.query(OutPassRequest).filter(OutPassRequest.id == pass_id).first()
    assert updated.parent_contacted is True
    assert updated.parent_verification_outcome == "VERIFIED"
    db.close()


# 17. Backup Approver Workflow
def test_backup_approver_workflow(client):
    db = SessionLocal()
    student = db.query(StudentProfile).first()
    req = OutPassRequest(
        request_number=f"OP-BACKUP-{datetime.utcnow().microsecond}",
        student_id=student.id,
        reason_category="Family Emergency",
        reason_details="Testing backup HOD delegation",
        exit_date="2026-10-18",
        exit_time="16:00",
        status=OutPassStatus.RECOMMENDED
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    pass_id = req.id
    db.close()

    # Log in as backup HOD
    login_as(client, "hod_backup", "Hod@123")
    res = client.post(f"/hod/api/decision/{pass_id}", data={
        "decision": "APPROVED",
        "remarks": "Approved by Alternate HOD due to primary HOD absence.",
        "is_backup_action": "true"
    })
    assert res.status_code == 200
    assert res.json()["success"] is True

    db = SessionLocal()
    approved = db.query(OutPassRequest).filter(OutPassRequest.id == pass_id).first()
    assert approved.status == OutPassStatus.APPROVED
    assert approved.is_backup_approver is True
    db.close()


# 18. Movement Record Correction & Audit Logging
def test_movement_correction_and_audit(client):
    login_as(client, "admin", "Admin@123")
    db = SessionLocal()
    student = db.query(StudentProfile).filter(StudentProfile.roll_number == "22A91A0501").first()
    stu_id = student.id
    db.close()

    res = client.post("/admin/api/correct-movement", data={
        "student_id": stu_id,
        "target_status": "INSIDE",
        "reason": "Tailgated at 2 PM, verified by CCTV Camera 4."
    })
    assert res.status_code == 200
    assert res.json()["success"] is True
    assert res.json()["new_status"] == "INSIDE"

    # Verify audit log entry exists
    db = SessionLocal()
    audit = db.query(AuditLog).filter(
        AuditLog.action == "MOVEMENT_RECORD_CORRECTED",
        AuditLog.target_id == str(stu_id)
    ).order_by(AuditLog.timestamp.desc()).first()
    assert audit is not None
    assert "CCTV Camera 4" in audit.details
    db.close()


# 19. Headcount Discrepancy Recording
def test_headcount_discrepancy(client):
    login_as(client, "incharge_cse", "Faculty@123")
    res = client.post("/incharge/api/headcount", data={
        "department_id": 1,
        "class_id": 1,
        "record_date": "2026-10-18",
        "period_time": "11:00 - 12:00 PM",
        "expected_count": 60,
        "actual_count": 54,
        "notes": "6 students absent during practical lab session."
    })
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["discrepancy"] == -6
    assert data["warning"] is not None


# 20. CSV Reports Export
def test_csv_reports_export(client):
    login_as(client, "admin", "Admin@123")

    # Movements CSV
    res_mov = client.get("/reports/movements/csv")
    assert res_mov.status_code == 200
    assert "text/csv" in res_mov.headers.get("content-type", "")
    assert "Record ID,Roll Number" in res_mov.text

    # Outpasses CSV
    res_pass = client.get("/reports/outpasses/csv")
    assert res_pass.status_code == 200
    assert "Request Number,Roll Number" in res_pass.text

    # Audit CSV
    res_audit = client.get("/reports/audit/csv")
    assert res_audit.status_code == 200
    assert "Log ID,Timestamp" in res_audit.text


# 21. Normal Offline Exit Synchronization
def test_offline_sync_normal_exit(client):
    db = SessionLocal()
    student = db.query(StudentProfile).filter(StudentProfile.roll_number == "22A91A1208").first()
    stu_id = student.id
    roll_num = student.roll_number

    # Invalidate old authorizations for clean test
    existing = db.query(GateAuthorization).filter(GateAuthorization.student_id == stu_id).all()
    for e in existing:
        e.is_used = True
    db.commit()

    outpass = OutPassRequest(
        request_number=f"OP-OFFLINE-EXIT-{datetime.utcnow().microsecond}",
        student_id=stu_id,
        reason_category="Academic Work",
        reason_details="Testing Normal Offline Exit",
        exit_date=datetime.utcnow().strftime("%Y-%m-%d"),
        exit_time=datetime.utcnow().strftime("%H:%M"),
        status=OutPassStatus.APPROVED
    )
    db.add(outpass)
    db.commit()
    db.refresh(outpass)

    auth = GateAuthorization(
        outpass_id=outpass.id,
        student_id=stu_id,
        auth_code=f"AUTH-OFFLINE-VALID-{outpass.id}",
        valid_from=datetime.utcnow() - timedelta(minutes=10),
        valid_until=datetime.utcnow() + timedelta(hours=3),
        is_used=False
    )
    db.add(auth)
    db.commit()
    auth_code = auth.auth_code
    db.close()

    login_as(client, "security_main", "Security@123")
    local_id = f"LOC-NORM-{datetime.utcnow().microsecond}"
    batch_payload = {
        "batch_id": f"BATCH-NORM-EXIT-{datetime.utcnow().microsecond}",
        "records": [
            {
                "local_id": local_id,
                "student_id": stu_id,
                "roll_number": roll_num,
                "movement_type": "EXIT",
                "auth_code": auth_code,
                "timestamp": datetime.utcnow().isoformat(),
                "gate_name": "Main Campus Gate",
                "is_emergency": False
            }
        ]
    }

    res = client.post("/gate/api/sync-offline-records", json=batch_payload)
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["synced_count"] == 1
    assert data["conflict_count"] == 0

    db = SessionLocal()
    updated_auth = db.query(GateAuthorization).filter(GateAuthorization.auth_code == auth_code).first()
    assert updated_auth.is_used is True
    assert updated_auth.outpass.status == OutPassStatus.USED

    movement = db.query(GateMovementRecord).filter(
        GateMovementRecord.sync_batch_id == f"{batch_payload['batch_id']}_{local_id}"
    ).first()
    assert movement is not None
    assert movement.is_flagged_for_review is False
    assert movement.student.current_campus_status == CampusStatus.OUTSIDE
    db.close()


# 22. Conflict: Authorization Already Used Before Offline Exit Syncs
def test_offline_sync_conflict_already_used(client):
    db = SessionLocal()
    student = db.query(StudentProfile).filter(StudentProfile.roll_number == "22A91A0501").first()
    stu_id = student.id
    roll_num = student.roll_number

    outpass = OutPassRequest(
        request_number=f"OP-CONFLICT-USED-{datetime.utcnow().microsecond}",
        student_id=stu_id,
        reason_category="Medical",
        reason_details="Testing Conflict Already Used",
        exit_date=datetime.utcnow().strftime("%Y-%m-%d"),
        exit_time=datetime.utcnow().strftime("%H:%M"),
        status=OutPassStatus.USED
    )
    db.add(outpass)
    db.commit()
    db.refresh(outpass)

    original_used_at = datetime.utcnow() - timedelta(hours=1)
    auth = GateAuthorization(
        outpass_id=outpass.id,
        student_id=stu_id,
        auth_code=f"AUTH-ALREADY-USED-{outpass.id}",
        valid_from=datetime.utcnow() - timedelta(hours=2),
        valid_until=datetime.utcnow() + timedelta(hours=2),
        is_used=True,
        used_at=original_used_at
    )
    db.add(auth)
    db.commit()
    auth_code = auth.auth_code
    db.close()

    login_as(client, "security_main", "Security@123")
    local_id = f"LOC-USED-{datetime.utcnow().microsecond}"
    batch_payload = {
        "batch_id": f"BATCH-CONFLICT-USED-{datetime.utcnow().microsecond}",
        "records": [
            {
                "local_id": local_id,
                "student_id": stu_id,
                "roll_number": roll_num,
                "movement_type": "EXIT",
                "auth_code": auth_code,
                "timestamp": datetime.utcnow().isoformat(),
                "gate_name": "Second Campus Gate",
                "is_emergency": False
            }
        ]
    }

    res = client.post("/gate/api/sync-offline-records", json=batch_payload)
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["synced_count"] == 0
    assert data["conflict_count"] == 1
    assert len(data["conflicts"]) == 1
    assert "ALREADY USED" in data["conflicts"][0]["reason"]

    # Verify authorization original used_at was NOT overwritten
    db = SessionLocal()
    check_auth = db.query(GateAuthorization).filter(GateAuthorization.auth_code == auth_code).first()
    assert check_auth.used_at == original_used_at

    # Verify movement record was created and flagged for review
    movement = db.query(GateMovementRecord).filter(
        GateMovementRecord.sync_batch_id == f"{batch_payload['batch_id']}_{local_id}"
    ).first()
    assert movement is not None
    assert movement.is_flagged_for_review is True
    assert "CONFLICT" in movement.review_notes
    assert "ALREADY USED" in movement.review_notes
    db.close()


# 23. Conflict: Authorization Cancelled Before Offline Exit Syncs
def test_offline_sync_conflict_cancelled(client):
    db = SessionLocal()
    student = db.query(StudentProfile).filter(StudentProfile.roll_number == "22A91A0542").first()
    stu_id = student.id
    roll_num = student.roll_number

    outpass = OutPassRequest(
        request_number=f"OP-CANCELLED-SYNC-{datetime.utcnow().microsecond}",
        student_id=stu_id,
        reason_category="Personal",
        reason_details="Testing Cancelled Conflict",
        exit_date=datetime.utcnow().strftime("%Y-%m-%d"),
        exit_time=datetime.utcnow().strftime("%H:%M"),
        status=OutPassStatus.CANCELLED
    )
    db.add(outpass)
    db.commit()
    db.refresh(outpass)
    target_op_id = outpass.id

    auth = GateAuthorization(
        outpass_id=target_op_id,
        student_id=stu_id,
        auth_code=f"AUTH-CANCELLED-{target_op_id}",
        valid_from=datetime.utcnow() - timedelta(minutes=10),
        valid_until=datetime.utcnow() + timedelta(hours=2),
        is_used=False
    )
    db.add(auth)
    db.commit()
    auth_code = auth.auth_code
    db.close()

    login_as(client, "security_main", "Security@123")
    local_id = f"LOC-CAN-{datetime.utcnow().microsecond}"
    batch_payload = {
        "batch_id": f"BATCH-CAN-{datetime.utcnow().microsecond}",
        "records": [
            {
                "local_id": local_id,
                "student_id": stu_id,
                "roll_number": roll_num,
                "movement_type": "EXIT",
                "auth_code": auth_code,
                "timestamp": datetime.utcnow().isoformat(),
                "gate_name": "Main Campus Gate",
                "is_emergency": False
            }
        ]
    }

    res = client.post("/gate/api/sync-offline-records", json=batch_payload)
    assert res.status_code == 200
    data = res.json()
    assert data["conflict_count"] == 1
    assert "CANCELLED" in data["conflicts"][0]["reason"]

    # Verify outpass was NOT marked as normally USED
    db = SessionLocal()
    check_op = db.query(OutPassRequest).filter(OutPassRequest.id == target_op_id).first()
    assert check_op.status == OutPassStatus.CANCELLED

    # Verify movement is flagged
    movement = db.query(GateMovementRecord).filter(
        GateMovementRecord.sync_batch_id == f"{batch_payload['batch_id']}_{local_id}"
    ).first()
    assert movement is not None
    assert movement.is_flagged_for_review is True
    assert "CANCELLED" in movement.review_notes
    db.close()


# 24. Valid Offline Entry Movement Sync
def test_offline_sync_valid_entry(client):
    login_as(client, "security_main", "Security@123")
    local_id = f"LOC-ENTRY-{datetime.utcnow().microsecond}"
    batch_payload = {
        "batch_id": f"BATCH-ENTRY-{datetime.utcnow().microsecond}",
        "records": [
            {
                "local_id": local_id,
                "student_id": 1,
                "roll_number": "22A91A0501",
                "movement_type": "ENTRY",
                "auth_code": None,
                "timestamp": datetime.utcnow().isoformat(),
                "gate_name": "Main Campus Gate",
                "is_emergency": False
            }
        ]
    }

    res = client.post("/gate/api/sync-offline-records", json=batch_payload)
    assert res.status_code == 200
    data = res.json()
    assert data["synced_count"] == 1
    assert data["conflict_count"] == 0

    db = SessionLocal()
    movement = db.query(GateMovementRecord).filter(
        GateMovementRecord.sync_batch_id == f"{batch_payload['batch_id']}_{local_id}"
    ).first()
    assert movement is not None
    assert movement.movement_type == MovementType.ENTRY
    assert movement.is_flagged_for_review is False
    assert movement.student.current_campus_status == CampusStatus.INSIDE
    db.close()


# 25. Offline Sync Failure Leaving Movement for Retry
def test_offline_sync_failure_error_handling(client):
    login_as(client, "security_main", "Security@123")
    failed_local_id = f"LOC-ERR-{datetime.utcnow().microsecond}"
    batch_payload = {
        "batch_id": f"BATCH-ERR-{datetime.utcnow().microsecond}",
        "records": [
            {
                "local_id": failed_local_id,
                "student_id": 9999,
                "roll_number": "NON_EXISTENT_9999",
                "movement_type": "EXIT",
                "auth_code": "AUTH-NON-EXISTENT",
                "timestamp": datetime.utcnow().isoformat(),
                "gate_name": "Main Campus Gate",
                "is_emergency": False
            }
        ]
    }

    res = client.post("/gate/api/sync-offline-records", json=batch_payload)
    assert res.status_code == 200
    data = res.json()
    assert data["synced_count"] == 0
    assert data["conflict_count"] == 0
    assert len(data["errors"]) > 0
    assert "not found" in data["errors"][0]
    # Verify failed local_id was NOT marked as synced, so client retains it in queue
    assert failed_local_id not in data["synced_ids"]
    assert failed_local_id not in data["flagged_ids"]


# 26. Security Gate Dashboard: Offline Sync Button & Badge DOM Elements
def test_security_dashboard_sync_button_and_badge_elements(client):
    login_as(client, "security_main", "Security@123")
    res = client.get("/gate/dashboard")
    assert res.status_code == 200
    html = res.text
    # Verify sync button and click handler registration
    assert 'id="btn-sync-now"' in html
    assert 'onclick="OfflineSyncManager.syncPendingQueue()"' in html
    # Verify pending sync badge with initial 0 Pending Sync count
    assert 'id="pending-sync-badge"' in html
    assert '0 Pending Sync' in html
    # Verify offline sync script is imported
    assert '/static/js/offline_sync.js' in html


# 27. OfflineSyncManager Lifecycle: Button Disabled Offline, Enabled Online, Sync Updates Count, Failures Preserve Queue
def test_offline_sync_lifecycle_and_queue_preservation():
    import subprocess
    js_test_path = os.path.join(os.path.dirname(__file__), "test_offline_sync.js")
    result = subprocess.run(["node", js_test_path], capture_output=True, text=True)
    assert result.returncode == 0, f"OfflineSyncManager tests failed:\n{result.stdout}\n{result.stderr}"
    assert "Button is disabled while offline with pending movement." in result.stdout
    assert "Button is enabled while online with pending movements." in result.stdout
    assert "Successful sync updates pending count to 0 and disables button." in result.stdout
    assert "Failed sync preserves queue and pending count without data loss." in result.stdout
