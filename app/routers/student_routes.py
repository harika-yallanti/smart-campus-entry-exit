import os
import uuid
from datetime import datetime, timedelta
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    Request,
    Form,
    File,
    UploadFile,
    HTTPException,
    status,
)
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    User,
    UserRole,
    StudentProfile,
    OutPassRequest,
    OutPassStatus,
    GateAuthorization,
    GateMovementRecord,
    CampusStatus,
    Notification,
    CollegeConfig,
)
from app.auth import require_roles, log_audit, create_notification
from app.qr_service import generate_qr_code_base64
from app.config import COLLEGE_NAME
from app.storage_service import (
    delete_supporting_document_best_effort,
    get_document_media_type,
    save_supporting_document,
)
from app.templates_env import templates
from app.timezone_utils import campus_now_ist, parse_ist_outpass_datetime


router = APIRouter(prefix="/student", tags=["Student"])

MAX_DOCUMENT_SIZE = 5 * 1024 * 1024


def check_closing_reminder(
    db: Session,
    student_profile: StudentProfile
) -> bool:
    if student_profile.current_campus_status != CampusStatus.INSIDE:
        return False

    config_time = db.query(CollegeConfig).filter(
        CollegeConfig.config_key == "COLLEGE_CLOSING_TIME"
    ).first()

    closing_str = config_time.config_value if config_time else "16:30"

    config_rem = db.query(CollegeConfig).filter(
        CollegeConfig.config_key == "CLOSING_REMINDER_MINUTES"
    ).first()

    rem_mins = int(config_rem.config_value) if config_rem else 30

    try:
        now = campus_now_ist()
        closing_h, closing_m = map(int, closing_str.split(":"))

        closing_dt = now.replace(
            hour=closing_h,
            minute=closing_m,
            second=0,
            microsecond=0,
        )

        reminder_start_dt = closing_dt - timedelta(minutes=rem_mins)

        if reminder_start_dt <= now <= (
            closing_dt + timedelta(minutes=45)
        ):
            return True

    except (ValueError, TypeError):
        pass

    return False


@router.get("/dashboard", response_class=HTMLResponse)
def student_dashboard(
    request: Request,
    user: User = Depends(require_roles([UserRole.STUDENT])),
    db: Session = Depends(get_db),
):
    profile = db.query(StudentProfile).filter(
        StudentProfile.user_id == user.id
    ).first()

    if not profile:
        raise HTTPException(
            status_code=404,
            detail="Student profile not found.",
        )

    qr_b64 = generate_qr_code_base64(profile.qr_token)

    now_utc = datetime.utcnow()
    active_candidates = db.query(GateAuthorization).join(
        OutPassRequest
    ).filter(
        GateAuthorization.student_id == profile.id,
        GateAuthorization.is_used == False,
        GateAuthorization.valid_until >= now_utc,
        OutPassRequest.status == OutPassStatus.APPROVED,
    ).order_by(
        GateAuthorization.valid_until.desc(),
        GateAuthorization.id.desc(),
    ).all()

    currently_valid_auths = [
        candidate for candidate in active_candidates
        if candidate.valid_from <= now_utc <= candidate.valid_until
    ]
    if currently_valid_auths:
        active_auth = currently_valid_auths[0]
    elif active_candidates:
        active_auth = min(
            active_candidates,
            key=lambda candidate: (candidate.valid_from, -candidate.id),
        )
    else:
        active_auth = None

    auth_qr_b64 = (
        generate_qr_code_base64(active_auth.auth_code)
        if active_auth else None
    )

    all_passes = db.query(OutPassRequest).filter(
        OutPassRequest.student_id == profile.id
    ).order_by(
        OutPassRequest.created_at.desc(),
        OutPassRequest.id.desc(),
    ).all()

    latest_pass = all_passes[0] if all_passes else None

    pending_passes = [
        p for p in all_passes
        if p.status in [
            OutPassStatus.PENDING,
            OutPassStatus.RECOMMENDED,
            OutPassStatus.FORWARDED_TO_HOD,
        ]
    ]

    history_passes = [
        p for p in all_passes
        if p.status in [
            OutPassStatus.APPROVED,
            OutPassStatus.REJECTED,
            OutPassStatus.USED,
            OutPassStatus.CANCELLED,
            OutPassStatus.EXPIRED,
        ]
    ]

    movements = db.query(GateMovementRecord).filter(
        GateMovementRecord.student_id == profile.id
    ).order_by(
        GateMovementRecord.timestamp.desc(),
        GateMovementRecord.id.desc(),
    ).limit(20).all()

    notifications = db.query(Notification).filter(
        Notification.user_id == user.id
    ).order_by(
        Notification.created_at.desc(),
        Notification.id.desc(),
    ).limit(15).all()

    closing_reminder = check_closing_reminder(db, profile)

    closing_time_cfg = db.query(CollegeConfig).filter(
        CollegeConfig.config_key == "COLLEGE_CLOSING_TIME"
    ).first()

    closing_time_str = (
        closing_time_cfg.config_value
        if closing_time_cfg
        else "16:30"
    )

    return templates.TemplateResponse(
        "student_dashboard.html",
        {
            "request": request,
            "user": user,
            "profile": profile,
            "college_name": COLLEGE_NAME,
            "qr_b64": qr_b64,
            "active_auth": active_auth,
            "auth_qr_b64": auth_qr_b64,
            "latest_pass": latest_pass,
            "pending_passes": pending_passes,
            "history_passes": history_passes,
            "movements": movements,
            "notifications": notifications,
            "closing_reminder": closing_reminder,
            "closing_time": closing_time_str,
        },
    )


