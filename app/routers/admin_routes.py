from datetime import datetime
from typing import Optional
from fastapi import APIRouter, Depends, Request, Form, HTTPException, status
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    User, UserRole, Department, CollegeClass, StudentProfile, FacultyProfile,
    CampusStatus, OutPassRequest, OutPassStatus, GateMovementRecord, MovementType,
    RecordSource, AttendanceHeadcount, AuditLog, CollegeConfig, Notification
)
from app.auth import require_roles, hash_password, log_audit, create_notification
from app.qr_service import generate_secure_qr_token, generate_qr_code_image
from app.templates_env import templates

router = APIRouter(prefix="/admin", tags=["Administrator"])


@router.get("/dashboard", response_class=HTMLResponse)
def admin_dashboard(
    request: Request,
    user: User = Depends(require_roles([UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    # Overall metrics
    total_students = db.query(StudentProfile).count()
    inside_count = db.query(StudentProfile).filter(StudentProfile.current_campus_status == CampusStatus.INSIDE).count()
    outside_count = db.query(StudentProfile).filter(StudentProfile.current_campus_status == CampusStatus.OUTSIDE).count()

    total_users = db.query(User).count()
    pending_outpasses = db.query(OutPassRequest).filter(OutPassRequest.status.in_([OutPassStatus.PENDING, OutPassStatus.RECOMMENDED])).count()
    approved_outpasses = db.query(OutPassRequest).filter(OutPassRequest.status == OutPassStatus.APPROVED).count()

    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    movements_today = db.query(GateMovementRecord).filter(GateMovementRecord.timestamp >= today_start).count()
    emergency_exits_today = db.query(GateMovementRecord).filter(
        GateMovementRecord.timestamp >= today_start,
        GateMovementRecord.is_emergency == True
    ).count()

    headcount_discrepancies = db.query(AttendanceHeadcount).filter(AttendanceHeadcount.flagged_for_verification == True).count()

    # Lists
    departments = db.query(Department).order_by(Department.id.asc()).all()
    classes = db.query(CollegeClass).all()
    users_list = db.query(User).order_by(User.created_at.desc(), User.id.desc()).all()
    students_list = db.query(StudentProfile).all()
    faculty_list = db.query(User).filter(User.role.in_([UserRole.FACULTY, UserRole.HOD])).all()

    recent_movements = db.query(GateMovementRecord).order_by(GateMovementRecord.timestamp.desc(), GateMovementRecord.id.desc()).limit(25).all()
    audit_logs = db.query(AuditLog).order_by(AuditLog.timestamp.desc(), AuditLog.id.desc()).limit(50).all()

    # Configurations
    cfg_closing = db.query(CollegeConfig).filter(CollegeConfig.config_key == "COLLEGE_CLOSING_TIME").first()
    closing_time = cfg_closing.config_value if cfg_closing else "16:30"

    cfg_rem = db.query(CollegeConfig).filter(CollegeConfig.config_key == "CLOSING_REMINDER_MINUTES").first()
    reminder_mins = cfg_rem.config_value if cfg_rem else "30"

    return templates.TemplateResponse("admin_dashboard.html", {
        "request": request,
        "user": user,
        "total_students": total_students,
        "inside_count": inside_count,
        "outside_count": outside_count,
        "total_users": total_users,
        "pending_outpasses": pending_outpasses,
        "approved_outpasses": approved_outpasses,
        "movements_today": movements_today,
        "emergency_exits_today": emergency_exits_today,
        "headcount_discrepancies": headcount_discrepancies,
        "departments": departments,
        "classes": classes,
        "users_list": users_list,
        "students_list": students_list,
        "faculty_list": faculty_list,
        "recent_movements": recent_movements,
        "audit_logs": audit_logs,
        "closing_time": closing_time,
        "reminder_mins": reminder_mins,
    })

@router.post("/api/update-closing-time")
def update_closing_time(
    request: Request,
    closing_time: str = Form(...),
    reminder_mins: int = Form(30),
    user: User = Depends(require_roles([UserRole.ADMIN])),
    db: Session = Depends(get_db)
):

    clean_time = closing_time.strip()

    try:
        datetime.strptime(clean_time, "%H:%M")
    except ValueError:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": "Invalid closing time. Use 24-hour HH:MM format."
            }
        )

    if not 5 <= reminder_mins <= 120:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": "Reminder time must be between 5 and 120 minutes."
            }
        )
    cfg_time = db.query(CollegeConfig).filter(CollegeConfig.config_key == "COLLEGE_CLOSING_TIME").first()
    if cfg_time:
        cfg_time.config_value = clean_time
    else:
        cfg_time = CollegeConfig(config_key="COLLEGE_CLOSING_TIME", config_value=clean_time)
        db.add(cfg_time)

    cfg_rem = db.query(CollegeConfig).filter(CollegeConfig.config_key == "CLOSING_REMINDER_MINUTES").first()
    if cfg_rem:
        cfg_rem.config_value = str(reminder_mins)
    else:
        cfg_rem = CollegeConfig(config_key="CLOSING_REMINDER_MINUTES", config_value=str(reminder_mins))
        db.add(cfg_rem)

    db.commit()

    log_audit(db, user, "CONFIG_UPDATED", "CollegeConfig", None, f"Closing time set to {clean_time}, reminder buffer {reminder_mins}m", request)

    return JSONResponse(content={"success": True, "message": f"College closing time updated to {clean_time}."})

