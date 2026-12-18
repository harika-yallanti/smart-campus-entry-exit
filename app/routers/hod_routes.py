import uuid
from datetime import datetime, timedelta
from typing import Optional
from fastapi import APIRouter, Depends, Request, Form, HTTPException, status
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    User, UserRole, Department, StudentProfile, OutPassRequest,
    OutPassStatus, GateAuthorization, GateMovementRecord, CampusStatus, Notification
)
from app.auth import require_roles, log_audit, create_notification
from app.templates_env import templates
from app.timezone_utils import ist_to_utc_naive, parse_ist_outpass_datetime

router = APIRouter(prefix="/hod", tags=["HOD"])


@router.get("/dashboard", response_class=HTMLResponse)
def hod_dashboard(
    request: Request,
    user: User = Depends(require_roles([UserRole.HOD, UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    # Find departments where this user is primary HOD or backup HOD
    dept_query = db.query(Department).filter(
        (Department.primary_hod_id == user.id) | (Department.backup_hod_id == user.id)
    )
    departments = dept_query.all()
    dept_ids = [d.id for d in departments]

    is_backup = False
    for d in departments:
        if d.backup_hod_id == user.id and d.primary_hod_id != user.id:
            is_backup = True

    if not dept_ids and user.role == UserRole.ADMIN:
        departments = db.query(Department).all()
        dept_ids = [d.id for d in departments]

    # Out-pass requests awaiting HOD action
    # Includes:
    # 1) Emergency requests (even if still PENDING)
    # 2) Normal requests that are RECOMMENDED by In-charge
    all_requests = db.query(OutPassRequest).join(StudentProfile).filter(
        StudentProfile.department_id.in_(dept_ids)
    ).order_by(OutPassRequest.created_at.desc(), OutPassRequest.id.desc()).all() if dept_ids else []

    emergency_requests = [
        r for r in all_requests
        if r.request_type == "EMERGENCY" and r.status in [OutPassStatus.PENDING, OutPassStatus.RECOMMENDED]
    ]

    pending_sanction = [
        r for r in all_requests
        if r.request_type == "NORMAL" and r.status == OutPassStatus.RECOMMENDED
    ]

    approved_history = [
        r for r in all_requests
        if r.status in [OutPassStatus.APPROVED, OutPassStatus.USED]
    ]

    rejected_history = [
        r for r in all_requests
        if r.status == OutPassStatus.REJECTED
    ]

    # Department movement records
    movements = db.query(GateMovementRecord).join(StudentProfile).filter(
        StudentProfile.department_id.in_(dept_ids)
    ).order_by(GateMovementRecord.timestamp.desc(), GateMovementRecord.id.desc()).limit(25).all() if dept_ids else []

    # Statistics
    total_inside = db.query(StudentProfile).filter(
        StudentProfile.department_id.in_(dept_ids),
        StudentProfile.current_campus_status == CampusStatus.INSIDE
    ).count() if dept_ids else 0

    total_outside = db.query(StudentProfile).filter(
        StudentProfile.department_id.in_(dept_ids),
        StudentProfile.current_campus_status == CampusStatus.OUTSIDE
    ).count() if dept_ids else 0

    return templates.TemplateResponse("hod_dashboard.html", {
        "request": request,
        "user": user,
        "departments": departments,
        "is_backup": is_backup,
        "emergency_requests": emergency_requests,
        "pending_sanction": pending_sanction,
        "approved_history": approved_history,
        "rejected_history": rejected_history,
        "movements": movements,
        "total_inside": total_inside,
        "total_outside": total_outside,
    })


@router.post("/api/decision/{outpass_id}")
def hod_decision(
    outpass_id: int,
    request: Request,
    decision: str = Form(...),  # "APPROVED" or "REJECTED"
    remarks: str = Form(""),
    is_backup_action: bool = Form(False),
    user: User = Depends(require_roles([UserRole.HOD, UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    outpass = db.query(OutPassRequest).filter(OutPassRequest.id == outpass_id).first()
    if not outpass:
        return JSONResponse(status_code=404, content={"success": False, "message": "Out-pass not found."})

    if not outpass.student or not outpass.student.department_id:
        return JSONResponse(status_code=404, content={"success": False, "message": "Student department information not found."})

    dept = db.query(Department).filter(Department.id == outpass.student.department_id).first()
    if user.role != UserRole.ADMIN and (not dept or user.id not in (dept.primary_hod_id, dept.backup_hod_id)):
        return JSONResponse(status_code=403, content={"success": False, "message": "You are not authorized to decide this out-pass request."})

    clean_decision = decision.strip().upper()
    if clean_decision not in ("APPROVED", "REJECTED"):
        return JSONResponse(status_code=400, content={"success": False, "message": "Invalid decision. Use APPROVED or REJECTED."})

    now = datetime.utcnow()

    if clean_decision == "APPROVED":
        # Validate and convert student's campus IST schedule to naive UTC (never fallback silently)
        try:
            exit_dt_ist = parse_ist_outpass_datetime(outpass.exit_date, outpass.exit_time)
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "Invalid or missing out-pass exit date/time. Expected YYYY-MM-DD and HH:MM (IST)."
                }
            )

        valid_from_ist = exit_dt_ist - timedelta(minutes=30)
        clean_return = (outpass.expected_return_time or "").strip()
        if clean_return:
            try:
                valid_until_ist = parse_ist_outpass_datetime(outpass.exit_date, clean_return)
            except ValueError:
                return JSONResponse(
                    status_code=400,
                    content={
                        "success": False,
                        "message": "Invalid expected return time. Expected HH:MM (IST)."
                    }
                )
        else:
            valid_until_ist = valid_from_ist + timedelta(hours=4)

        if valid_until_ist <= valid_from_ist:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "Expected return time must be later than the authorization start time."
                }
            )

        valid_from = ist_to_utc_naive(valid_from_ist)
        valid_until = ist_to_utc_naive(valid_until_ist)

        outpass.hod_id = user.id
        outpass.hod_acted_at = now
        outpass.hod_remarks = remarks.strip()
        outpass.is_backup_approver = is_backup_action
        outpass.hod_decision = "APPROVED"
        outpass.status = OutPassStatus.APPROVED

        # Generate single-use gate authorization
        auth_code = f"AUTH-{outpass.id}-{uuid.uuid4().hex[:8].upper()}"

        # Check if auth already exists
        existing_auth = db.query(GateAuthorization).filter(GateAuthorization.outpass_id == outpass.id).first()
        if existing_auth:
            existing_auth.valid_from = valid_from
            existing_auth.valid_until = valid_until
            existing_auth.is_used = False
            gate_auth = existing_auth
        else:
            gate_auth = GateAuthorization(
                outpass_id=outpass.id,
                student_id=outpass.student_id,
                auth_code=auth_code,
                valid_from=valid_from,
                valid_until=valid_until,
                is_used=False
            )
            db.add(gate_auth)

        # Notify student
        create_notification(
            db=db,
            user_id=outpass.student.user_id,
            title="Out-Pass APPROVED",
            message=f"Your Out-Pass {outpass.request_number} has been APPROVED by HOD {user.full_name}. Gate authorization token generated. Show your QR at the campus gate.",
            category="OUTPASS",
            link_url="/student/dashboard"
        )

        msg = f"Out-Pass {outpass.request_number} APPROVED. Gate authorization generated ({auth_code})."
    else:
        outpass.hod_id = user.id
        outpass.hod_acted_at = now
        outpass.hod_remarks = remarks.strip()
        outpass.is_backup_approver = is_backup_action
        outpass.hod_decision = "REJECTED"
        outpass.status = OutPassStatus.REJECTED

        # Invalidate any gate auth if previously existed
        existing_auth = db.query(GateAuthorization).filter(GateAuthorization.outpass_id == outpass.id).first()
        if existing_auth:
            existing_auth.is_used = True

        create_notification(
            db=db,
            user_id=outpass.student.user_id,
            title="Out-Pass Request Declined by HOD",
            message=f"Your Out-Pass {outpass.request_number} was rejected by HOD {user.full_name}. Remarks: {remarks}",
            category="OUTPASS",
            link_url="/student/dashboard"
        )
        msg = f"Out-Pass {outpass.request_number} REJECTED."

    db.commit()
    log_audit(
        db, user, f"HOD_{clean_decision}", "OutPassRequest", str(outpass.id),
        f"HOD {clean_decision} for {outpass.request_number} by {user.full_name} (Backup: {is_backup_action}). Remarks: {remarks}",
        request
    )

    return JSONResponse(content={"success": True, "message": msg})
