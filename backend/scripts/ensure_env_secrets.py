from pathlib import Path
import re
import secrets
from cryptography.fernet import Fernet

BACKEND_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = BACKEND_DIR / ".env"
TEMPLATE = BACKEND_DIR / ".env.example"

if not ENV_FILE.exists():
    ENV_FILE.write_text(TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")

lines = ENV_FILE.read_text(encoding="utf-8-sig").splitlines()

def get_value(name):
    for line in lines:
        if re.match(rf"^\s*{re.escape(name)}\s*=", line):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None

def set_value(name, value):
    pattern = re.compile(rf"^\s*{re.escape(name)}\s*=.*$")
    for i, line in enumerate(lines):
        if pattern.match(line):
            lines[i] = f"{name}={value}"
            return
    lines.append(f"{name}={value}")

auth = get_value("AUTH_SECRET_KEY")
if not auth or len(auth) < 32 or auth.upper().startswith("CHANGE_ME"):
    set_value("AUTH_SECRET_KEY", secrets.token_urlsafe(48))

camera = get_value("CAMERA_ENCRYPTION_KEY")
if not camera or camera.upper().startswith("CHANGE_ME"):
    camera = Fernet.generate_key().decode("ascii")
    set_value("CAMERA_ENCRYPTION_KEY", camera)
else:
    try:
        Fernet(camera.encode("ascii"))
    except Exception as exc:
        raise SystemExit(
            "ERROR: Existing CAMERA_ENCRYPTION_KEY is invalid. "
            "It was NOT replaced. Restore the original key before setup."
        ) from exc

ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("Environment secrets checked. Existing valid keys were preserved.")