@router.post("/api/assign-approvers")
def assign_approvers(
    request: Request,
    department_id: int = Form(...),
    primary_incharge_id: Optional[int] = Form(None),
    backup_incharge_id: Optional[int] = Form(None),
    primary_hod_id: Optional[int] = Form(None),
    backup_hod_id: Optional[int] = Form(None),
    user: User = Depends(require_roles([UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    dept = db.query(Department).filter(Department.id == department_id).first()
    if not dept:
        return JSONResponse(status_code=404, content={"success": False, "message": "Department not found."})

        assignments = [
        (primary_incharge_id, UserRole.FACULTY, "Primary In-Charge"),
        (backup_incharge_id, UserRole.FACULTY, "Backup In-Charge"),
        (primary_hod_id, UserRole.HOD, "Primary HOD"),
        (backup_hod_id, UserRole.HOD, "Backup HOD"),
    ]

    for assigned_id, expected_role, position in assignments:
        if assigned_id is None:
            continue

        assigned_user = db.query(User).filter(
            User.id == assigned_id
        ).first()

        if not assigned_user:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": f"{position} account does not exist."
                }
            )

        if not assigned_user.is_active:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": f"{position} account is inactive."
                }
            )

        if assigned_user.role != expected_role:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": f"{position} must have the {expected_role.value} role."
                }
            )

    if (
        primary_incharge_id is not None
        and primary_incharge_id == backup_incharge_id
    ):
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": "Primary and backup In-Charge must be different users."
            }
        )

    if (
        primary_hod_id is not None
        and primary_hod_id == backup_hod_id
    ):
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": "Primary and backup HOD must be different users."
            }
        )

    dept.primary_incharge_id = primary_incharge_id or None
    dept.backup_incharge_id = backup_incharge_id or None
    dept.primary_hod_id = primary_hod_id or None
    dept.backup_hod_id = backup_hod_id or None

    db.commit()

    log_audit(
        db, user, "APPROVER_ASSIGNMENTS_UPDATED", "Department", str(dept.id),
        f"Dept {dept.code}: Primary Incharge: {primary_incharge_id}, Backup Incharge: {backup_incharge_id}, Primary HOD: {primary_hod_id}, Backup HOD: {backup_hod_id}",
        request
    )

    return JSONResponse(content={"success": True, "message": f"Approvers for {dept.name} updated successfully."})


