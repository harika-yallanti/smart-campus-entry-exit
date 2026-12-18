import io
import csv
from datetime import datetime
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Response, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    User, UserRole, GateMovementRecord, MovementType, OutPassRequest, OutPassStatus,
    AttendanceHeadcount, AuditLog, StudentProfile, Department
)
from app.auth import require_roles

router = APIRouter(prefix="/reports", tags=["Reports"])


@router.get("/movements/csv")
def export_movements_csv(
    dept_id: Optional[int] = Query(None),
    m_type: Optional[str] = Query(None),
    user: User = Depends(require_roles([UserRole.ADMIN, UserRole.HOD])),
    db: Session = Depends(get_db)
):
    query = db.query(GateMovementRecord).join(StudentProfile)
    if dept_id is not None:
        dept = db.query(Department).filter(Department.id == dept_id).first()
        if not dept:
            raise HTTPException(status_code=404, detail="Department not found.")
        if user.role == UserRole.HOD and user.id not in (dept.primary_hod_id, dept.backup_hod_id):
            raise HTTPException(status_code=403, detail="Not authorized to export movements for this department.")
        query = query.filter(StudentProfile.department_id == dept_id)
    if m_type and m_type.strip():
        try:
            parsed_m_type = MovementType[m_type.strip().upper()]
        except KeyError:
            raise HTTPException(status_code=400, detail=f"Invalid movement type '{m_type}'.")
        query = query.filter(GateMovementRecord.movement_type == parsed_m_type)

    records = query.order_by(GateMovementRecord.timestamp.desc(), GateMovementRecord.id.desc()).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Record ID", "Roll Number", "Student Name", "Department",
        "Movement Type", "Date Time (UTC)", "Gate Name", "Record Source",
        "Emergency Exit", "Emergency Reason", "Security Staff ID", "Is Corrected", "Correction Reason"
    ])

    for r in records:
        writer.writerow([
            r.id,
            r.student.roll_number,
            r.student.user.full_name,
            r.student.department.code if r.student.department else "N/A",
            r.movement_type.value,
            r.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
            r.gate_name,
            r.record_source.value,
            "YES" if r.is_emergency else "NO",
            r.emergency_reason or "",
            r.security_staff_id or "",
            "YES" if r.is_corrected else "NO",
            r.correction_reason or ""
        ])

    csv_content = output.getvalue()
    filename = f"campus_movements_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@router.get("/outpasses/csv")
def export_outpasses_csv(
    dept_id: Optional[int] = Query(None),
    status_filter: Optional[str] = Query(None),
    user: User = Depends(require_roles([UserRole.ADMIN, UserRole.HOD, UserRole.FACULTY])),
    db: Session = Depends(get_db)
):
    query = db.query(OutPassRequest).join(StudentProfile)
    if dept_id is not None:
        dept = db.query(Department).filter(Department.id == dept_id).first()
        if not dept:
            raise HTTPException(status_code=404, detail="Department not found.")
        if user.role == UserRole.HOD and user.id not in (dept.primary_hod_id, dept.backup_hod_id):
            raise HTTPException(status_code=403, detail="Not authorized to export out-passes for this department.")
        if user.role == UserRole.FACULTY and user.id not in (dept.primary_incharge_id, dept.backup_incharge_id):
            raise HTTPException(status_code=403, detail="Not authorized to export out-passes for this department.")
        query = query.filter(StudentProfile.department_id == dept_id)
    if status_filter and status_filter.strip():
        try:
            parsed_status = OutPassStatus[status_filter.strip().upper()]
        except KeyError:
            raise HTTPException(status_code=400, detail=f"Invalid out-pass status '{status_filter}'.")
        query = query.filter(OutPassRequest.status == parsed_status)

    records = query.order_by(OutPassRequest.created_at.desc(), OutPassRequest.id.desc()).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Request Number", "Roll Number", "Student Name", "Department",
        "Request Type", "Reason Category", "Exit Date", "Exit Time",
        "Expected Return", "Status", "Parent Contacted", "Parent Outcome",
        "Incharge Recommendation", "HOD Decision", "Created At"
    ])

    for r in records:
        writer.writerow([
            r.request_number,
            r.student.roll_number,
            r.student.user.full_name,
            r.student.department.code if r.student.department else "N/A",
            r.request_type,
            r.reason_category,
            r.exit_date,
            r.exit_time,
            r.expected_return_time or "",
            r.status.value,
            "YES" if r.parent_contacted else "NO",
            r.parent_verification_outcome or "",
            r.incharge_recommendation or "",
            r.hod_decision or "",
            r.created_at.strftime("%Y-%m-%d %H:%M:%S")
        ])

    csv_content = output.getvalue()
    filename = f"outpass_requests_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@router.get("/headcount/csv")
def export_headcount_csv(
    user: User = Depends(require_roles([UserRole.ADMIN, UserRole.HOD, UserRole.FACULTY])),
    db: Session = Depends(get_db)
):
    records = db.query(AttendanceHeadcount).order_by(AttendanceHeadcount.created_at.desc(), AttendanceHeadcount.id.desc()).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Record ID", "Faculty Name", "Department", "Class",
        "Date", "Period", "Expected Count", "Actual Count",
        "Discrepancy", "Students Outside with Pass", "Flagged For Verification", "Notes"
    ])

    for r in records:
        writer.writerow([
            r.id,
            r.faculty.full_name if r.faculty else "N/A",
            r.department.code if r.department else "N/A",
            r.college_class.name if r.college_class else "N/A",
            r.record_date,
            r.period_time,
            r.expected_count,
            r.actual_count,
            r.discrepancy,
            r.outside_with_outpass_count,
            "YES" if r.flagged_for_verification else "NO",
            r.notes or ""
        ])

    csv_content = output.getvalue()
    filename = f"headcount_audit_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@router.get("/audit/csv")
def export_audit_csv(
    user: User = Depends(require_roles([UserRole.ADMIN])),
    db: Session = Depends(get_db)
):
    records = db.query(AuditLog).order_by(AuditLog.timestamp.desc(), AuditLog.id.desc()).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Log ID", "Timestamp (UTC)", "Username", "Role",
        "Action", "Target Entity", "Target ID", "Details", "IP Address"
    ])

    for r in records:
        writer.writerow([
            r.id,
            r.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
            r.username or "SYSTEM",
            r.role or "",
            r.action,
            r.target_entity or "",
            r.target_id or "",
            r.details or "",
            r.ip_address or ""
        ])

    csv_content = output.getvalue()
    filename = f"system_audit_log_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )
