from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request, Depends, status
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app.config import (
    APP_ENV,
    APP_NAME,
    AVATAR_DIR,
    DEFAULT_AVATAR_DIR,
    DEFAULT_QR_CODE_DIR,
    DOCUMENT_STORAGE_BACKEND,
    ENABLE_DEMO_SEED,
    QR_CODE_DIR,
    UPLOAD_DIR,
)
from app.database import engine, Base, SessionLocal
from app.seed_data import bootstrap_production_admin, seed_database
from app.create_avatars import generate_all_avatars
from app.auth import get_current_user_optional
from app.models import UserRole
from app.storage_service import validate_storage_config

from app.routers import (
    auth_routes, student_routes, incharge_routes,
    hod_routes, gate_routes, admin_routes, report_routes
)

BASE_DIR = Path(__file__).resolve().parent

@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_storage_config()
    Base.metadata.create_all(bind=engine)
    if DOCUMENT_STORAGE_BACKEND == "local":
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    QR_CODE_DIR.mkdir(parents=True, exist_ok=True)
    AVATAR_DIR.mkdir(parents=True, exist_ok=True)
    generate_all_avatars()

    db = SessionLocal()
    try:
        if ENABLE_DEMO_SEED and APP_ENV != "production":
            seed_database(db)
        else:
            bootstrap_production_admin(db)
    finally:
        db.close()

    yield

app = FastAPI(
    title=APP_NAME,
    description="Digital entry, exit, out-pass approval, and movement recording system for colleges.",
    version="1.0.0",
    lifespan=lifespan
)

# Register overridden upload mounts before /static so Starlette matches them first.
if AVATAR_DIR != DEFAULT_AVATAR_DIR:
    app.mount("/static/uploads/avatars", StaticFiles(directory=str(AVATAR_DIR)), name="static_avatars")

if QR_CODE_DIR != DEFAULT_QR_CODE_DIR:
    app.mount("/static/uploads/qrcodes", StaticFiles(directory=str(QR_CODE_DIR)), name="static_qrcodes")

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

app.include_router(auth_routes.router)
app.include_router(student_routes.router)
app.include_router(incharge_routes.router)
app.include_router(hod_routes.router)
app.include_router(gate_routes.router)
app.include_router(admin_routes.router)
app.include_router(report_routes.router)


@app.get("/")
def root_redirect(request: Request):
    """Redirect root path to login or dashboard based on session."""
    db = SessionLocal()
    try:
        user = get_current_user_optional(request, db)
        if user:
            dashboards = {
                UserRole.STUDENT: "/student/dashboard",
                UserRole.FACULTY: "/incharge/dashboard",
                UserRole.HOD: "/hod/dashboard",
                UserRole.SECURITY: "/gate/dashboard",
                UserRole.ADMIN: "/admin/dashboard",
            }
            return RedirectResponse(dashboards.get(user.role, "/login"), status_code=status.HTTP_302_FOUND)
        return RedirectResponse("/login", status_code=status.HTTP_302_FOUND)
    finally:
        db.close()