@router.post("/api/correct-movement")
def correct_movement(
    request: Request,
    student_id: int = Form(...),
    target_status: str = Form(...),
    reason: str = Form(...),
    user: User = Depends(require_roles([UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    student = db.query(StudentProfile).filter(
        StudentProfile.id == student_id
    ).first()

    if not student:
        return JSONResponse(
            status_code=404,
            content={
                "success": False,
                "message": "Student not found."
            }
        )

    normalized_status = target_status.strip().upper()

    if normalized_status not in {"INSIDE", "OUTSIDE"}:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": "Invalid campus status. Choose INSIDE or OUTSIDE."
            }
        )

    clean_reason = reason.strip()

    if not clean_reason:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": "A correction reason is required."
            }
        )

    old_status = student.current_campus_status.value
    new_status = CampusStatus[normalized_status]
    student.current_campus_status = new_status

    m_type = (
        MovementType.ENTRY
        if new_status == CampusStatus.INSIDE
        else MovementType.EXIT
    )

    record = GateMovementRecord(
        student_id=student.id,
        movement_type=m_type,
        timestamp=datetime.utcnow(),
        gate_name="Administrative Office Correction",
        security_staff_id=user.id,
        record_source=RecordSource.MANUAL_CORRECTION,
        is_corrected=True,
        correction_reason=clean_reason,
        corrected_by_admin_id=user.id,
        corrected_at=datetime.utcnow(),
        original_movement_type=old_status if len(old_status) <= 20 else None
    )

    db.add(record)
    db.flush()

    student.latest_movement_id = record.id

    db.commit()

    log_audit(
        db,
        user,
        "MOVEMENT_RECORD_CORRECTED",
        "StudentProfile",
        str(student.id),
        f"Admin correction for {student.roll_number}: changed from {old_status} to {normalized_status}. Mandatory Reason: {clean_reason}",
        request
    )

    return JSONResponse(content={
        "success": True,
        "message": f"Student status corrected from {old_status} to {normalized_status}. Correction audit logged.",
        "new_status": normalized_status
    })

