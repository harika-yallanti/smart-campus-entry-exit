"""
create_test_student.py

Standalone helper script to safely seed a dedicated test student and valid gate authorization
for manual offline synchronization testing in the Smart College Entry & Exit Management System.

Safety Guarantees & Constraints:
1. Connects exclusively to the configured application database (campus_management.db).
2. Uses only dedicated identifiers: roll number TEST_STUDENT_OFFLINE, username test_student_offline.
3. Generates a secure, temporary, unique password at runtime (printed strictly to terminal stdout).
4. Does not modify or delete any real student, faculty, or demo records.
5. Non-destructive & Idempotent:
   - If the test username exists without full associations, stops safely to prevent unique constraint errors.
   - If the complete test record set exists, inspects its current state and stops without overwriting,
     resetting campus status, or silently reactivating used authorizations.
6. Overwrite & Mismatch Protection:
   - If a pre-existing QR image is found whose token cannot be verified, halts safely to avoid mismatches.
   - Preserves pre-existing avatar files without overwrite, and falls back to default avatar if generation fails.
7. Atomic Transaction & Selective Cleanup: Uses a single database transaction (with flush and a single commit).
   If any error occurs, database changes roll back completely, and only files created during that specific
   failed run are cleaned up, leaving pre-existing files untouched.
8. Actual Application Rule Verification:
   - Backend rule: evaluated with naive UTC datetime against gate_routes.py logic.
   - Frontend rule: evaluated by directly calling OfflineSyncManager.lookupLocally() from offline_sync.js.
9. Saves assets to official directories (app/static/uploads/qrcodes and app/static/uploads/avatars).
"""

import sys
import os
import secrets
import string
import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

# Ensure project root is in python path
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

import app.config as config


def _ensure_sqlite_database():
    if (getattr(config, "APP_ENV", "development") or "").strip().lower() == "production":
        raise RuntimeError("create_test_student.py cannot run when APP_ENV is production.")
    if not (getattr(config, "DATABASE_URL", "") or "").strip().lower().startswith("sqlite:"):
        raise RuntimeError("create_test_student.py only supports SQLite databases; refusing to run against non-SQLite DATABASE_URL.")


def generate_temporary_password(length=14):
    """Generate a high-entropy temporary password for the test student."""
    chars = string.ascii_letters + string.digits + "!@#$%^&*"
    pwd = [
        secrets.choice(string.ascii_uppercase),
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.digits),
        secrets.choice("!@#$%^&*")
    ]
    pwd += [secrets.choice(chars) for _ in range(length - 4)]
    secrets.SystemRandom().shuffle(pwd)
    return "".join(pwd)


