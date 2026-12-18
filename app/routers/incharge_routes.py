from datetime import datetime
from typing import Optional
from fastapi import APIRouter, Depends, Request, Form, HTTPException, status
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from pathlib import Path
import app.config as config
from app.storage_service import (
    DocumentNotFoundError,
    DocumentStorageError,
    build_inline_content_disposition,
    get_document_media_type,
    open_r2_document_stream,
    resolve_local_document_path,
)

from app.database import get_db
from app.models import (
    User, UserRole, Department, CollegeClass, StudentProfile, OutPassRequest,
    OutPassStatus, AttendanceHeadcount, GateMovementRecord, CampusStatus, Notification
)
from app.auth import require_roles, log_audit, create_notification
from app.templates_env import templates

router = APIRouter(prefix="/incharge", tags=["Faculty/Incharge"])


@router.get("/dashboard", response_class=HTMLResponse)
def incharge_dashboard(
    request: Request,
    user: User = Depends(require_roles([UserRole.FACULTY, UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    # Find departments where this user is primary or backup in-charge
    departments = db.query(Department).filter(
        (Department.primary_incharge_id == user.id) | (Department.backup_incharge_id == user.id)
    ).all()
    dept_ids = [d.id for d in departments]

    if not dept_ids and user.role == UserRole.ADMIN:
        departments = db.query(Department).all()
        dept_ids = [d.id for d in departments]

    # Classes in these departments
    classes = db.query(CollegeClass).filter(CollegeClass.department_id.in_(dept_ids)).all() if dept_ids else []

    # Out-passes for students in these departments
    all_requests = db.query(OutPassRequest).join(StudentProfile).filter(
        StudentProfile.department_id.in_(dept_ids)
    ).order_by(OutPassRequest.created_at.desc(), OutPassRequest.id.desc()).all() if dept_ids else []

    # Priority emergency requests
    emergency_requests = [r for r in all_requests if r.request_type == "EMERGENCY" and r.status in [OutPassStatus.PENDING, OutPassStatus.RECOMMENDED]]

    # Normal pending review
    pending_requests = [r for r in all_requests if r.request_type == "NORMAL" and r.status == OutPassStatus.PENDING]

    # Reviewed / historical
    reviewed_requests = [r for r in all_requests if r.status in [OutPassStatus.RECOMMENDED, OutPassStatus.APPROVED, OutPassStatus.REJECTED, OutPassStatus.USED]]

    # Headcount entries
    headcounts = db.query(AttendanceHeadcount).filter(
        AttendanceHeadcount.department_id.in_(dept_ids)
    ).order_by(AttendanceHeadcount.created_at.desc(), AttendanceHeadcount.id.desc()).limit(15).all() if dept_ids else []

    # Recent student movements for this department
    movements = db.query(GateMovementRecord).join(StudentProfile).filter(
        StudentProfile.department_id.in_(dept_ids)
    ).order_by(GateMovementRecord.timestamp.desc(), GateMovementRecord.id.desc()).limit(20).all() if dept_ids else []

    return templates.TemplateResponse("incharge_dashboard.html", {
        "request": request,
        "user": user,
        "departments": departments,
        "classes": classes,
        "emergency_requests": emergency_requests,
        "pending_requests": pending_requests,
        "reviewed_requests": reviewed_requests,
        "headcounts": headcounts,
        "movements": movements,
    })


@router.get("/outpass/{outpass_id}/document")
def view_outpass_document(
    outpass_id: int,
    user: User = Depends(
        require_roles([UserRole.FACULTY, UserRole.ADMIN])
    ),
    db: Session = Depends(get_db),
):
    outpass = db.query(OutPassRequest).filter(
        OutPassRequest.id == outpass_id
    ).first()

    if not outpass:
        raise HTTPException(
            status_code=404,
            detail="Out-pass request not found.",
        )

    student = outpass.student

    if not student or not student.department_id:
        raise HTTPException(
            status_code=404,
            detail="Student department information not found.",
        )

    departments = db.query(Department).filter(
        (Department.primary_incharge_id == user.id)
        | (Department.backup_incharge_id == user.id)
    ).all()

    allowed_dept_ids = [department.id for department in departments]

    if user.role == UserRole.ADMIN:
        department_allowed = True
    else:
        department_allowed = (
            student.department_id in allowed_dept_ids
        )

    if not department_allowed:
        raise HTTPException(
            status_code=403,
            detail="You are not authorized to view this document.",
        )

    stored_name = outpass.supporting_doc_path

    if not stored_name:
        raise HTTPException(
            status_code=404,
            detail="No supporting document is attached.",
        )

    if Path(stored_name).name != stored_name or "/" in stored_name or "\\" in stored_name:
        raise HTTPException(
            status_code=404,
            detail="Document not found.",
        )

    display_name = (
        Path(outpass.supporting_doc_name).name
        if outpass.supporting_doc_name
        else stored_name
    )
    media_type = get_document_media_type(stored_name)

    if config.DOCUMENT_STORAGE_BACKEND == "local":
        file_path = resolve_local_document_path(stored_name)
        if not file_path:
            raise HTTPException(
                status_code=404,
                detail="Supporting document not found.",
            )
        if not media_type:
            raise HTTPException(
                status_code=400,
                detail="Unsupported document format.",
            )
        return FileResponse(
            path=str(file_path),
            media_type=media_type,
            headers={
                "Content-Disposition": build_inline_content_disposition(display_name),
                "X-Content-Type-Options": "nosniff",
            },
        )

    if not media_type:
        raise HTTPException(
            status_code=400,
            detail="Unsupported document format.",
        )

    try:
        chunk_iter, content_length = open_r2_document_stream(stored_name)
    except DocumentNotFoundError:
        legacy_file = resolve_local_document_path(stored_name)
        if not legacy_file:
            raise HTTPException(
                status_code=404,
                detail="Supporting document not found.",
            )
        return FileResponse(
            path=str(legacy_file),
            media_type=media_type,
            headers={
                "Content-Disposition": build_inline_content_disposition(display_name),
                "X-Content-Type-Options": "nosniff",
            },
        )
    except DocumentStorageError:
        raise HTTPException(
            status_code=500,
            detail="Unable to retrieve supporting document.",
        )

    headers = {
        "Content-Disposition": build_inline_content_disposition(display_name),
        "X-Content-Type-Options": "nosniff",
    }
    if content_length is not None:
        headers["Content-Length"] = str(content_length)

    return StreamingResponse(
        chunk_iter,
        media_type=media_type,
        headers=headers,
    )


def _is_incharge_for_department(db: Session, user: User, department_id: Optional[int]) -> bool:
    if user.role == UserRole.ADMIN:
        return True
    if not department_id:
        return False
    dept = db.query(Department).filter(Department.id == department_id).first()
    if not dept:
        return False
    return user.id in (dept.primary_incharge_id, dept.backup_incharge_id)


@router.post("/api/review/{outpass_id}")
def review_outpass(
    outpass_id: int,
    request: Request,
    recommendation: str = Form(...),  # "RECOMMEND" or "REJECT"
    remarks: str = Form(""),
    user: User = Depends(require_roles([UserRole.FACULTY, UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    outpass = db.query(OutPassRequest).filter(OutPassRequest.id == outpass_id).first()
    if not outpass:
        return JSONResponse(status_code=404, content={"success": False, "message": "Out-pass request not found."})

    if not outpass.student or not _is_incharge_for_department(db, user, outpass.student.department_id):
        return JSONResponse(status_code=403, content={"success": False, "message": "You are not authorized to review this out-pass request."})

    clean_rec = recommendation.strip().upper()
    if clean_rec not in ("RECOMMEND", "REJECT"):
        return JSONResponse(status_code=400, content={"success": False, "message": "Invalid recommendation. Use RECOMMEND or REJECT."})

    now = datetime.utcnow()
    outpass.incharge_id = user.id
    outpass.incharge_acted_at = now
    outpass.incharge_remarks = remarks.strip()

    dept = outpass.student.department

    if clean_rec == "RECOMMEND":
        outpass.incharge_recommendation = "RECOMMENDED"
        outpass.status = OutPassStatus.RECOMMENDED

        # Notify student
        create_notification(
            db=db,
            user_id=outpass.student.user_id,
            title="Out-Pass Recommended by In-Charge",
            message=f"Your out-pass {outpass.request_number} was recommended by {user.full_name} and forwarded to HOD for final sanction.",
            category="OUTPASS",
            link_url="/student/dashboard"
        )
        # Notify HOD
        if dept and dept.primary_hod_id:
            create_notification(
                db=db,
                user_id=dept.primary_hod_id,
                title="Out-Pass Recommended - Sanction Needed",
                message=f"Request {outpass.request_number} for {outpass.student.user.full_name} recommended by In-charge. Awaiting your decision.",
                category="OUTPASS",
                link_url="/hod/dashboard"
            )
        msg = f"Request {outpass.request_number} recommended and forwarded to HOD."
    else:
        outpass.incharge_recommendation = "REJECTED"
        outpass.status = OutPassStatus.REJECTED
        create_notification(
            db=db,
            user_id=outpass.student.user_id,
            title="Out-Pass Request Declined by In-Charge",
            message=f"Your out-pass {outpass.request_number} was declined by In-charge {user.full_name}. Reason: {remarks}",
            category="OUTPASS",
            link_url="/student/dashboard"
        )
        msg = f"Request {outpass.request_number} rejected."

    db.commit()
    log_audit(db, user, f"OUTPASS_{clean_rec}", "OutPassRequest", str(outpass.id), f"In-charge {clean_rec} for {outpass.request_number}. Remarks: {remarks}", request)

    return JSONResponse(content={"success": True, "message": msg})


@router.post("/api/parent-verify/{outpass_id}")
def parent_verify(
    outpass_id: int,
    request: Request,
    outcome: str = Form(...),  # "VERIFIED", "REJECTED_BY_PARENT", "UNREACHABLE"
    notes: str = Form(""),
    user: User = Depends(require_roles([UserRole.FACULTY, UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    outpass = db.query(OutPassRequest).filter(OutPassRequest.id == outpass_id).first()
    if not outpass:
        return JSONResponse(status_code=404, content={"success": False, "message": "Out-pass request not found."})

    if not outpass.student or not _is_incharge_for_department(db, user, outpass.student.department_id):
        return JSONResponse(status_code=403, content={"success": False, "message": "You are not authorized to verify this out-pass request."})

    clean_outcome = outcome.strip().upper()
    if clean_outcome not in ("VERIFIED", "REJECTED_BY_PARENT", "UNREACHABLE"):
        return JSONResponse(status_code=400, content={"success": False, "message": "Invalid parent verification outcome."})

    outpass.parent_contacted = True
    outpass.parent_verification_outcome = clean_outcome
    outpass.parent_verification_notes = notes.strip()
    outpass.parent_verified_by_id = user.id
    outpass.parent_verified_at = datetime.utcnow()

    db.commit()
    log_audit(db, user, "PARENT_VERIFIED", "OutPassRequest", str(outpass.id), f"Parent verification outcome: {clean_outcome} by {user.full_name}. Notes: {notes}", request)

    return JSONResponse(content={
        "success": True,
        "message": f"Parent verification record saved: {clean_outcome}.",
        "outcome": clean_outcome,
        "timestamp": outpass.parent_verified_at.strftime("%d-%b-%Y %I:%M %p")
    })


@router.post("/api/headcount")
def submit_headcount(
    request: Request,
    department_id: int = Form(...),
    class_id: int = Form(...),
    record_date: str = Form(...),
    period_time: str = Form(...),
    expected_count: int = Form(...),
    actual_count: int = Form(...),
    notes: Optional[str] = Form(""),
    user: User = Depends(require_roles([UserRole.FACULTY, UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    dept = db.query(Department).filter(Department.id == department_id).first()
    if not dept:
        return JSONResponse(status_code=404, content={"success": False, "message": "Department not found."})

    if user.role != UserRole.ADMIN and user.id not in (dept.primary_incharge_id, dept.backup_incharge_id):
        return JSONResponse(status_code=403, content={"success": False, "message": "You are not authorized to record headcount for this department."})

    college_class = db.query(CollegeClass).filter(CollegeClass.id == class_id).first()
    if not college_class:
        return JSONResponse(status_code=404, content={"success": False, "message": "Class not found."})

    if college_class.department_id != dept.id:
        return JSONResponse(status_code=400, content={"success": False, "message": "Selected class does not belong to the specified department."})

    clean_record_date = record_date.strip()
    clean_period_time = period_time.strip()
    if not clean_record_date or len(clean_record_date) > 10:
        return JSONResponse(status_code=400, content={"success": False, "message": "Record date is required and must not exceed 10 characters."})
    if not clean_period_time or len(clean_period_time) > 30:
        return JSONResponse(status_code=400, content={"success": False, "message": "Period time is required and must not exceed 30 characters."})

    discrepancy = actual_count - expected_count

    # Calculate how many students from this class are currently recorded OUTSIDE with an approved out-pass
    outside_with_pass = db.query(StudentProfile).filter(
        StudentProfile.class_id == class_id,
        StudentProfile.current_campus_status == CampusStatus.OUTSIDE
    ).count()

    is_flagged = (discrepancy != 0)

    headcount = AttendanceHeadcount(
        faculty_id=user.id,
        department_id=department_id,
        class_id=class_id,
        record_date=clean_record_date,
        period_time=clean_period_time,
        expected_count=expected_count,
        actual_count=actual_count,
        discrepancy=discrepancy,
        outside_with_outpass_count=outside_with_pass,
        notes=notes.strip() if notes else None,
        flagged_for_verification=is_flagged
    )
    db.add(headcount)
    db.commit()
    db.refresh(headcount)

    log_audit(db, user, "HEADCOUNT_RECORDED", "AttendanceHeadcount", str(headcount.id), f"Class ID: {class_id}, Exp: {expected_count}, Act: {actual_count}, Disc: {discrepancy}", request)

    warning_msg = None
    if is_flagged:
        warning_msg = (
            f"Headcount discrepancy of {abs(discrepancy)} student(s) detected! "
            f"({outside_with_pass} student(s) in this class currently have recorded Gate Exit). "
            f"Notice: Headcount discrepancies require manual verification. "
            f"Gate scanning alone detects physical campus exits, not internal classroom absences."
        )

    return JSONResponse(content={
        "success": True,
        "message": "Headcount record saved successfully.",
        "discrepancy": discrepancy,
        "outside_with_pass": outside_with_pass,
        "warning": warning_msg
    })