@router.post("/api/users/create")
def create_user(
    request: Request,
    username: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    full_name: str = Form(...),
    role: str = Form(...),
    phone: Optional[str] = Form(None),
    roll_number: Optional[str] = Form(None),
    department_id: Optional[str] = Form(None),
    class_id: Optional[int] = Form(None),
    parent_name: Optional[str] = Form("Parent"),
    parent_phone: Optional[str] = Form("+91 9999999999"),
    user: User = Depends(require_roles([UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    clean_username = username.strip()
    clean_email = email.strip().lower()
    clean_full_name = full_name.strip()
    clean_phone = phone.strip() if phone and phone.strip() else None
    clean_roll = roll_number.strip().upper() if roll_number and roll_number.strip() else None
    clean_parent_name = (parent_name or "Parent").strip() or "Parent"
    clean_parent_phone = (parent_phone or "+91 9999999999").strip() or "+91 9999999999"

    parsed_department_id: Optional[int] = None
    if department_id is not None and str(department_id).strip() != "":
        try:
            parsed_department_id = int(str(department_id).strip())
        except ValueError:
            return JSONResponse(status_code=400, content={"success": False, "message": "Invalid department selection."})

    if not clean_username or len(clean_username) > 50:
        return JSONResponse(status_code=400, content={"success": False, "message": "Username is required and must not exceed 50 characters."})
    if not clean_email or len(clean_email) > 100:
        return JSONResponse(status_code=400, content={"success": False, "message": "Email is required and must not exceed 100 characters."})
    if not clean_full_name or len(clean_full_name) > 100:
        return JSONResponse(status_code=400, content={"success": False, "message": "Full name is required and must not exceed 100 characters."})
    if not password or not password.strip():
        return JSONResponse(status_code=400, content={"success": False, "message": "Password is required."})
    if clean_phone and len(clean_phone) > 20:
        return JSONResponse(status_code=400, content={"success": False, "message": "Phone number must not exceed 20 characters."})

    try:
        user_role = UserRole[role.strip().upper()]
    except KeyError:
        return JSONResponse(status_code=400, content={"success": False, "message": f"Invalid role '{role}'."})

    existing = db.query(User).filter((User.username == clean_username) | (User.email == clean_email)).first()
    if existing:
        return JSONResponse(status_code=400, content={"success": False, "message": "Username or Email already exists."})

    if user_role == UserRole.STUDENT:
        if not clean_roll:
            return JSONResponse(status_code=400, content={"success": False, "message": "Roll number is required for student accounts."})
        if parsed_department_id is None:
            return JSONResponse(status_code=400, content={"success": False, "message": "Department is required for student accounts."})

    if user_role == UserRole.STUDENT:
        if len(clean_roll) > 30:
            return JSONResponse(status_code=400, content={"success": False, "message": "Roll number must not exceed 30 characters."})
        if len(clean_parent_name) > 100:
            return JSONResponse(status_code=400, content={"success": False, "message": "Parent name must not exceed 100 characters."})
        if len(clean_parent_phone) > 20:
            return JSONResponse(status_code=400, content={"success": False, "message": "Parent phone must not exceed 20 characters."})
        if db.query(StudentProfile).filter(StudentProfile.roll_number == clean_roll).first():
            return JSONResponse(status_code=400, content={"success": False, "message": f"Roll number '{clean_roll}' already exists."})
        dept = db.query(Department).filter(Department.id == parsed_department_id).first()
        if not dept:
            return JSONResponse(status_code=404, content={"success": False, "message": "Department not found."})
        if class_id is not None:
            college_class = db.query(CollegeClass).filter(CollegeClass.id == class_id).first()
            if not college_class:
                return JSONResponse(status_code=404, content={"success": False, "message": "Class not found."})
            if college_class.department_id != dept.id:
                return JSONResponse(status_code=400, content={"success": False, "message": "Selected class does not belong to the specified department."})
    elif user_role in [UserRole.FACULTY, UserRole.HOD] and parsed_department_id is not None:
        dept = db.query(Department).filter(Department.id == parsed_department_id).first()
        if not dept:
            return JSONResponse(status_code=404, content={"success": False, "message": "Department not found."})

    new_user = User(
        username=clean_username,
        email=clean_email,
        hashed_password=hash_password(password),
        full_name=clean_full_name,
        phone=clean_phone,
        role=user_role,
        is_active=True
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    if user_role == UserRole.STUDENT:
        qr_token = generate_secure_qr_token(clean_roll)

        profile = StudentProfile(
            user_id=new_user.id,
            roll_number=clean_roll,
            department_id=parsed_department_id,
            class_id=class_id if class_id else None,
            year_of_study="3rd Year",
            qr_token=qr_token,
            current_campus_status=CampusStatus.INSIDE,
            parent_name=clean_parent_name,
            parent_phone=clean_parent_phone
        )
        db.add(profile)
        db.commit()
        generate_qr_code_image(qr_token, f"{clean_roll}_qr.png")

    elif user_role in [UserRole.FACULTY, UserRole.HOD] and parsed_department_id is not None:
        fac = FacultyProfile(
            user_id=new_user.id,
            employee_id=f"EMP-{new_user.id:03d}",
            department_id=parsed_department_id,
            designation="Faculty Member" if user_role == UserRole.FACULTY else "Head of Department"
        )
        db.add(fac)
        db.commit()

    log_audit(db, user, "USER_CREATED", "User", str(new_user.id), f"Created {user_role.value} account: {clean_username}", request)

    return JSONResponse(content={"success": True, "message": f"User {clean_username} ({user_role.value}) created successfully."})


@router.post("/api/users/toggle-status/{target_user_id}")
def toggle_user_status(
    target_user_id: int,
    request: Request,
    user: User = Depends(require_roles([UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    target = db.query(User).filter(User.id == target_user_id).first()
    if not target:
        return JSONResponse(status_code=404, content={"success": False, "message": "User not found."})

    target.is_active = not target.is_active
    db.commit()

    log_audit(db, user, "USER_STATUS_TOGGLED", "User", str(target.id), f"Toggled active status of {target.username} to {target.is_active}", request)

    return JSONResponse(content={"success": True, "is_active": target.is_active, "message": f"User status updated."})
