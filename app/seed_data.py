import os
from datetime import datetime, timedelta
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.models import (
    User, UserRole, Department, CollegeClass, StudentProfile, FacultyProfile,
    CampusStatus, OutPassRequest, OutPassStatus, GateAuthorization,
    GateMovementRecord, MovementType, RecordSource, AttendanceHeadcount,
    Notification, CollegeConfig, AuditLog
)
from app.auth import hash_password
from app.qr_service import generate_secure_qr_token, generate_qr_code_image
from app.config import DEFAULT_CLOSING_TIME, DEFAULT_REMINDER_MINUTES
from app.timezone_utils import campus_now_ist


def ensure_default_configs(db: Session):
    defaults = [
        ("COLLEGE_CLOSING_TIME", DEFAULT_CLOSING_TIME, "Daily college closing time (24h format)"),
        ("CLOSING_REMINDER_MINUTES", str(DEFAULT_REMINDER_MINUTES), "Minutes before closing to trigger in-portal student reminder"),
        ("COLLEGE_NAME", "Apex Institute of Technology & Science", "Institution Name"),
        ("GATE_LOCATION", "Main Security Gate No. 1", "Default Gate checkpoint"),
    ]
    added = False
    for key, value, description in defaults:
        if db.query(CollegeConfig).filter(CollegeConfig.config_key == key).first() is None:
            db.add(CollegeConfig(config_key=key, config_value=value, description=description))
            added = True
    if added:
        db.commit()


DEFAULT_DEPARTMENTS = (
    ("CSE", "Computer Science and Engineering", "Department of Computer Science and Engineering"),
    ("IT", "Information Technology", "Department of Information Technology"),
    ("ECE", "Electronics and Communication Engineering", "Department of Electronics and Communication Engineering"),
    ("EEE", "Electrical and Electronics Engineering", "Department of Electrical and Electronics Engineering"),
)


def ensure_default_departments(db: Session):
    existing_codes = {
        code.strip().upper()
        for (code,) in db.query(Department.code).all()
        if code and code.strip()
    }
    for code, name, description in DEFAULT_DEPARTMENTS:
        if code.upper() in existing_codes:
            continue
        db.add(Department(code=code, name=name, description=description))
        try:
            db.commit()
            existing_codes.add(code.upper())
        except IntegrityError:
            db.rollback()
            existing_codes.add(code.upper())


def bootstrap_production_admin(db: Session):
    ensure_default_configs(db)
    ensure_default_departments(db)
    if db.query(User).first():
        return

    username = os.environ.get("BOOTSTRAP_ADMIN_USERNAME", "").strip()
    email = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "").strip().lower()
    password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
    full_name = os.environ.get("BOOTSTRAP_ADMIN_FULL_NAME", "System Administrator").strip() or "System Administrator"

    missing = [
        name for name, val in (
            ("BOOTSTRAP_ADMIN_USERNAME", username),
            ("BOOTSTRAP_ADMIN_EMAIL", email),
            ("BOOTSTRAP_ADMIN_PASSWORD", password.strip()),
        ) if not val
    ]
    if missing:
        raise RuntimeError(
            "Database has no users and demo seeding is disabled. "
            f"Set {', '.join(missing)} to bootstrap the initial administrator."
        )

    if len(username) > 50 or len(email) > 100 or len(full_name) > 100:
        raise ValueError("Bootstrap administrator fields exceed database column length limits.")

    admin_user = User(
        username=username,
        email=email,
        hashed_password=hash_password(password),
        full_name=full_name,
        role=UserRole.ADMIN,
        is_active=True,
    )
    db.add(admin_user)
    db.commit()
    db.refresh(admin_user)

    db.add(AuditLog(
        username="system",
        role="SYSTEM",
        action="ADMIN_BOOTSTRAPPED",
        target_entity="User",
        target_id=str(admin_user.id),
        details=f"Initial administrator '{username}' bootstrapped.",
    ))
    db.commit()


