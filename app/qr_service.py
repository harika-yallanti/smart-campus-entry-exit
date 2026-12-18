import io
import base64
import uuid
import qrcode
from PIL import Image
from app.config import QR_CODE_DIR


def generate_secure_qr_token(roll_number: str) -> str:
    """Generate an opaque unguessable token for student identification."""
    unique_id = uuid.uuid4().hex[:12].upper()
    return f"STU-QR-{roll_number}-{unique_id}"


def generate_qr_code_image(token: str, filename: str = None) -> str:
    """
    Generate a QR code image file and return its relative URL.
    Also returns high quality styled QR code.
    """
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=3,
    )
    qr.add_data(token)
    qr.make(fit=True)

    img = qr.make_image(fill_color="#0f172a", back_color="#ffffff")

    if not filename:
        filename = f"{token}.png"

    file_path = QR_CODE_DIR / filename
    img.save(str(file_path))

    return f"/static/uploads/qrcodes/{filename}"


def generate_qr_code_base64(data_payload: str) -> str:
    """Generate base64 encoded PNG for immediate inline embedding in templates."""
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(data_payload)
    qr.make(fit=True)

    img = qr.make_image(fill_color="#0f172a", back_color="#ffffff")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    b64_str = base64.b64encode(buffer.getvalue()).decode("utf-8")
    return f"data:image/png;base64,{b64_str}"
