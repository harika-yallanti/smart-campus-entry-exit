from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, Request, Response, Form, HTTPException, status
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import User, UserSession, UserRole, AuditLog, Notification
from app.auth import (
    verify_password, create_user_session, invalidate_user_session,
    get_current_user_optional, get_current_user, log_audit, hash_password
)
from app.config import (
    APP_ENV,
    ENABLE_DEMO_SEED,
    SESSION_COOKIE_NAME,
    SESSION_COOKIE_SECURE,
    SESSION_EXPIRE_HOURS,
)

router = APIRouter(tags=["Authentication"])


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    if user:
        # Redirect to appropriate dashboard if already logged in
        dashboards = {
            UserRole.STUDENT: "/student/dashboard",
            UserRole.FACULTY: "/incharge/dashboard",
            UserRole.HOD: "/hod/dashboard",
            UserRole.SECURITY: "/gate/dashboard",
            UserRole.ADMIN: "/admin/dashboard",
        }
        return RedirectResponse(dashboards.get(user.role, "/login"), status_code=status.HTTP_302_FOUND)

    # We will let Jinja2 render templates via templates engine in main.py
    # or fallback to direct template response
    from app.templates_env import templates
    return templates.TemplateResponse(
        "login.html",
        {
            "request": request,
            "error": None,
            "show_demo_quickfill": bool(ENABLE_DEMO_SEED and APP_ENV != "production"),
        },
    )


@router.post("/api/auth/login")
def login_api(
    request: Request,
    response: Response,
    username_or_email: str = Form(...),
    password: str = Form(...),
    remember_me: bool = Form(False),
    db: Session = Depends(get_db)
):
    # Search by username or email
    user = db.query(User).filter(
        (User.username == username_or_email.strip()) |
        (User.email == username_or_email.strip().lower())
    ).first()

    if not user or not verify_password(password, user.hashed_password):
        log_audit(db, None, "LOGIN_FAILED", "User", None, f"Failed login attempt for: {username_or_email}", request)
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"success": False, "message": "Invalid username or password. Please verify credentials."}
        )

    if not user.is_active:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"success": False, "message": "Your account has been deactivated. Contact the Administrator."}
        )

    # Create session
    session = create_user_session(db, user, request)

    # Set secure cookie
    dashboards = {
        UserRole.STUDENT: "/student/dashboard",
        UserRole.FACULTY: "/incharge/dashboard",
        UserRole.HOD: "/hod/dashboard",
        UserRole.SECURITY: "/gate/dashboard",
        UserRole.ADMIN: "/admin/dashboard",
    }
    redirect_url = dashboards.get(user.role, "/login")

    log_audit(db, user, "LOGIN_SUCCESS", "User", str(user.id), f"User logged in from {request.client.host if request.client else 'unknown'}", request)

    res = JSONResponse(content={
        "success": True,
        "role": user.role.value,
        "redirect_url": redirect_url,
        "full_name": user.full_name
    })

    max_age = (SESSION_EXPIRE_HOURS * 3600) if not remember_me else (7 * 24 * 3600)
    res.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session.session_token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=SESSION_COOKIE_SECURE
    )
    return res


@router.get("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(SESSION_COOKIE_NAME)
    user = get_current_user_optional(request, db)
    if token:
        invalidate_user_session(db, token)
        if user:
            log_audit(db, user, "LOGOUT", "User", str(user.id), "User logged out.", request)

    res = RedirectResponse("/login", status_code=status.HTTP_302_FOUND)
    res.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=SESSION_COOKIE_SECURE,
    )
    return res


@router.post("/api/auth/logout")
def logout_api(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(SESSION_COOKIE_NAME)
    user = get_current_user_optional(request, db)
    if token:
        invalidate_user_session(db, token)
        if user:
            log_audit(db, user, "LOGOUT", "User", str(user.id), "User logged out via API.", request)

    res = JSONResponse(content={"success": True, "message": "Logged out successfully."})
    res.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=SESSION_COOKIE_SECURE,
    )
    return res


@router.get("/forgot-password", response_class=HTMLResponse)
def forgot_password_page(request: Request):
    from app.templates_env import templates
    return templates.TemplateResponse("forgot_password.html", {"request": request})


@router.post("/api/auth/forgot-password")
def forgot_password_submit(
    username_or_email: str = Form(...),
    roll_or_emp_id: str = Form(...),
    reason: str = Form(...),
    request: Request = None,
    db: Session = Depends(get_db)
):
    user = db.query(User).filter(
        (User.username == username_or_email.strip()) |
        (User.email == username_or_email.strip().lower())
    ).first()

    # Log password reset request for administrator review
    log_audit(
        db, user, "PASSWORD_RESET_REQUESTED", "User",
        str(user.id) if user else None,
        f"Password recovery requested for {username_or_email}. ID: {roll_or_emp_id}. Reason: {reason}",
        request
    )

    return JSONResponse(content={
        "success": True,
        "message": "Your password recovery request has been logged with the Administrator. Please contact the Campus Admin Office or In-charge for your temporary reset token."
    })


@router.get("/api/auth/me")
def get_current_user_info(user: User = Depends(get_current_user)):
    return {
        "id": user.id,
        "username": user.username,
        "full_name": user.full_name,
        "role": user.role.value,
        "email": user.email,
        "phone": user.phone
    }


@router.get("/api/notifications")
def get_user_notifications(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    notifs = db.query(Notification).filter(
        Notification.user_id == user.id
    ).order_by(Notification.created_at.desc()).limit(15).all()

    unread_count = sum(1 for n in notifs if not n.is_read)
    return {
        "unread_count": unread_count,
        "notifications": [
            {
                "id": n.id,
                "title": n.title,
                "message": n.message,
                "category": n.category,
                "link_url": n.link_url,
                "is_read": n.is_read,
                "created_at": n.created_at.strftime("%d-%b %I:%M %p")
            } for n in notifs
        ]
    }


@router.post("/api/notifications/mark-read")
def mark_notifications_read(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.query(Notification).filter(
        Notification.user_id == user.id,
        Notification.is_read == False
    ).update({"is_read": True})
    db.commit()
    return {"success": True}