def seed_database(db: Session):
    """Seed initial demonstration data if database is empty."""
    if db.query(User).first():
        print("Database already contains data. Skipping initial seeding.")
        return

    print("Seeding Smart College Entry & Exit Management System demonstration data...")

    ensure_default_configs(db)

    # 2. Users & Roles
    # Passwords for demo:
    # Admin: Admin@123
    # HOD: Hod@123
    # Faculty: Faculty@123
    # Security: Security@123
    # Student: Student@123

    users_data = [
        # Administrator
        {"username": "admin", "email": "admin@apex.edu", "full_name": "Dr. V. K. Ramaswamy", "role": UserRole.ADMIN, "pwd": "Admin@123", "phone": "+91 9876543210"},

        # HOD CSE (Primary)
        {"username": "hod_cse", "email": "hod.cse@apex.edu", "full_name": "Prof. S. R. Meenakshi", "role": UserRole.HOD, "pwd": "Hod@123", "phone": "+91 9876543211"},

        # Backup HOD (Alternate approver)
        {"username": "hod_backup", "email": "hod.backup@apex.edu", "full_name": "Prof. T. K. Raghavan", "role": UserRole.HOD, "pwd": "Hod@123", "phone": "+91 9876543212"},

        # Faculty / In-charge (Primary)
        {"username": "incharge_cse", "email": "incharge.cse@apex.edu", "full_name": "Dr. Rajesh K. Nair", "role": UserRole.FACULTY, "pwd": "Faculty@123", "phone": "+91 9876543213"},

        # Backup In-charge
        {"username": "incharge_backup", "email": "incharge.backup@apex.edu", "full_name": "Dr. Priya Sundaram", "role": UserRole.FACULTY, "pwd": "Faculty@123", "phone": "+91 9876543214"},

        # Security Guard / Watchman
        {"username": "security_main", "email": "security.main@apex.edu", "full_name": "Officer B. Shankaran", "role": UserRole.SECURITY, "pwd": "Security@123", "phone": "+91 9876543215"},

        # Students
        {"username": "student1", "email": "aarav.sharma@student.apex.edu", "full_name": "Aarav Sharma", "role": UserRole.STUDENT, "pwd": "Student@123", "phone": "+91 9876543220"},
        {"username": "student2", "email": "ananya.verma@student.apex.edu", "full_name": "Ananya Verma", "role": UserRole.STUDENT, "pwd": "Student@123", "phone": "+91 9876543221"},
        {"username": "student3", "email": "rohan.patel@student.apex.edu", "full_name": "Rohan Patel", "role": UserRole.STUDENT, "pwd": "Student@123", "phone": "+91 9876543222"},
    ]

    created_users = {}
    for u in users_data:
        user_obj = User(
            username=u["username"],
            email=u["email"],
            hashed_password=hash_password(u["pwd"]),
            full_name=u["full_name"],
            phone=u["phone"],
            role=u["role"],
            is_active=True
        )
        db.add(user_obj)
        db.commit()
        db.refresh(user_obj)
        created_users[u["username"]] = user_obj

    # 3. Departments
    dept_cse = Department(
        code="CSE",
        name="Computer Science & Engineering",
        description="Department of Computer Science and Engineering",
        primary_incharge_id=created_users["incharge_cse"].id,
        backup_incharge_id=created_users["incharge_backup"].id,
        primary_hod_id=created_users["hod_cse"].id,
        backup_hod_id=created_users["hod_backup"].id
    )
    dept_it = Department(
        code="IT",
        name="Information Technology",
        description="Department of Information Technology",
        primary_incharge_id=created_users["incharge_cse"].id,
        primary_hod_id=created_users["hod_cse"].id
    )
    db.add_all([dept_cse, dept_it])
    db.commit()
    db.refresh(dept_cse)
    db.refresh(dept_it)
    ensure_default_departments(db)

    # 4. Classes
    class_3a = CollegeClass(department_id=dept_cse.id, name="CSE-3A", year_level="3rd Year", section="A", total_enrolled=60)
    class_3b = CollegeClass(department_id=dept_cse.id, name="CSE-3B", year_level="3rd Year", section="B", total_enrolled=58)
    class_it2 = CollegeClass(department_id=dept_it.id, name="IT-2A", year_level="2nd Year", section="A", total_enrolled=55)
    db.add_all([class_3a, class_3b, class_it2])
    db.commit()
    db.refresh(class_3a)
    db.refresh(class_3b)
    db.refresh(class_it2)

    # 5. Faculty Profiles
    fac_profiles = [
        FacultyProfile(user_id=created_users["incharge_cse"].id, employee_id="FAC-CSE-012", department_id=dept_cse.id, designation="Associate Professor & 3rd Year In-charge", office_cabin="CSE Block-2, Cabin 304"),
        FacultyProfile(user_id=created_users["incharge_backup"].id, employee_id="FAC-CSE-019", department_id=dept_cse.id, designation="Assistant Professor & Backup In-charge", office_cabin="CSE Block-2, Cabin 309"),
        FacultyProfile(user_id=created_users["hod_cse"].id, employee_id="HOD-CSE-001", department_id=dept_cse.id, designation="Professor & Head of Department", office_cabin="CSE Block-1, HOD Office"),
        FacultyProfile(user_id=created_users["hod_backup"].id, employee_id="HOD-CSE-004", department_id=dept_cse.id, designation="Senior Professor & Alternate HOD", office_cabin="CSE Block-1, Room 102"),
    ]
    db.add_all(fac_profiles)
    db.commit()

    # 6. Student Profiles & QR generation
    students_info = [
        {
            "username": "student1",
            "roll": "22A91A0501",
            "dept": dept_cse.id,
            "class_id": class_3a.id,
            "year": "3rd Year",
            "parent_name": "Suresh Sharma",
            "parent_phone": "+91 9440112233",
            "parent_email": "suresh.sharma.parent@gmail.com",
            "status": CampusStatus.INSIDE,
            "hostelite": False,
        },
        {
            "username": "student2",
            "roll": "22A91A0542",
            "dept": dept_cse.id,
            "class_id": class_3a.id,
            "year": "3rd Year",
            "parent_name": "Devendra Verma",
            "parent_phone": "+91 9440112244",
            "parent_email": "d.verma.parent@gmail.com",
            "status": CampusStatus.INSIDE,
            "hostelite": True,
        },
        {
            "username": "student3",
            "roll": "22A91A1208",
            "dept": dept_it.id,
            "class_id": class_it2.id,
            "year": "2nd Year",
            "parent_name": "Kirit Patel",
            "parent_phone": "+91 9440112255",
            "parent_email": "kirit.patel.parent@gmail.com",
            "status": CampusStatus.INSIDE,
            "hostelite": False,
        },
    ]

    created_student_profiles = {}
    for s in students_info:
        user_obj = created_users[s["username"]]
        qr_token = generate_secure_qr_token(s["roll"])
        qr_img_path = generate_qr_code_image(qr_token, f"{s['roll']}_qr.png")

        profile = StudentProfile(
            user_id=user_obj.id,
            roll_number=s["roll"],
            department_id=s["dept"],
            class_id=s["class_id"],
            year_of_study=s["year"],
            photo_url=f"/static/uploads/avatars/{s['roll']}.png",
            qr_token=qr_token,
            current_campus_status=s["status"],
            parent_name=s["parent_name"],
            parent_phone=s["parent_phone"],
            parent_email=s["parent_email"],
            address="Plot 45, Jubilee Enclave, Hyderabad",
            is_hostelite=s["hostelite"],
            emergency_contact=s["parent_phone"]
        )
        db.add(profile)
        db.commit()
        db.refresh(profile)
        created_student_profiles[s["username"]] = profile

    # 7. Initial Gate Movements (Morning Entry at 08:30 AM IST today)
    now_ist = campus_now_ist()
    today_str = now_ist.strftime("%Y-%m-%d")
    morning_time = datetime.utcnow().replace(hour=3, minute=0, second=0, microsecond=0) # 08:30 AM IST (approx UTC)

    for username, stu_profile in created_student_profiles.items():
        entry_record = GateMovementRecord(
            student_id=stu_profile.id,
            movement_type=MovementType.ENTRY,
            timestamp=morning_time,
            gate_name="Main Campus Gate",
            security_staff_id=created_users["security_main"].id,
            record_source=RecordSource.ONLINE,
            is_emergency=False
        )
        db.add(entry_record)
        db.commit()
        db.refresh(entry_record)
        stu_profile.latest_movement_id = entry_record.id
        db.commit()

    # 8. Out-Pass Demonstrations:
    # A) student1: Approved Out-Pass with Active GateAuthorization (ready for scanning at the gate!)
    now = datetime.utcnow()
    valid_start = now - timedelta(hours=1)
    valid_end = now + timedelta(hours=4)

    outpass_approved = OutPassRequest(
        request_number="OP-2026-0001",
        student_id=created_student_profiles["student1"].id,
        request_type="NORMAL",
        reason_category="Medical Appointment",
        reason_details="Consultation appointment with dental surgeon at Apollo Clinic regarding severe wisdom tooth ache.",
        exit_date=today_str,
        exit_time=now_ist.strftime("%H:%M"),
        expected_return_time=(now_ist + timedelta(hours=3)).strftime("%H:%M"),
        status=OutPassStatus.APPROVED,
        parent_contact_required=True,
        parent_contacted=True,
        parent_verification_outcome="VERIFIED",
        parent_verification_notes="Called mother at 10:15 AM. Mother verified dental appointment at Apollo Clinic.",
        parent_verified_by_id=created_users["incharge_cse"].id,
        parent_verified_at=now - timedelta(hours=2),
        incharge_id=created_users["incharge_cse"].id,
        incharge_recommendation="RECOMMENDED",
        incharge_remarks="Medical emergency confirmed with parent. Recommended for early exit.",
        incharge_acted_at=now - timedelta(hours=2),
        hod_id=created_users["hod_cse"].id,
        hod_decision="APPROVED",
        hod_remarks="Approved. Student must return and submit medical prescription copy tomorrow.",
        hod_acted_at=now - timedelta(hours=1),
        is_backup_approver=False,
    )
    db.add(outpass_approved)
    db.commit()
    db.refresh(outpass_approved)

    gate_auth = GateAuthorization(
        outpass_id=outpass_approved.id,
        student_id=created_student_profiles["student1"].id,
        auth_code=f"AUTH-PASS-{outpass_approved.id}-AARAV",
        valid_from=valid_start,
        valid_until=valid_end,
        is_used=False
    )
    db.add(gate_auth)
    db.commit()

    # B) student2: Recommended Out-Pass (Waiting for HOD Approval)
    outpass_recommended = OutPassRequest(
        request_number="OP-2026-0002",
        student_id=created_student_profiles["student2"].id,
        request_type="NORMAL",
        reason_category="Family Emergency",
        reason_details="Urgent family function and outstation relative visit. Needed at home by 2:00 PM.",
        exit_date=today_str,
        exit_time="14:00",
        expected_return_time="18:00",
        status=OutPassStatus.RECOMMENDED,
        parent_contact_required=True,
        parent_contacted=True,
        parent_verification_outcome="VERIFIED",
        parent_verification_notes="Parent confirmed request over call. Consent received.",
        parent_verified_by_id=created_users["incharge_cse"].id,
        parent_verified_at=now - timedelta(minutes=45),
        incharge_id=created_users["incharge_cse"].id,
        incharge_recommendation="RECOMMENDED",
        incharge_remarks="Parent verified over phone call. Recommended for HOD sanction.",
        incharge_acted_at=now - timedelta(minutes=45),
    )
    db.add(outpass_recommended)
    db.commit()

    # C) student3: Emergency Out-Pass (Urgent alert for In-charge and HOD!)
    outpass_emergency = OutPassRequest(
        request_number="OP-2026-0003",
        student_id=created_student_profiles["student3"].id,
        request_type="EMERGENCY",
        reason_category="Personal Emergency",
        reason_details="Sudden severe migraine and nausea during lab session. Needs immediate medical rest at home.",
        exit_date=today_str,
        exit_time=now_ist.strftime("%H:%M"),
        expected_return_time="17:00",
        status=OutPassStatus.PENDING,
        parent_contact_required=False,
    )
    db.add(outpass_emergency)
    db.commit()

    # 9. Attendance Headcount sample
    headcount = AttendanceHeadcount(
        faculty_id=created_users["incharge_cse"].id,
        department_id=dept_cse.id,
        class_id=class_3a.id,
        record_date=today_str,
        period_time="10:00 - 11:00 AM",
        expected_count=60,
        actual_count=52,
        discrepancy=-8,
        outside_with_outpass_count=1,
        notes="Physical headcount shows 52 present out of 60 enrolled. 1 student (Aarav) on approved medical out-pass. Discrepancy of 7 students requires departmental physical verification.",
        flagged_for_verification=True
    )
    db.add(headcount)
    db.commit()

    # 10. Notifications
    notifs = [
        Notification(
            user_id=created_users["student1"].id,
            title="Out-Pass Approved",
            message="Your out-pass request OP-2026-0001 has been APPROVED by HOD. Show your QR code at the security gate to exit.",
            category="OUTPASS",
            link_url="/student/dashboard"
        ),
        Notification(
            user_id=created_users["hod_cse"].id,
            title="Out-Pass Awaiting HOD Sanction",
            message="Request OP-2026-0002 for Ananya Verma (CSE-3A) has been recommended by In-charge Dr. Rajesh K. Nair.",
            category="OUTPASS",
            link_url="/hod/dashboard"
        ),
        Notification(
            user_id=created_users["incharge_cse"].id,
            title="URGENT: Emergency Out-Pass Submitted",
            message="Student Rohan Patel submitted an EMERGENCY Out-Pass OP-2026-0003 (Migraine/Nausea). Immediate review requested.",
            category="EMERGENCY",
            link_url="/incharge/dashboard"
        ),
        Notification(
            user_id=created_users["hod_cse"].id,
            title="URGENT: Emergency Out-Pass Alert",
            message="Emergency request OP-2026-0003 from Rohan Patel (IT-2A). Please review.",
            category="EMERGENCY",
            link_url="/hod/dashboard"
        ),
    ]
    db.add_all(notifs)
    db.commit()

    # 11. Initial Audit Log Entries
    audit_entries = [
        AuditLog(username="system", role="SYSTEM", action="SYSTEM_INIT", details="System initialized and sample database seeded successfully."),
        AuditLog(user_id=created_users["student1"].id, username="student1", role="STUDENT", action="OUTPASS_CREATED", target_entity="OutPassRequest", target_id=str(outpass_approved.id), details="Out-pass OP-2026-0001 submitted for medical appointment."),
        AuditLog(user_id=created_users["incharge_cse"].id, username="incharge_cse", role="FACULTY", action="PARENT_VERIFIED", target_entity="OutPassRequest", target_id=str(outpass_approved.id), details="Mother contacted and confirmed medical reason."),
        AuditLog(user_id=created_users["hod_cse"].id, username="hod_cse", role="HOD", action="OUTPASS_APPROVED", target_entity="OutPassRequest", target_id=str(outpass_approved.id), details="HOD approved request OP-2026-0001. Gate authorization generated."),
    ]
    db.add_all(audit_entries)
    db.commit()

    print("Sample database seeded successfully!")
