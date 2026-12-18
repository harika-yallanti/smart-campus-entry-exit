import secrets
from datetime import datetime, timedelta
from typing import Optional, List
import bcrypt
from fastapi import Request, Depends, HTTPException, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.config import SESSION_COOKIE_NAME, SESSION_EXPIRE_HOURS
from app.database import get_db
from app.models import User, UserSession, UserRole, AuditLog, Notification


def hash_password(password: str) -> str:
    """Hash password using bcrypt."""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify password against bcrypt hash."""
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except Exception:
        return False


def create_user_session(db: Session, user: User, request: Request) -> UserSession:
    """Generate and persist a secure session token."""
    token = secrets.token_urlsafe(48)
    expires_at = datetime.utcnow() + timedelta(hours=SESSION_EXPIRE_HOURS)

    ip = request.client.host if request.client else "127.0.0.1"
    ua = request.headers.get("user-agent", "")[:250]

    session = UserSession(
        user_id=user.id,
        session_token=token,
        ip_address=ip,
        user_agent=ua,
        expires_at=expires_at,
        is_active=True
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def invalidate_user_session(db: Session, session_token: str):
    """Mark session as inactive on logout."""
    if not session_token:
        return
    session = db.query(UserSession).filter(UserSession.session_token == session_token).first()
    if session:
        session.is_active = False
        db.commit()


def get_current_user_optional(request: Request, db: Session = Depends(get_db)) -> Optional[User]:
    """Retrieve user from session cookie or header, or return None."""
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        # Check Authorization header bearer token if provided
        auth_header = request.headers.get("Authorization")
        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header.split(" ")[1]

    if not token:
        return None

    session = db.query(UserSession).filter(
        UserSession.session_token == token,
        UserSession.is_active == True,
        UserSession.expires_at > datetime.utcnow()
    ).first()

    if not session:
        return None

    return session.user


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Dependency that requires an authenticated user."""
    user = get_current_user_optional(request, db)
    if not user:
        if request.url.path.startswith("/api/"):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required. Please sign in."
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_307_TEMPORARY_REDIRECT,
                headers={"Location": "/login"}
            )
    return user


def require_roles(allowed_roles: List[UserRole]):
    """Role-based authorization dependency."""
    def role_checker(request: Request, user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed_roles:
            if request.url.path.startswith("/api/"):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Access denied. Requires one of roles: {[r.value for r in allowed_roles]}"
                )
            else:
                # Redirect to user's permitted dashboard
                role_dashboards = {
                    UserRole.STUDENT: "/student/dashboard",
                    UserRole.FACULTY: "/incharge/dashboard",
                    UserRole.HOD: "/hod/dashboard",
                    UserRole.SECURITY: "/gate/dashboard",
                    UserRole.ADMIN: "/admin/dashboard",
                }
                dest = role_dashboards.get(user.role, "/login")
                raise HTTPException(
                    status_code=status.HTTP_307_TEMPORARY_REDIRECT,
                    headers={"Location": dest}
                )
        return user
    return role_checker


def log_audit(
    db: Session,
    user: Optional[User],
    action: str,
    target_entity: Optional[str] = None,
    target_id: Optional[str] = None,
    details: Optional[str] = None,
    request: Optional[Request] = None
):
    """Write an entry to the audit log."""
    ip = None
    if request and request.client:
        ip = request.client.host

    log = AuditLog(
        user_id=user.id if user else None,
        username=user.username if user else "SYSTEM",
        role=user.role.value if user else "SYSTEM",
        action=action,
        target_entity=target_entity,
        target_id=str(target_id) if target_id else None,
        details=details,
        ip_address=ip
    )
    db.add(log)
    db.commit()


def create_notification(
    db: Session,
    user_id: int,
    title: str,
    message: str,
    category: str = "OUTPASS",
    link_url: Optional[str] = None
) -> Notification:
    """Create an in-portal notification for a user."""
    notif = Notification(
        user_id=user_id,
        title=title,
        message=message,
        category=category,
        link_url=link_url
    )
    db.add(notif)
    db.commit()
    db.refresh(notif)
    return notif