@router.post("/api/outpass")
async def create_outpass(
    request: Request,
    reason_category: str = Form(...),
    reason_details: str = Form(...),
    exit_date: str = Form(...),
    exit_time: str = Form(...),
    expected_return_time: Optional[str] = Form(None),
    parent_contact_required: bool = Form(False),
    document: Optional[UploadFile] = File(None),
    user: User = Depends(require_roles([UserRole.STUDENT])),
    db: Session = Depends(get_db),
):
    profile = db.query(StudentProfile).filter(
        StudentProfile.user_id == user.id
    ).first()

    if not profile:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": "Student profile missing.",
            },
        )

    clean_reason_category = reason_category.strip()
    clean_reason_details = reason_details.strip()
    if not clean_reason_category or len(clean_reason_category) > 50:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": "Reason category is required and must not exceed 50 characters.",
            },
        )
    if not clean_reason_details:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": "Detailed explanation is required.",
            },
        )

    clean_exit_date = exit_date.strip()
    clean_exit_time = exit_time.strip()
    clean_return_time = expected_return_time.strip() if expected_return_time else ""

    try:
        exit_dt_ist = parse_ist_outpass_datetime(clean_exit_date, clean_exit_time)
    except ValueError:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": "Invalid exit date or time. Expected YYYY-MM-DD and HH:MM (IST).",
            },
        )

    return_dt_ist = None
    if clean_return_time:
        try:
            return_dt_ist = parse_ist_outpass_datetime(clean_exit_date, clean_return_time)
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "Invalid expected return time. Expected HH:MM (IST).",
                },
            )
        if return_dt_ist <= exit_dt_ist:
            exit_label = exit_dt_ist.strftime("%I:%M %p")
            return_label = return_dt_ist.strftime("%I:%M %p")
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": (
                        f"Expected return time must be later than exit time "
                        f"(Exit: {exit_label}, Return: {return_label} IST)."
                    ),
                },
            )

    normalized_exit_date = exit_dt_ist.strftime("%Y-%m-%d")
    normalized_exit_time = exit_dt_ist.strftime("%H:%M")
    normalized_return_time = return_dt_ist.strftime("%H:%M") if return_dt_ist else None

    doc_path = None
    doc_name = None
    uploaded_doc_key = None

    if document and document.filename:
        raw_doc_name = os.path.basename(document.filename).strip()
        if not raw_doc_name or len(raw_doc_name) > 255:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "Supporting document filename must be between 1 and 255 characters.",
                },
            )
        allowed_exts = {".pdf", ".jpg", ".jpeg", ".png"}
        ext = os.path.splitext(document.filename)[1].lower()

        if ext not in allowed_exts:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": (
                        "Only PDF, JPG, JPEG and PNG files are permitted."
                    ),
                },
            )

        file_content = await document.read(MAX_DOCUMENT_SIZE + 1)

        if not file_content:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "Uploaded file is empty.",
                },
            )

        if len(file_content) > MAX_DOCUMENT_SIZE:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "File size must not exceed 5 MB.",
                },
            )

        valid_signatures = {
            ".pdf": file_content.startswith(b"%PDF-"),
            ".jpg": file_content.startswith(b"\xff\xd8\xff"),
            ".jpeg": file_content.startswith(b"\xff\xd8\xff"),
            ".png": file_content.startswith(b"\x89PNG\r\n\x1a\n"),
        }

        if not valid_signatures.get(ext, False):
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": (
                        "The file content does not match its extension."
                    ),
                },
            )

        safe_filename = f"{uuid.uuid4().hex}{ext}"
        media_type = get_document_media_type(safe_filename) or "application/octet-stream"

        try:
            save_supporting_document(safe_filename, file_content, media_type)
        except Exception:
            raise HTTPException(
                status_code=500,
                detail="Unable to save the supporting document.",
            )

        uploaded_doc_key = safe_filename
        doc_path = safe_filename
        doc_name = raw_doc_name

    req_count = db.query(OutPassRequest).count() + 1
    req_number = f"OP-{datetime.utcnow().year}-{req_count:04d}"

    outpass = OutPassRequest(
        request_number=req_number,
        student_id=profile.id,
        request_type="NORMAL",
        reason_category=clean_reason_category,
        reason_details=clean_reason_details,
        exit_date=normalized_exit_date,
        exit_time=normalized_exit_time,
        expected_return_time=normalized_return_time,
        supporting_doc_path=doc_path,
        supporting_doc_name=doc_name,
        status=OutPassStatus.PENDING,
        parent_contact_required=parent_contact_required,
    )

    db.add(outpass)
    try:
        db.commit()
    except Exception:
        db.rollback()
        if uploaded_doc_key:
            delete_supporting_document_best_effort(uploaded_doc_key)
        raise
    db.refresh(outpass)

    dept = profile.department

    if dept and dept.primary_incharge_id:
        create_notification(
            db=db,
            user_id=dept.primary_incharge_id,
            title="New Out-Pass Request",
            message=(
                f"Student {user.full_name} ({profile.roll_number}) "
                f"submitted out-pass {req_number} for "
                f"{normalized_exit_date} {normalized_exit_time}."
            ),
            category="OUTPASS",
            link_url="/incharge/dashboard",
        )

    log_audit(
        db,
        user,
        "OUTPASS_CREATED",
        "OutPassRequest",
        str(outpass.id),
        f"Created {req_number} ({reason_category})",
        request,
    )

    return JSONResponse(
        content={
            "success": True,
            "message": (
                f"Out-Pass request {req_number} submitted successfully! "
                "Awaiting In-charge review."
            ),
            "request_number": req_number,
        }
    )


