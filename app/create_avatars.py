from PIL import Image, ImageDraw, ImageFont
from app.config import AVATAR_DIR

def create_avatar(filename: str, initials: str, bg_color: tuple, text_color: tuple = (255, 255, 255)):
    size = (300, 300)
    image = Image.new("RGBA", size, bg_color)
    draw = ImageDraw.Draw(image)

    # Draw circular inner border
    draw.ellipse((10, 10, 290, 290), outline=(255, 255, 255, 180), width=4)

    # Draw simple stylish bust silhouette or initials
    # Head circle
    draw.ellipse((110, 60, 190, 140), fill=(255, 255, 255, 230))
    # Shoulder arc
    draw.pieslice((70, 160, 230, 310), 180, 360, fill=(255, 255, 255, 230))

    # Badge with initials at bottom
    draw.rectangle((90, 230, 210, 275), fill=(15, 23, 42, 220))

    # Try default font or basic
    font = ImageFont.load_default()
    # Draw text
    draw.text((130, 245), initials, fill=(255, 255, 255), font=font)

    target_path = AVATAR_DIR / filename
    image.save(target_path, "PNG")

def generate_all_avatars():
    AVATAR_DIR.mkdir(parents=True, exist_ok=True)
    create_avatar("22A91A0501.png", "AS", (37, 99, 235))   # Aarav Sharma - Royal Blue
    create_avatar("22A91A0542.png", "AV", (16, 185, 129))  # Ananya Verma - Emerald
    create_avatar("22A91A1208.png", "RP", (139, 92, 246))  # Rohan Patel - Purple
    create_avatar("default.png", "ST", (100, 116, 139))     # Default Student
    print("Avatars generated.")

if __name__ == "__main__":
    generate_all_avatars()
