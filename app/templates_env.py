from pathlib import Path
from datetime import datetime
from fastapi.templating import Jinja2Templates
from app.timezone_utils import format_authorization_datetime, format_ist_datetime

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "app" / "templates"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

# Custom filters
def format_datetime(value, format_str="%d-%b-%Y %I:%M %p"):
    if not value:
        return "N/A"
    if isinstance(value, str):
        try:
            normalized = value.strip()
            if normalized.endswith(("Z", "z")):
                normalized = normalized[:-1] + "+00:00"
            value = datetime.fromisoformat(normalized)
        except Exception:
            return value
    return format_ist_datetime(value, format_str)


def format_auth_datetime(auth, attr_name="valid_from", format_str="%d-%b-%Y %I:%M %p"):
    if not auth:
        return "N/A"
    dt = getattr(auth, attr_name, None)
    if not dt:
        return "N/A"
    return format_authorization_datetime(auth, dt, format_str)


def format_date(value):
    if not value:
        return "N/A"
    return str(value)

templates.env.filters["format_datetime"] = format_datetime
templates.env.filters["format_auth_datetime"] = format_auth_datetime
templates.env.filters["format_date"] = format_date

# Backward-compatible wrapper for TemplateResponse
_orig_template_response = templates.TemplateResponse

def compatible_template_response(*args, **kwargs):
    """
    Supports both:
    1) templates.TemplateResponse(request=request, name="page.html", context={...})
    2) templates.TemplateResponse("page.html", {"request": request, ...})
    """
    if args and isinstance(args[0], str):
        name = args[0]
        ctx = args[1] if len(args) > 1 else kwargs.get("context", {})
        req = ctx.get("request") if isinstance(ctx, dict) else kwargs.get("request")
        return _orig_template_response(request=req, name=name, context=ctx)
    return _orig_template_response(*args, **kwargs)

templates.TemplateResponse = compatible_template_response