@router.post("/api/emergency-outpass")
async def create_emergency_outpass(
    request: Request,
    reason_details: str = Form(...),
    user: User = Depends(require_roles([UserRole.STUDENT])),
    db: Session = Depends(get_db),
):
    profile = db.query(StudentProfile).filter(
        StudentProfile.user_id == user.id
    ).first()

    if not profile:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": "Student profile missing.",
            },
        )

    clean_details = reason_details.strip()
    if not clean_details:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": "Emergency reason details are required.",
            },
        )

    now = campus_now_ist()

    req_count = db.query(OutPassRequest).count() + 1
    req_number = f"EMG-{now.year}-{req_count:04d}"

    outpass = OutPassRequest(
        request_number=req_number,
        student_id=profile.id,
        request_type="EMERGENCY",
        reason_category="Emergency Medical / Urgent Situation",
        reason_details=clean_details,
        exit_date=now.strftime("%Y-%m-%d"),
        exit_time=now.strftime("%H:%M"),
        expected_return_time=None,
        status=OutPassStatus.PENDING,
        parent_contact_required=False,
    )

    db.add(outpass)
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(outpass)

    dept = profile.department

    if dept:
        if dept.primary_incharge_id:
            create_notification(
                db=db,
                user_id=dept.primary_incharge_id,
                title="URGENT: Emergency Out-Pass Request",
                message=(
                    f"Student {user.full_name} ({profile.roll_number}) "
                    f"submitted an EMERGENCY out-pass {req_number}."
                ),
                category="EMERGENCY",
                link_url="/incharge/dashboard",
            )

        if dept.primary_hod_id:
            create_notification(
                db=db,
                user_id=dept.primary_hod_id,
                title="URGENT: Emergency Out-Pass Alert",
                message=(
                    f"EMERGENCY out-pass {req_number} by "
                    f"{user.full_name} ({profile.roll_number}). "
                    "Fast-track action required."
                ),
                category="EMERGENCY",
                link_url="/hod/dashboard",
            )

    log_audit(
        db,
        user,
        "EMERGENCY_OUTPASS_CREATED",
        "OutPassRequest",
        str(outpass.id),
        f"Urgent emergency outpass {req_number}: {reason_details}",
        request,
    )

    return JSONResponse(
        content={
            "success": True,
            "message": (
                f"EMERGENCY Request {req_number} submitted! "
                "Assigned In-charge and HOD have been alerted immediately."
            ),
            "request_number": req_number,
        }
    )


@router.post("/api/cancel-outpass/{outpass_id}")
def cancel_outpass(
    outpass_id: int,
    request: Request,
    user: User = Depends(require_roles([UserRole.STUDENT])),
    db: Session = Depends(get_db),
):
    profile = db.query(StudentProfile).filter(
        StudentProfile.user_id == user.id
    ).first()

    if not profile:
        return JSONResponse(
            status_code=404,
            content={
                "success": False,
                "message": "Student profile not found.",
            },
        )

    outpass = db.query(OutPassRequest).filter(
        OutPassRequest.id == outpass_id,
        OutPassRequest.student_id == profile.id,
    ).first()

    if not outpass:
        return JSONResponse(
            status_code=404,
            content={
                "success": False,
                "message": "Request not found.",
            },
        )

    if outpass.status in [
        OutPassStatus.USED,
        OutPassStatus.CANCELLED,
    ]:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": (
                    f"Cannot cancel pass with status "
                    f"{outpass.status.value}."
                ),
            },
        )

    outpass.status = OutPassStatus.CANCELLED
    db.commit()

    log_audit(
        db,
        user,
        "OUTPASS_CANCELLED",
        "OutPassRequest",
        str(outpass.id),
        f"Student cancelled out-pass {outpass.request_number}",
        request,
    )

    return JSONResponse(
        content={
            "success": True,
            "message": "Out-pass request cancelled successfully.",
        }
    )
