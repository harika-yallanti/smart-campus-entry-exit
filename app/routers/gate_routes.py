import uuid
from datetime import datetime, timezone
from typing import Optional, List
from fastapi import APIRouter, Depends, Request, Form, HTTPException, status
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    User, UserRole, StudentProfile, OutPassRequest, OutPassStatus,
    GateAuthorization, GateMovementRecord, MovementType, RecordSource,
    CampusStatus, Notification
)
from app.auth import require_roles, log_audit, create_notification
import app.config as config
from app.schemas import OfflineSyncBatchRequest
from app.templates_env import templates
from app.timezone_utils import format_authorization_datetime, format_ist_datetime

router = APIRouter(prefix="/gate", tags=["Security/Gate"])


@router.get("/dashboard", response_class=HTMLResponse)
def security_dashboard(
    request: Request,
    user: User = Depends(require_roles([UserRole.SECURITY, UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    # Today's movements at the gate
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    recent_movements = db.query(GateMovementRecord).filter(
        GateMovementRecord.timestamp >= today_start
    ).order_by(GateMovementRecord.timestamp.desc(), GateMovementRecord.id.desc()).limit(30).all()

    # Pre-synced active authorizations for today
    active_authorizations = db.query(GateAuthorization).join(OutPassRequest).filter(
        GateAuthorization.is_used == False,
        OutPassRequest.status == OutPassStatus.APPROVED
    ).all()

    return templates.TemplateResponse("security_dashboard.html", {
        "request": request,
        "user": user,
        "recent_movements": recent_movements,
        "active_auth_count": len(active_authorizations),
        "show_demo_scanner": (config.APP_ENV or "").strip().lower() != "production",
    })


def _to_utc_iso(dt: datetime) -> str:
    """Serialize a naive-UTC or timezone-aware datetime as an explicit UTC ISO-8601 string."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_utc_naive(ts_str: Optional[str]) -> datetime:
    """Parse an ISO-8601 timestamp (including 'Z' or numeric offsets) into a naive UTC datetime."""
    if not ts_str or not str(ts_str).strip():
        return datetime.utcnow()
    normalized = str(ts_str).strip()
    if normalized.endswith(("Z", "z")):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _to_utc_naive(dt: datetime) -> datetime:
    """Ensure a database or runtime datetime is naive UTC for safe comparison."""
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _evaluate_authorization_status(auth: GateAuthorization, now: datetime) -> tuple[str, str, bool]:
    """Evaluate exact GateAuthorization status, message, and whether EXIT is permitted."""
    outpass = auth.outpass
    if not outpass:
        return (
            "INVALID",
            f"Authorization {auth.auth_code} is not linked to a valid Out-Pass request.",
            False,
        )

    if outpass.status == OutPassStatus.CANCELLED:
        return (
            "CANCELLED",
            f"Out-Pass {outpass.request_number} ({auth.auth_code}) was CANCELLED. Exit denied.",
            False,
        )

    if outpass.status == OutPassStatus.REJECTED:
        return (
            "REJECTED",
            f"Out-Pass {outpass.request_number} ({auth.auth_code}) was REJECTED. Exit denied.",
            False,
        )

    if auth.is_used or outpass.status == OutPassStatus.USED:
        used_time = format_ist_datetime(auth.used_at, "%I:%M %p") if auth.used_at else "earlier"
        return (
            "ALREADY_USED",
            f"Out-Pass authorization {auth.auth_code} was already used on {used_time}!",
            False,
        )

    if outpass.status == OutPassStatus.EXPIRED or now > auth.valid_until:
        return (
            "EXPIRED",
            f"Out-Pass expired on {format_authorization_datetime(auth, auth.valid_until)}. Exit denied. Contact In-charge.",
            False,
        )

    if outpass.status != OutPassStatus.APPROVED:
        return (
            "INVALID",
            f"Out-Pass {outpass.request_number} has status '{outpass.status.value}' and is not approved for exit.",
            False,
        )

    if now < auth.valid_from:
        return (
            "NOT_YET_VALID",
            f"Out-Pass authorization {auth.auth_code} is not valid until {format_authorization_datetime(auth, auth.valid_from)}.",
            False,
        )

    return ("APPROVED_VALID", "APPROVED — Exit Permitted.", True)


def _serialize_authorization(auth: GateAuthorization) -> dict:
    """Serialize a GateAuthorization and its linked OutPassRequest for gate responses."""
    outpass = auth.outpass
    return {
        "auth_code": auth.auth_code,
        "outpass_number": outpass.request_number if outpass else "N/A",
        "outpass_status": outpass.status.value if outpass else "INVALID",
        "reason_category": outpass.reason_category if outpass else "N/A",
        "reason_details": outpass.reason_details if outpass else "No associated out-pass record.",
        "valid_from": format_authorization_datetime(auth, auth.valid_from),
        "valid_until": format_authorization_datetime(auth, auth.valid_until),
        "is_used": auth.is_used,
        "expected_return": (outpass.expected_return_time or "N/A") if outpass else "N/A",
    }


@router.get("/api/lookup")
def gate_lookup(
    query: str,
    user: User = Depends(require_roles([UserRole.SECURITY, UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    """
    Look up student by Out-Pass authorization code, permanent Student QR token,
    roll number, or username. Returns student details, campus status, and authorization status.
    """
    clean_query = query.strip()
    if not clean_query:
        return JSONResponse(status_code=400, content={
            "success": False,
            "message": "Please enter or scan a Student ID or authorization QR code."
        })

    now = datetime.utcnow()
    lookup_type = "STUDENT"
    scanned_auth_code = None
    auth = None
    student = None

    # 1. Check if the scanned value is an Out-Pass Authorization QR code
    matched_auth = db.query(GateAuthorization).filter(
        func.upper(GateAuthorization.auth_code) == clean_query.upper()
    ).first()

    if matched_auth:
        student = matched_auth.student
        if not student:
            return JSONResponse(status_code=404, content={
                "success": False,
                "auth_status": "INVALID",
                "message": f"Authorization '{matched_auth.auth_code}' is not linked to a valid student record."
            })
        lookup_type = "AUTHORIZATION"
        scanned_auth_code = matched_auth.auth_code
        auth = matched_auth
    else:
        # 2. Fall back to permanent Student QR token, roll number, or username
        student = db.query(StudentProfile).join(User).filter(
            (StudentProfile.qr_token == clean_query) |
            (StudentProfile.roll_number == clean_query.upper()) |
            (User.username == clean_query.lower())
        ).first()

        if not student:
            if clean_query.upper().startswith("AUTH-"):
                return JSONResponse(status_code=404, content={
                    "success": False,
                    "auth_status": "INVALID",
                    "message": f"Invalid Out-Pass authorization code '{clean_query}'. No matching authorization record found."
                })
            return JSONResponse(status_code=404, content={
                "success": False,
                "message": f"Student not found for identifier '{clean_query}'. Please verify student ID card."
            })

        # Select relevant authorization when scanning permanent Student QR
        unused_approved_auths = db.query(GateAuthorization).join(OutPassRequest).filter(
            GateAuthorization.student_id == student.id,
            OutPassRequest.status == OutPassStatus.APPROVED,
            GateAuthorization.is_used == False
        ).order_by(
            GateAuthorization.valid_until.desc(),
            GateAuthorization.id.desc(),
        ).all()

        if unused_approved_auths:
            currently_valid = [
                candidate for candidate in unused_approved_auths
                if candidate.valid_from <= now <= candidate.valid_until
            ]
            auth = currently_valid[0] if currently_valid else unused_approved_auths[0]
        else:
            latest_outpass = db.query(OutPassRequest).filter(
                OutPassRequest.student_id == student.id
            ).order_by(OutPassRequest.created_at.desc(), OutPassRequest.id.desc()).first()
            if latest_outpass and latest_outpass.authorization:
                auth = latest_outpass.authorization

    # Find latest movement
    latest_movement = db.query(GateMovementRecord).filter(
        GateMovementRecord.student_id == student.id
    ).order_by(GateMovementRecord.timestamp.desc(), GateMovementRecord.id.desc()).first()

    auth_status = "NO_OUTPASS"
    auth_message = "No approved out-pass record on file."
    is_exit_permitted = False
    auth_details = None

    if auth:
        auth_details = _serialize_authorization(auth)
        auth_status, auth_message, is_exit_permitted = _evaluate_authorization_status(auth, now)

    return JSONResponse(content={
        "success": True,
        "lookup_type": lookup_type,
        "scanned_auth_code": scanned_auth_code,
        "student": {
            "id": student.id,
            "name": student.user.full_name,
            "roll_number": student.roll_number,
            "department": student.department.name if student.department else "N/A",
            "dept_code": student.department.code if student.department else "N/A",
            "class_name": student.college_class.name if student.college_class else "N/A",
            "year": student.year_of_study,
            "photo_url": student.photo_url or f"/static/uploads/avatars/{student.roll_number}.png",
            "current_status": student.current_campus_status.value,
            "latest_movement": {
                "type": latest_movement.movement_type.value if latest_movement else "NONE",
                "time": format_ist_datetime(latest_movement.timestamp, "%d-%b %I:%M %p") if latest_movement else "No record",
                "gate": latest_movement.gate_name if latest_movement else "N/A"
            } if latest_movement else None
        },
        "authorization": auth_details,
        "auth_status": auth_status,
        "auth_message": auth_message,
        "is_exit_permitted": is_exit_permitted
    })


def _validate_state_transition(current_status: CampusStatus, m_type: MovementType) -> Optional[str]:
    """Validate campus status transition; return error/conflict reason or None if valid."""
    if m_type == MovementType.ENTRY:
        if current_status == CampusStatus.INSIDE:
            return "Duplicate ENTRY denied: student is already recorded INSIDE campus."
        if current_status not in (CampusStatus.UNKNOWN, CampusStatus.VERIFICATION_REQUIRED):
            return f"Invalid ENTRY: student status is '{current_status.value}'; use RE_ENTRY for OUTSIDE students."
    elif m_type == MovementType.EXIT:
        if current_status != CampusStatus.INSIDE:
            return f"Invalid EXIT: student status is '{current_status.value}'; EXIT requires INSIDE status."
    elif m_type == MovementType.RE_ENTRY:
        if current_status != CampusStatus.OUTSIDE:
            return f"Invalid RE_ENTRY: student status is '{current_status.value}'; RE_ENTRY requires OUTSIDE status."
    return None


@router.post("/api/record-movement")
def record_movement(
    request: Request,
    student_id: int = Form(...),
    movement_type: str = Form(...),  # "ENTRY", "EXIT", "RE_ENTRY"
    gate_name: str = Form("Main Campus Gate"),
    identity_confirmed: bool = Form(False),
    auth_code: Optional[str] = Form(None),
    notes: Optional[str] = Form(""),
    user: User = Depends(require_roles([UserRole.SECURITY, UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    if user.role not in (UserRole.SECURITY, UserRole.ADMIN):
        return JSONResponse(status_code=403, content={"success": False, "message": "Access denied."})

    if not identity_confirmed:
        return JSONResponse(status_code=400, content={
            "success": False,
            "message": "MOVEMENT DENIED: 3-way identity verification confirmation is required."
        })

    clean_gate_name = (gate_name or "").strip()
    if not clean_gate_name or len(clean_gate_name) > 50:
        return JSONResponse(status_code=400, content={
            "success": False,
            "message": "Gate name is required and must not exceed 50 characters."
        })

    student = db.query(StudentProfile).filter(StudentProfile.id == student_id).first()
    if not student:
        return JSONResponse(status_code=404, content={"success": False, "message": "Student not found."})

    try:
        m_type = MovementType[movement_type.strip().upper()]
    except KeyError:
        return JSONResponse(status_code=400, content={
            "success": False,
            "message": f"Invalid movement type '{movement_type}'."
        })

    transition_error = _validate_state_transition(student.current_campus_status, m_type)
    if transition_error:
        return JSONResponse(status_code=400, content={
            "success": False,
            "message": transition_error
        })

    now = datetime.utcnow()
    outpass_id = None
    verified_auth_code = None

    # Verification for EXIT using the exact authorization code
    if m_type == MovementType.EXIT:
        clean_auth_code = auth_code.strip() if auth_code else ""
        if not clean_auth_code:
            return JSONResponse(status_code=400, content={
                "success": False,
                "message": "EXIT DENIED: Out-Pass authorization code is required to authorize exit."
            })

        auth = db.query(GateAuthorization).filter(
            func.upper(GateAuthorization.auth_code) == clean_auth_code.upper()
        ).first()

        if not auth:
            return JSONResponse(status_code=400, content={
                "success": False,
                "message": f"EXIT DENIED: Invalid Out-Pass authorization code '{clean_auth_code}'."
            })

        if auth.student_id != student.id:
            return JSONResponse(status_code=400, content={
                "success": False,
                "message": f"EXIT DENIED: Authorization code '{auth.auth_code}' does not belong to {student.user.full_name} ({student.roll_number})."
            })

        _, auth_message, is_exit_permitted = _evaluate_authorization_status(auth, now)
        if not is_exit_permitted:
            return JSONResponse(status_code=400, content={
                "success": False,
                "message": f"EXIT DENIED: {auth_message}"
            })

        # Mark authorization as used
        auth.is_used = True
        auth.used_at = now
        auth.used_by_security_id = user.id

        # Mark OutPass as USED
        auth.outpass.status = OutPassStatus.USED
        outpass_id = auth.outpass.id
        verified_auth_code = auth.auth_code

        # Update student campus status
        student.current_campus_status = CampusStatus.OUTSIDE

    elif m_type in [MovementType.ENTRY, MovementType.RE_ENTRY]:
        student.current_campus_status = CampusStatus.INSIDE

    # Create gate movement record
    record = GateMovementRecord(
        student_id=student.id,
        movement_type=m_type,
        timestamp=now,
        gate_name=clean_gate_name,
        related_outpass_id=outpass_id,
        security_staff_id=user.id,
        record_source=RecordSource.ONLINE,
        is_emergency=False,
        review_notes=notes.strip() if notes else None
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    student.latest_movement_id = record.id
    db.commit()

    auth_detail = f" Auth: {verified_auth_code}." if verified_auth_code else ""
    log_audit(
        db, user, f"GATE_{m_type.value}_RECORDED", "GateMovementRecord", str(record.id),
        f"{m_type.value} recorded for {student.roll_number} at {gate_name}.{auth_detail} 3-way check confirmed: {identity_confirmed}",
        request
    )

    return JSONResponse(content={
        "success": True,
        "message": f"{m_type.value} successfully recorded for {student.user.full_name} ({student.roll_number}).",
        "movement_id": record.id,
        "new_status": student.current_campus_status.value,
        "timestamp": format_ist_datetime(record.timestamp, "%d-%b-%Y %I:%M:%S %p")
    })


@router.post("/api/emergency-offline-exit")
def emergency_offline_exit(
    request: Request,
    roll_number: str = Form(...),
    emergency_reason: str = Form(...),
    supervisor_note: Optional[str] = Form(""),
    gate_name: str = Form("Main Campus Gate"),
    user: User = Depends(require_roles([UserRole.SECURITY, UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    if user.role not in (UserRole.SECURITY, UserRole.ADMIN):
        return JSONResponse(status_code=403, content={"success": False, "message": "Access denied."})

    clean_reason = (emergency_reason or "").strip()
    if not clean_reason or len(clean_reason) > 255:
        return JSONResponse(status_code=400, content={
            "success": False,
            "message": "Emergency reason is required and must not exceed 255 characters."
        })

    clean_gate_name = (gate_name or "").strip()
    if not clean_gate_name or len(clean_gate_name) > 50:
        return JSONResponse(status_code=400, content={
            "success": False,
            "message": "Gate name is required and must not exceed 50 characters."
        })

    student = db.query(StudentProfile).filter(StudentProfile.roll_number == roll_number.strip().upper()).first()
    if not student:
        return JSONResponse(status_code=404, content={"success": False, "message": f"Student with roll number '{roll_number}' not found."})

    now = datetime.utcnow()
    record = GateMovementRecord(
        student_id=student.id,
        movement_type=MovementType.EXIT,
        timestamp=now,
        gate_name=clean_gate_name,
        security_staff_id=user.id,
        record_source=RecordSource.EMERGENCY_EXIT,
        is_emergency=True,
        emergency_reason=clean_reason,
        supervisor_note=supervisor_note.strip() if supervisor_note else None
    )
    db.add(record)
    student.current_campus_status = CampusStatus.OUTSIDE
    db.commit()
    db.refresh(record)

    student.latest_movement_id = record.id
    db.commit()

    # High-priority alert to HOD and Admin
    dept = student.department
    if dept and dept.primary_hod_id:
        create_notification(
            db=db,
            user_id=dept.primary_hod_id,
            title="EMERGENCY GATE EXIT RECORDED",
            message=f"Officer {user.full_name} processed EMERGENCY EXIT for {student.user.full_name} ({student.roll_number}). Reason: {emergency_reason}",
            category="EMERGENCY",
            link_url="/hod/dashboard"
        )

    log_audit(
        db, user, "EMERGENCY_GATE_EXIT", "GateMovementRecord", str(record.id),
        f"EMERGENCY exit processed for {student.roll_number}. Reason: {emergency_reason}. Note: {supervisor_note}",
        request
    )

    return JSONResponse(content={
        "success": True,
        "message": f"EMERGENCY EXIT recorded for {student.user.full_name}. Department HOD and Admin alerted.",
        "record_id": record.id,
        "timestamp": format_ist_datetime(record.timestamp, "%d-%b-%Y %I:%M:%S %p")
    })


@router.get("/api/sync-cache")
def get_sync_cache(
    user: User = Depends(require_roles([UserRole.SECURITY, UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    """
    Provides local gate checkpoint with today's approved exit authorizations
    and student index for offline verification.
    """
    authorizations = db.query(GateAuthorization).join(OutPassRequest).filter(
        GateAuthorization.is_used == False,
        OutPassRequest.status == OutPassStatus.APPROVED
    ).all()

    auth_list = []
    for a in authorizations:
        auth_list.append({
            "auth_code": a.auth_code,
            "student_id": a.student_id,
            "roll_number": a.student.roll_number,
            "student_name": a.student.user.full_name,
            "department": a.student.department.code if a.student.department else "N/A",
            "qr_token": a.student.qr_token,
            "valid_from": _to_utc_iso(a.valid_from),
            "valid_until": _to_utc_iso(a.valid_until),
            "reason": a.outpass.reason_category
        })

    # Also all students index
    students = db.query(StudentProfile).all()
    students_list = [
        {
            "id": s.id,
            "roll_number": s.roll_number,
            "name": s.user.full_name,
            "department": s.department.code if s.department else "N/A",
            "qr_token": s.qr_token,
            "current_status": s.current_campus_status.value
        }
        for s in students
    ]

    return JSONResponse(content={
        "success": True,
        "synced_at": _to_utc_iso(datetime.utcnow()),
        "active_authorizations": auth_list,
        "student_directory": students_list
    })


@router.post("/api/sync-offline-records")
def sync_offline_records(
    payload: OfflineSyncBatchRequest,
    request: Request,
    user: User = Depends(require_roles([UserRole.SECURITY, UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    if user.role not in (UserRole.SECURITY, UserRole.ADMIN):
        return JSONResponse(status_code=403, content={"success": False, "message": "Access denied."})

    if not payload.batch_id or not payload.batch_id.strip() or len(payload.batch_id.strip()) > 50:
        return JSONResponse(status_code=400, content={
            "success": False,
            "message": "SYNC REJECTED: batch_id is required and must not exceed 50 characters."
        })

    for item in payload.records:
        if item.is_emergency:
            if not item.movement_type or item.movement_type.strip().upper() != MovementType.EXIT.value:
                return JSONResponse(status_code=400, content={
                    "success": False,
                    "message": f"SYNC REJECTED: Emergency offline record '{item.local_id}' is only permitted for EXIT."
                })
            if not item.emergency_reason or not item.emergency_reason.strip():
                return JSONResponse(status_code=400, content={
                    "success": False,
                    "message": f"SYNC REJECTED: Emergency offline record '{item.local_id}' requires an emergency reason."
                })
            if len(item.emergency_reason.strip()) > 255:
                return JSONResponse(status_code=400, content={
                    "success": False,
                    "message": f"SYNC REJECTED: Emergency reason for '{item.local_id}' must not exceed 255 characters."
                })
        elif not item.identity_confirmed:
            return JSONResponse(status_code=400, content={
                "success": False,
                "message": f"SYNC REJECTED: Record '{item.local_id}' is missing 3-way identity verification confirmation."
            })

    synced_count = 0
    duplicate_count = 0
    conflict_count = 0
    errors = []
    conflicts = []
    synced_ids = []
    flagged_ids = []
    effective_statuses = {}

    for item in payload.records:
        composite_sync_id = f"{payload.batch_id.strip()}_{item.local_id}"
        if len(composite_sync_id) > 64:
            errors.append(f"Record '{item.local_id}' exceeds maximum sync identifier length (64 characters).")
            continue

        clean_gate_name = (item.gate_name or "").strip() or "Main Campus Gate"
        if len(clean_gate_name) > 50:
            errors.append(f"Record '{item.local_id}' gate name must not exceed 50 characters.")
            continue

        existing = db.query(GateMovementRecord).filter(
            GateMovementRecord.sync_batch_id == composite_sync_id
        ).first()

        if existing:
            duplicate_count += 1
            synced_ids.append(item.local_id)
            continue

        student = db.query(StudentProfile).filter(
            (StudentProfile.id == item.student_id) | (StudentProfile.roll_number == item.roll_number.strip().upper())
        ).first()

        if not student:
            errors.append(f"Student '{item.roll_number}' not found.")
            continue

        try:
            m_type = MovementType[item.movement_type.strip().upper()]
        except (KeyError, AttributeError):
            errors.append(f"Record '{item.local_id}' has invalid movement type '{item.movement_type}'.")
            continue

        try:
            record_time = _parse_utc_naive(item.timestamp)
        except Exception:
            record_time = datetime.utcnow()

        if student.id not in effective_statuses:
            effective_statuses[student.id] = student.current_campus_status
        current_state = effective_statuses[student.id]

        outpass_id = None
        is_conflict = False
        conflict_reason = None

        if item.is_emergency:
            clean_reason = item.emergency_reason.strip()
            student.current_campus_status = CampusStatus.OUTSIDE
            effective_statuses[student.id] = CampusStatus.OUTSIDE
            state_note = (
                f" (Note: prior recorded status was {current_state.value})"
                if current_state != CampusStatus.INSIDE
                else ""
            )
            record = GateMovementRecord(
                student_id=student.id,
                movement_type=MovementType.EXIT,
                timestamp=record_time,
                gate_name=clean_gate_name,
                related_outpass_id=None,
                security_staff_id=user.id,
                record_source=RecordSource.EMERGENCY_EXIT,
                is_emergency=True,
                emergency_reason=clean_reason,
                is_flagged_for_review=True,
                review_notes=f"EMERGENCY OFFLINE EXIT: {clean_reason}{state_note}",
                sync_batch_id=composite_sync_id,
                synced_at=datetime.utcnow()
            )
            db.add(record)
            db.flush()
            student.latest_movement_id = record.id

            dept = student.department
            if dept and dept.primary_hod_id:
                create_notification(
                    db=db,
                    user_id=dept.primary_hod_id,
                    title="EMERGENCY GATE EXIT RECORDED",
                    message=(
                        f"Officer {user.full_name} synced OFFLINE EMERGENCY EXIT for "
                        f"{student.user.full_name} ({student.roll_number}). Reason: {clean_reason}"
                    ),
                    category="EMERGENCY",
                    link_url="/hod/dashboard"
                )
            log_audit(
                db, user, "EMERGENCY_GATE_EXIT", "GateMovementRecord", str(record.id),
                f"Offline EMERGENCY exit synced for {student.roll_number} ({item.local_id}). Reason: {clean_reason}",
                request
            )
            synced_count += 1
            synced_ids.append(item.local_id)
            continue

        transition_error = _validate_state_transition(current_state, m_type)
        if transition_error:
            is_conflict = True
            conflict_reason = transition_error
        elif m_type == MovementType.EXIT:
            clean_auth_code = item.auth_code.strip() if item.auth_code else ""
            if not clean_auth_code:
                is_conflict = True
                conflict_reason = "Exit movement recorded offline without an authorization code."
            else:
                auth = db.query(GateAuthorization).filter(
                    func.upper(GateAuthorization.auth_code) == clean_auth_code.upper()
                ).first()
                if not auth:
                    is_conflict = True
                    conflict_reason = f"Authorization code '{clean_auth_code}' was not found in system records."
                elif auth.student_id != student.id:
                    is_conflict = True
                    conflict_reason = (
                        f"Authorization code '{auth.auth_code}' belongs to another student and cannot authorize exit for {student.roll_number}."
                    )
                elif not auth.outpass:
                    is_conflict = True
                    conflict_reason = f"Authorization code '{auth.auth_code}' is not linked to a valid Out-Pass request."
                else:
                    outpass_id = auth.outpass_id
                    valid_from = _to_utc_naive(auth.valid_from)
                    valid_until = _to_utc_naive(auth.valid_until)

                    if auth.outpass.status == OutPassStatus.CANCELLED:
                        is_conflict = True
                        conflict_reason = f"Out-pass {auth.outpass.request_number} was CANCELLED before synchronization."
                    elif auth.outpass.status == OutPassStatus.REJECTED:
                        is_conflict = True
                        conflict_reason = f"Out-pass {auth.outpass.request_number} was REJECTED before synchronization."
                    elif auth.is_used or auth.outpass.status == OutPassStatus.USED:
                        is_conflict = True
                        used_time_str = format_ist_datetime(auth.used_at, "%Y-%m-%d %I:%M %p IST") if auth.used_at else 'prior session'
                        conflict_reason = f"Authorization '{auth.auth_code}' was ALREADY USED at {used_time_str}. Potential duplicate exit."
                    elif auth.outpass.status == OutPassStatus.EXPIRED:
                        is_conflict = True
                        conflict_reason = f"Out-pass {auth.outpass.request_number} is EXPIRED."
                    elif auth.outpass.status != OutPassStatus.APPROVED:
                        is_conflict = True
                        conflict_reason = f"Out-pass {auth.outpass.request_number} has non-approved status '{auth.outpass.status.value}'."
                    elif record_time < valid_from:
                        is_conflict = True
                        conflict_reason = (
                            f"Authorization '{auth.auth_code}' was not valid until {format_authorization_datetime(auth, auth.valid_from, '%Y-%m-%d %I:%M %p IST')} (exit recorded early)."
                        )
                    elif record_time > valid_until:
                        is_conflict = True
                        conflict_reason = f"Authorization '{auth.auth_code}' expired at {format_authorization_datetime(auth, auth.valid_until, '%Y-%m-%d %I:%M %p IST')} prior to exit."
                        auth.is_used = True
                        auth.outpass.status = OutPassStatus.EXPIRED
                    else:
                        auth.is_used = True
                        auth.used_at = record_time
                        auth.used_by_security_id = user.id
                        auth.outpass.status = OutPassStatus.USED

        # Only advance campus status when the movement passed both state and authorization checks
        if not is_conflict:
            next_status = CampusStatus.OUTSIDE if m_type == MovementType.EXIT else CampusStatus.INSIDE
            student.current_campus_status = next_status
            effective_statuses[student.id] = next_status

        record = GateMovementRecord(
            student_id=student.id,
            movement_type=m_type,
            timestamp=record_time,
            gate_name=clean_gate_name,
            related_outpass_id=outpass_id,
            security_staff_id=user.id,
            record_source=RecordSource.OFFLINE_SYNC,
            is_emergency=False,
            emergency_reason=None,
            is_flagged_for_review=is_conflict,
            review_notes=f"CONFLICT: {conflict_reason}" if is_conflict else None,
            sync_batch_id=composite_sync_id,
            synced_at=datetime.utcnow()
        )
        db.add(record)
        db.flush()
        student.latest_movement_id = record.id

        if is_conflict:
            conflict_count += 1
            flagged_ids.append(item.local_id)
            conflicts.append({
                "local_id": item.local_id,
                "roll_number": student.roll_number,
                "reason": conflict_reason
            })
            # Notify HOD about authorization conflict
            dept = student.department
            if dept and dept.primary_hod_id:
                create_notification(
                    db=db,
                    user_id=dept.primary_hod_id,
                    title="OFFLINE EXIT CONFLICT FLAGGED",
                    message=f"Offline exit for {student.user.full_name} ({student.roll_number}) flagged for review: {conflict_reason}",
                    category="OUTPASS",
                    link_url="/hod/dashboard"
                )
            log_audit(
                db, user, "OFFLINE_SYNC_CONFLICT_FLAGGED", "GateMovementRecord", str(record.id),
                f"Offline conflict for {student.roll_number} ({item.local_id}): {conflict_reason}",
                request
            )
        else:
            synced_count += 1
            synced_ids.append(item.local_id)

    db.commit()

    log_audit(
        db, user, "OFFLINE_SYNC_COMPLETED", "GateMovementRecord", payload.batch_id,
        f"Batch {payload.batch_id}: Synced {synced_count} normal, {conflict_count} flagged conflicts, {duplicate_count} duplicates skipped, {len(errors)} rejected errors.",
        request
    )

    if conflict_count > 0 or errors:
        summary_msg = (
            f"Offline synchronization complete: {synced_count} valid, {conflict_count} flagged for review, "
            f"{duplicate_count} duplicates skipped, {len(errors)} rejected."
        )
    else:
        summary_msg = f"Offline synchronization complete. {synced_count} records saved, {duplicate_count} duplicates skipped."

    return JSONResponse(content={
        "success": True,
        "message": summary_msg,
        "synced_count": synced_count,
        "conflict_count": conflict_count,
        "duplicate_count": duplicate_count,
        "errors": errors,
        "conflicts": conflicts,
        "synced_ids": synced_ids,
        "flagged_ids": flagged_ids
    })
