import enum
from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Text, Boolean, DateTime, ForeignKey, Enum as SQLEnum
)
from sqlalchemy.orm import relationship
from app.database import Base


class UserRole(str, enum.Enum):
    STUDENT = "STUDENT"
    FACULTY = "FACULTY"
    HOD = "HOD"
    SECURITY = "SECURITY"
    ADMIN = "ADMIN"


class CampusStatus(str, enum.Enum):
    INSIDE = "INSIDE"
    OUTSIDE = "OUTSIDE"
    UNKNOWN = "UNKNOWN"
    VERIFICATION_REQUIRED = "VERIFICATION_REQUIRED"


class OutPassStatus(str, enum.Enum):
    PENDING = "PENDING"
    RECOMMENDED = "RECOMMENDED"
    FORWARDED_TO_HOD = "FORWARDED_TO_HOD"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    USED = "USED"


class MovementType(str, enum.Enum):
    ENTRY = "ENTRY"
    EXIT = "EXIT"
    RE_ENTRY = "RE_ENTRY"


class RecordSource(str, enum.Enum):
    ONLINE = "ONLINE"
    OFFLINE_SYNC = "OFFLINE_SYNC"
    MANUAL_CORRECTION = "MANUAL_CORRECTION"
    EMERGENCY_EXIT = "EMERGENCY_EXIT"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, index=True, nullable=False)
    email = Column(String(100), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(100), nullable=False)
    phone = Column(String(20), nullable=True)
    role = Column(SQLEnum(UserRole), nullable=False, default=UserRole.STUDENT)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    sessions = relationship("UserSession", back_populates="user", cascade="all, delete-orphan")
    student_profile = relationship("StudentProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")
    faculty_profile = relationship("FacultyProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")
    notifications = relationship("Notification", back_populates="user", cascade="all, delete-orphan")


class UserSession(Base):
    __tablename__ = "user_sessions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    session_token = Column(String(128), unique=True, index=True, nullable=False)
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    is_active = Column(Boolean, default=True)

    user = relationship("User", back_populates="sessions")


class Department(Base):
    __tablename__ = "departments"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(20), unique=True, nullable=False)
    name = Column(String(100), nullable=False)
    description = Column(String(255), nullable=True)

    # Approver assignments
    primary_incharge_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    backup_incharge_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    primary_hod_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    backup_hod_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    primary_incharge = relationship("User", foreign_keys=[primary_incharge_id])
    backup_incharge = relationship("User", foreign_keys=[backup_incharge_id])
    primary_hod = relationship("User", foreign_keys=[primary_hod_id])
    backup_hod = relationship("User", foreign_keys=[backup_hod_id])

    classes = relationship("CollegeClass", back_populates="department")
    students = relationship("StudentProfile", back_populates="department")


class CollegeClass(Base):
    __tablename__ = "classes"

    id = Column(Integer, primary_key=True, index=True)
    department_id = Column(Integer, ForeignKey("departments.id"), nullable=False)
    name = Column(String(50), nullable=False)  # e.g. "CSE-3A"
    year_level = Column(String(20), nullable=False)  # e.g. "3rd Year"
    section = Column(String(10), nullable=True)
    total_enrolled = Column(Integer, default=60)

    department = relationship("Department", back_populates="classes")
    students = relationship("StudentProfile", back_populates="college_class")


class StudentProfile(Base):
    __tablename__ = "student_profiles"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    roll_number = Column(String(30), unique=True, index=True, nullable=False)
    department_id = Column(Integer, ForeignKey("departments.id"), nullable=False)
    class_id = Column(Integer, ForeignKey("classes.id"), nullable=True)
    year_of_study = Column(String(20), default="3rd Year")
    photo_url = Column(String(255), nullable=True)
    qr_token = Column(String(128), unique=True, index=True, nullable=False)
    current_campus_status = Column(SQLEnum(CampusStatus), default=CampusStatus.INSIDE)
    latest_movement_id = Column(Integer, nullable=True)

    # Parent / Guardian details
    parent_name = Column(String(100), nullable=False)
    parent_phone = Column(String(20), nullable=False)
    parent_email = Column(String(100), nullable=True)
    address = Column(Text, nullable=True)
    is_hostelite = Column(Boolean, default=False)
    emergency_contact = Column(String(20), nullable=True)

    user = relationship("User", back_populates="student_profile")
    department = relationship("Department", back_populates="students")
    college_class = relationship("CollegeClass", back_populates="students")
    outpasses = relationship("OutPassRequest", back_populates="student")
    movement_records = relationship("GateMovementRecord", back_populates="student")


class FacultyProfile(Base):
    __tablename__ = "faculty_profiles"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    employee_id = Column(String(30), unique=True, index=True, nullable=False)
    department_id = Column(Integer, ForeignKey("departments.id"), nullable=False)
    designation = Column(String(100), default="Assistant Professor")
    office_cabin = Column(String(50), nullable=True)

    user = relationship("User", back_populates="faculty_profile")
    department = relationship("Department")