def setup_offline_test_student():
    _ensure_sqlite_database()

    from app.database import SessionLocal
    from app.models import (
        User, UserRole, Department, CollegeClass, StudentProfile,
        CampusStatus, OutPassRequest, OutPassStatus, GateAuthorization,
        GateMovementRecord
    )
    from app.auth import hash_password
    from app.qr_service import generate_secure_qr_token, generate_qr_code_image
    from app.create_avatars import create_avatar

    qr_code_dir = config.QR_CODE_DIR
    avatar_dir = config.AVATAR_DIR
    db = SessionLocal()
    now_utc = datetime.utcnow()
    # 36-hour validity window: 12 hours prior to 24 hours ahead
    valid_start = now_utc - timedelta(hours=12)
    valid_end = now_utc + timedelta(hours=24)

    # Track newly created files for safe cleanup on rollback
    qr_target = qr_code_dir / "TEST_STUDENT_OFFLINE_qr.png"
    avatar_target = avatar_dir / "TEST_STUDENT_OFFLINE.png"
    newly_created_files = []

    print("=" * 75)
    print("SMART CAMPUS - DEDICATED OFFLINE TEST STUDENT SEED SCRIPT")
    print("=" * 75)

    try:
        existing_user = db.query(User).filter(User.username == "test_student_offline").first()
        existing_profile = db.query(StudentProfile).filter(StudentProfile.roll_number == "TEST_STUDENT_OFFLINE").first()
        existing_outpass = db.query(OutPassRequest).filter(OutPassRequest.request_number == "OP-TEST-OFFLINE-001").first()
        existing_auth = db.query(GateAuthorization).filter(GateAuthorization.auth_code == "AUTH-TEST-OFFLINE-001").first()

        # Safety Check A: Orphaned test username detected
        if existing_user and not (existing_profile and existing_outpass and existing_auth):
            print("\n[STOPPED - INCOMPLETE TEST USER RECORD FOUND]")
            print(f"  User '{existing_user.username}' (ID: {existing_user.id}) already exists in the database,")
            print("  but its associated student profile, out-pass, or authorization is missing.")
            print("  To prevent UNIQUE constraint violations and avoid altering existing data,")
            print("  this script will NOT attempt to create a duplicate user or overwrite records.")
            print("  No changes have been made to the database.")
            print("=" * 75)
            return

        # Safety Check B: Partial test record detected
        if (existing_profile or existing_outpass or existing_auth) and not (existing_user and existing_profile and existing_outpass and existing_auth):
            print("\n[STOPPED - PARTIAL TEST RECORD FOUND]")
            print("  Partial test records exist in the database with missing relationships.")
            print("  To preserve data integrity, this script will not attempt partial creation.")
            print("  No changes have been made to the database.")
            print("=" * 75)
            return

        # Safety Check C: Complete set exists - inspect movement history and prior use
        if existing_user and existing_profile and existing_outpass and existing_auth:
            print("[STATUS] Dedicated test student records already exist in database:")

            movements = db.query(GateMovementRecord).filter(
                GateMovementRecord.student_id == existing_profile.id
            ).all()

            auth_used = existing_auth.is_used
            auth_used_at = existing_auth.used_at
            outpass_status = existing_outpass.status
            campus_status = existing_profile.current_campus_status.value

            print(f"  - Student Roll Number : {existing_profile.roll_number}")
            print(f"  - Current Campus Status: {campus_status}")
            print(f"  - Out-Pass Status      : {outpass_status.value}")
            print(f"  - Gate Auth Used       : {auth_used} (used_at: {auth_used_at})")
            print(f"  - Movement History     : {len(movements)} movement record(s)")

            # If it has already been used or has recorded movements, STOP and do not reactivate
            if len(movements) > 0 or auth_used or (outpass_status == OutPassStatus.USED):
                print("\n[STOPPED - AUDIT INTEGRITY PRESERVED]")
                print("  The existing test record has already been used or contains logged gate movements.")
                print("  To preserve historical audit records and prevent data tampering, this script will")
                print("  NOT reset the campus status, will NOT clear used_at/is_used, and will NOT silently")
                print("  reactivate this authorization.")
                print("  No changes have been made to the database.")
                print("=" * 75)
                return

            # If it exists, has not been used, and has no movements, check its validity window
            is_valid_utc = (existing_auth.valid_from <= now_utc <= existing_auth.valid_until)
            print("\n[INSPECTION - UNUSED TEST RECORD DETECTED]")
            print(f"  - Authorization Code   : {existing_auth.auth_code}")
            print(f"  - Valid From (UTC)     : {existing_auth.valid_from.strftime('%d-%b-%Y %I:%M %p')}")
            print(f"  - Valid Until (UTC)    : {existing_auth.valid_until.strftime('%d-%b-%Y %I:%M %p')}")
            print(f"  - Currently Valid (UTC): {is_valid_utc}")
            if is_valid_utc:
                print("\n  The authorization is already active and ready for your manual offline sync test.")
                print("  No modifications are required.")
            else:
                print("\n  The existing unused authorization has expired. It will not be silently modified.")
            print("=" * 75)
            return

        # Safety Check D: Pre-existing QR file without verifiable token match
        if qr_target.exists():
            print("\n[STOPPED - UNVERIFIED PRE-EXISTING QR IMAGE FOUND]")
            print(f"  A file named '{qr_target.name}' already exists at {qr_target.parent}.")
            print("  To ensure the student profile's stored QR token matches the physical image file,")
            print("  and because the token encoded in this pre-existing image cannot be verified,")
            print("  this script will NOT create a potentially mismatched record or overwrite the file.")
            print("  Please inspect or remove this file manually before creating the test student.")
            print("  No changes have been made to the database.")
            print("=" * 75)
            return

        dept = db.query(Department).filter(Department.code == "CSE").first()
        if not dept:
            dept = db.query(Department).first()
        if not dept:
            print("[ERROR] No department found. Please ensure initial database schema is initialized.")
            return

        college_class = db.query(CollegeClass).filter(CollegeClass.department_id == dept.id).first()
        incharge_user = dept.primary_incharge or db.query(User).filter(User.role == UserRole.FACULTY).first()
        hod_user = dept.primary_hod or db.query(User).filter(User.role == UserRole.HOD).first()

        incharge_id = incharge_user.id if incharge_user else None
        hod_id = hod_user.id if hod_user else None

        print("[TRANSACTION] Preparing test records in a single atomic transaction...")

        # A) User Account with Temporary Unique Password
        temp_password = generate_temporary_password()
        user = User(
            username="test_student_offline",
            email="test.offline@student.apex.edu",
            hashed_password=hash_password(temp_password),
            full_name="Test Student (Offline Sync Test)",
            phone="+91 9999900001",
            role=UserRole.STUDENT,
            is_active=True
        )
        db.add(user)
        db.flush()  # Assigns user.id without committing transaction

        # B) Static Media Assets (with Overwrite and Fallback Protection)
        qr_code_dir.mkdir(parents=True, exist_ok=True)
        avatar_dir.mkdir(parents=True, exist_ok=True)

        qr_token = generate_secure_qr_token("TEST_STUDENT_OFFLINE")
        qr_file = generate_qr_code_image(qr_token, "TEST_STUDENT_OFFLINE_qr.png")
        if not qr_target.exists():
            raise FileNotFoundError(f"Failed to generate QR image at {qr_target}")
        newly_created_files.append(qr_target)

        photo_url = "/static/uploads/avatars/TEST_STUDENT_OFFLINE.png"
        if avatar_target.exists():
            print(f"[PRESERVED] Existing Avatar file found at {avatar_target.name}. Preserving without overwrite.")
        else:
            try:
                create_avatar("TEST_STUDENT_OFFLINE.png", "TS", (14, 165, 233))
                if avatar_target.exists():
                    newly_created_files.append(avatar_target)
                else:
                    raise FileNotFoundError("Avatar image was not created on disk.")
            except Exception as img_err:
                default_avatar = avatar_dir / "default.png"
                if default_avatar.exists():
                    print(f"[FALLBACK] Avatar creation notice ({img_err}). Using verified default avatar.")
                    photo_url = "/static/uploads/avatars/default.png"
                else:
                    raise RuntimeError(f"Avatar generation failed and default avatar is missing: {img_err}")

        # C) Student Profile
        profile = StudentProfile(
            user_id=user.id,
            roll_number="TEST_STUDENT_OFFLINE",
            department_id=dept.id,
            class_id=college_class.id if college_class else None,
            year_of_study="3rd Year",
            photo_url=photo_url,
            qr_token=qr_token,
            current_campus_status=CampusStatus.INSIDE,
            parent_name="Test Guardian",
            parent_phone="+91 9999900002",
            parent_email="guardian.test.offline@gmail.com",
            address="Lab 4, Computer Center, Apex Campus",
            is_hostelite=False,
            emergency_contact="+91 9999900002"
        )
        db.add(profile)
        db.flush()  # Assigns profile.id without committing transaction

        # D) Approved Out-Pass Request
        outpass = OutPassRequest(
            request_number="OP-TEST-OFFLINE-001",
            student_id=profile.id,
            request_type="NORMAL",
            reason_category="Academic Lab Field Test",
            reason_details="Dedicated test out-pass authorization for manual offline synchronization testing.",
            exit_date=now_utc.strftime("%Y-%m-%d"),
            exit_time=now_utc.strftime("%H:%M"),
            expected_return_time=(now_utc + timedelta(hours=3)).strftime("%H:%M"),
            status=OutPassStatus.APPROVED,
            parent_contact_required=True,
            parent_contacted=True,
            parent_verification_outcome="VERIFIED",
            parent_verification_notes="Pre-verified for offline synchronization scenario test.",
            parent_verified_by_id=incharge_id,
            parent_verified_at=now_utc - timedelta(hours=1),
            incharge_id=incharge_id,
            incharge_recommendation="RECOMMENDED",
            incharge_remarks="Pre-recommended for offline sync validation.",
            incharge_acted_at=now_utc - timedelta(hours=1),
            hod_id=hod_id,
            hod_decision="APPROVED",
            hod_remarks="Approved for offline queue synchronization verification.",
            hod_acted_at=now_utc - timedelta(minutes=30),
            is_backup_approver=False
        )
        db.add(outpass)
        db.flush()  # Assigns outpass.id without committing transaction

        # E) Valid Gate Authorization
        gate_auth = GateAuthorization(
            outpass_id=outpass.id,
            student_id=profile.id,
            auth_code="AUTH-TEST-OFFLINE-001",
            valid_from=valid_start,
            valid_until=valid_end,
            is_used=False
        )
        db.add(gate_auth)

        # Backend compares naive UTC datetime.utcnow() directly against naive UTC database columns.
        check_utc_now = datetime.utcnow()
        backend_valid = (gate_auth.valid_from <= check_utc_now <= gate_auth.valid_until) and (not gate_auth.is_used)
        if not backend_valid:
            raise ValueError(f"Authorization failed backend UTC validation rule: now={check_utc_now}, valid_until={gate_auth.valid_until}")

        # Rule B: Actual Frontend Offline Function (offline_sync.js: lookupLocally)
        # Directly invoke OfflineSyncManager.lookupLocally() using the exact serialized cache schema
        # generated by gate_routes.py /gate/api/sync-cache.
        serialized_valid_from = gate_auth.valid_from.isoformat()
        serialized_valid_until = gate_auth.valid_until.isoformat()

        test_payload = {
            "students": [{
                "id": profile.id,
                "roll_number": profile.roll_number,
                "name": user.full_name,
                "department": dept.code,
                "qr_token": profile.qr_token,
                "current_status": profile.current_campus_status.value
            }],
            "authorizations": [{
                "auth_code": gate_auth.auth_code,
                "student_id": profile.id,
                "roll_number": profile.roll_number,
                "student_name": user.full_name,
                "department": dept.code,
                "qr_token": profile.qr_token,
                "valid_from": serialized_valid_from,
                "valid_until": serialized_valid_until,
                "reason": outpass.reason_category
            }]
        }

        # Run actual OfflineSyncManager.lookupLocally in Node.js
        node_verify_script = f"""
        const path = require('path');
        const {{ OfflineSyncManager }} = require(path.join(process.cwd(), 'app/static/js/offline_sync.js'));
        const mockStore = {{
            'gate_students_cache': JSON.stringify({json.dumps(test_payload['students'])}),
            'gate_authorizations_cache': JSON.stringify({json.dumps(test_payload['authorizations'])})
        }};
        global.localStorage = {{
            getItem: (k) => mockStore[k] || null
        }};
        const res = OfflineSyncManager.lookupLocally('{profile.roll_number}');
        process.stdout.write(JSON.stringify(res));
        """

        try:
            js_res = subprocess.run(["node", "-e", node_verify_script], capture_output=True, text=True, check=True)
            lookup_result = json.loads(js_res.stdout)
            if not lookup_result.get("found"):
                raise ValueError(f"Offline lookup failed to find student: {lookup_result.get('message')}")
            if lookup_result.get("auth_status") != "APPROVED_VALID" or not lookup_result.get("is_exit_permitted"):
                raise ValueError(f"Offline lookup produced non-approved status: {lookup_result.get('auth_status')} ({lookup_result.get('auth_message')})")
        except Exception as js_err:
            raise RuntimeError(f"Actual OfflineSyncManager.lookupLocally validation failed: {js_err}")

        # Single atomic commit: all records commit together or none do
        db.commit()
        db.refresh(profile)
        db.refresh(outpass)
        db.refresh(gate_auth)

        print("[OK] Single transaction committed successfully!")
        print("=" * 75)
        print("DEDICATED TEST RECORD DETAILS:")
        print(f"  - Student Roll Number : {profile.roll_number}")
        print(f"  - Student Full Name   : {user.full_name}")
        print(f"  - Student Username    : {user.username}")
        print(f"  - Temporary Password  : {temp_password}")
        print(f"  - Initial Status      : {profile.current_campus_status.value}")
        print(f"  - Photo URL           : {profile.photo_url}")
        print(f"  - QR Code File        : {qr_file}")
        print(f"  - Approved Out-Pass   : {outpass.request_number} (Status: {outpass.status.value})")
        print(f"  - Gate Auth Code      : {gate_auth.auth_code}")
        print(f"  - Valid From (UTC)    : {valid_start.strftime('%d-%b-%Y %I:%M %p')}")
        print(f"  - Valid Until (UTC)   : {valid_end.strftime('%d-%b-%Y %I:%M %p')}")
        print(f"  - Serialized ValidFrom: {serialized_valid_from}")
        print(f"  - Serialized ValidUntl: {serialized_valid_until}")
        print(f"  - Backend Rule Check  : PASSED (gate_routes.py: naive UTC check)")
        print(f"  - Frontend Function   : PASSED (OfflineSyncManager.lookupLocally returned APPROVED_VALID)")
        print("=" * 75)
        print("\nNOTE ON TEMPORARY PASSWORD:")
        print("  The temporary password above was generated at runtime and is printed strictly to")
        print("  this private terminal session. It is NOT saved in any documentation or test files.")
        print("  You can use it if you wish to log in as the student at /login.")
        print("  For the Security Gate Console test, you only need to enter TEST_STUDENT_OFFLINE at /gate/dashboard.")
        print("=" * 75)

    except Exception as e:
        db.rollback()
        print(f"[ERROR] Transaction rolled back due to error: {e}")

        # Clean up only files newly created during this specific failed run
        for f in newly_created_files:
            try:
                if f.exists():
                    f.unlink()
                    print(f"[CLEANUP] Deleted uncommitted file: {f.name}")
            except Exception as cleanup_err:
                print(f"[WARN] Failed to delete {f}: {cleanup_err}")

        raise e
    finally:
        db.close()


if __name__ == "__main__":
    setup_offline_test_student()
