from typing import Optional, List
from pydantic import BaseModel, EmailStr


class LoginRequest(BaseModel):
    username_or_email: str
    password: str
    remember_me: bool = False


class OutPassCreateRequest(BaseModel):
    reason_category: str
    reason_details: str
    exit_date: str  # YYYY-MM-DD
    exit_time: str  # HH:MM
    expected_return_time: Optional[str] = None
    is_emergency: bool = False
    parent_contact_required: bool = False


class InChargeReviewRequest(BaseModel):
    recommendation: str  # "RECOMMENDED" or "REJECTED"
    remarks: Optional[str] = None
    parent_contacted: bool = False
    parent_outcome: Optional[str] = None  # "VERIFIED", "REJECTED_BY_PARENT", "UNREACHABLE"
    parent_notes: Optional[str] = None


class HODDecisionRequest(BaseModel):
    decision: str  # "APPROVED" or "REJECTED"
    remarks: Optional[str] = None
    is_backup_approver: bool = False


class GateScanRequest(BaseModel):
    qr_token_or_roll: str


class GateMovementRecordRequest(BaseModel):
    student_id: int
    movement_type: str  # "ENTRY", "EXIT", "RE_ENTRY"
    gate_name: str = "Main Campus Gate"
    outpass_id: Optional[int] = None
    identity_verified_manually: bool = True
    notes: Optional[str] = None


class EmergencyExitRequest(BaseModel):
    roll_number: str
    emergency_reason: str
    supervisor_note: Optional[str] = None
    gate_name: str = "Main Campus Gate"


class OfflineSyncItem(BaseModel):
    local_id: str
    student_id: int
    roll_number: str
    movement_type: str
    auth_code: Optional[str] = None
    timestamp: str
    gate_name: str = "Main Campus Gate"
    identity_confirmed: bool = False
    is_emergency: bool = False
    emergency_reason: Optional[str] = None


class OfflineSyncBatchRequest(BaseModel):
    batch_id: str
    records: List[OfflineSyncItem]


class HeadcountEntryRequest(BaseModel):
    department_id: int
    class_id: int
    record_date: str
    period_time: str
    expected_count: int
    actual_count: int
    notes: Optional[str] = None


class AdminMovementCorrectionRequest(BaseModel):
    student_id: int
    movement_type: str  # "ENTRY" or "EXIT"
    target_status: str  # "INSIDE" or "OUTSIDE"
    reason: str
    effective_datetime: Optional[str] = None


class ClosingTimeConfigRequest(BaseModel):
    closing_time: str  # HH:MM e.g. "16:30"
    reminder_minutes_before: int = 30


class ApproverAssignmentRequest(BaseModel):
    department_id: int
    primary_incharge_id: Optional[int] = None
    backup_incharge_id: Optional[int] = None
    primary_hod_id: Optional[int] = None
    backup_hod_id: Optional[int] = None