class OutPassRequest(Base):
    __tablename__ = "outpass_requests"

    id = Column(Integer, primary_key=True, index=True)
    request_number = Column(String(30), unique=True, index=True, nullable=False)
    student_id = Column(Integer, ForeignKey("student_profiles.id"), nullable=False)
    request_type = Column(String(20), default="NORMAL")  # "NORMAL", "EMERGENCY"

    reason_category = Column(String(50), nullable=False)
    reason_details = Column(Text, nullable=False)
    exit_date = Column(String(10), nullable=False)  # YYYY-MM-DD
    exit_time = Column(String(5), nullable=False)   # HH:MM
    expected_return_time = Column(String(5), nullable=True)

    # Supporting documents
    supporting_doc_path = Column(String(255), nullable=True)
    supporting_doc_name = Column(String(255), nullable=True)

    status = Column(SQLEnum(OutPassStatus), default=OutPassStatus.PENDING, index=True)

    # Parent Verification
    parent_contact_required = Column(Boolean, default=False)
    parent_contacted = Column(Boolean, default=False)
    parent_verification_outcome = Column(String(50), nullable=True)  # "VERIFIED", "REJECTED_BY_PARENT", "UNREACHABLE"
    parent_verification_notes = Column(Text, nullable=True)
    parent_verified_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    parent_verified_at = Column(DateTime, nullable=True)

    # In-charge review
    incharge_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    incharge_recommendation = Column(String(20), nullable=True)  # "RECOMMENDED", "REJECTED"
    incharge_remarks = Column(Text, nullable=True)
    incharge_acted_at = Column(DateTime, nullable=True)

    # HOD review
    hod_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    hod_decision = Column(String(20), nullable=True)  # "APPROVED", "REJECTED"
    hod_remarks = Column(Text, nullable=True)
    hod_acted_at = Column(DateTime, nullable=True)
    is_backup_approver = Column(Boolean, default=False)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    student = relationship("StudentProfile", back_populates="outpasses")
    authorization = relationship("GateAuthorization", back_populates="outpass", uselist=False)
    incharge = relationship("User", foreign_keys=[incharge_id])
    hod = relationship("User", foreign_keys=[hod_id])
    parent_verifier = relationship("User", foreign_keys=[parent_verified_by_id])


class GateAuthorization(Base):
    __tablename__ = "gate_authorizations"

    id = Column(Integer, primary_key=True, index=True)
    outpass_id = Column(Integer, ForeignKey("outpass_requests.id"), unique=True, nullable=False)
    student_id = Column(Integer, ForeignKey("student_profiles.id"), nullable=False)
    auth_code = Column(String(50), unique=True, index=True, nullable=False)
    valid_from = Column(DateTime, nullable=False)
    valid_until = Column(DateTime, nullable=False)
    is_used = Column(Boolean, default=False)
    used_at = Column(DateTime, nullable=True)
    used_by_security_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    outpass = relationship("OutPassRequest", back_populates="authorization")
    student = relationship("StudentProfile")
    security_staff = relationship("User", foreign_keys=[used_by_security_id])


class GateMovementRecord(Base):
    __tablename__ = "gate_movements"

    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("student_profiles.id"), nullable=False)
    movement_type = Column(SQLEnum(MovementType), nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)
    gate_name = Column(String(50), default="Main Campus Gate")
    related_outpass_id = Column(Integer, ForeignKey("outpass_requests.id"), nullable=True)
    security_staff_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    record_source = Column(SQLEnum(RecordSource), default=RecordSource.ONLINE)
    is_emergency = Column(Boolean, default=False)
    emergency_reason = Column(String(255), nullable=True)
    supervisor_note = Column(Text, nullable=True)

    is_flagged_for_review = Column(Boolean, default=False)
    review_notes = Column(Text, nullable=True)

    # Admin correction record
    is_corrected = Column(Boolean, default=False)
    correction_reason = Column(Text, nullable=True)
    corrected_by_admin_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    corrected_at = Column(DateTime, nullable=True)
    original_movement_type = Column(String(20), nullable=True)

    sync_batch_id = Column(String(64), nullable=True)
    synced_at = Column(DateTime, nullable=True)

    student = relationship("StudentProfile", back_populates="movement_records")
    outpass = relationship("OutPassRequest")
    security_staff = relationship("User", foreign_keys=[security_staff_id])
    corrected_by_admin = relationship("User", foreign_keys=[corrected_by_admin_id])


class AttendanceHeadcount(Base):
    __tablename__ = "attendance_headcounts"

    id = Column(Integer, primary_key=True, index=True)
    faculty_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    department_id = Column(Integer, ForeignKey("departments.id"), nullable=False)
    class_id = Column(Integer, ForeignKey("classes.id"), nullable=False)
    record_date = Column(String(10), nullable=False)  # YYYY-MM-DD
    period_time = Column(String(30), nullable=False)  # e.g. "09:00 - 10:00 AM"
    expected_count = Column(Integer, nullable=False)
    actual_count = Column(Integer, nullable=False)
    discrepancy = Column(Integer, nullable=False)  # actual - expected
    outside_with_outpass_count = Column(Integer, default=0)
    notes = Column(Text, nullable=True)
    flagged_for_verification = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    faculty = relationship("User")
    department = relationship("Department")
    college_class = relationship("CollegeClass")


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title = Column(String(150), nullable=False)
    message = Column(Text, nullable=False)
    category = Column(String(30), default="OUTPASS")  # "OUTPASS", "CLOSING_REMINDER", "EMERGENCY", "SYSTEM"
    link_url = Column(String(255), nullable=True)
    is_read = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="notifications")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=True)
    username = Column(String(50), nullable=True)
    role = Column(String(20), nullable=True)
    action = Column(String(100), nullable=False)  # e.g. "OUTPASS_APPROVED", "GATE_EXIT_RECORDED", "RECORD_CORRECTED"
    target_entity = Column(String(50), nullable=True)
    target_id = Column(String(50), nullable=True)
    details = Column(Text, nullable=True)
    ip_address = Column(String(45), nullable=True)
    timestamp = Column(DateTime, default=datetime.utcnow)


class CollegeConfig(Base):
    __tablename__ = "college_configs"

    id = Column(Integer, primary_key=True, index=True)
    config_key = Column(String(50), unique=True, index=True, nullable=False)
    config_value = Column(String(255), nullable=False)
    description = Column(String(255), nullable=True)
    updated_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
