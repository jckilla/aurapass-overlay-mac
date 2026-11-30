import os
from pathlib import Path

# Backend Proxy API URL (Live Cloud Server on Render)
BACKEND_URL = os.getenv("BACKEND_URL", "https://aurapass-api-n3gm.onrender.com")

# Primary & Fallback Models (Handled Server-Side)
PRIMARY_MODEL = "gemini-3.6-flash"

# Global Hotkey (pynput format)
GLOBAL_HOTKEY = "<alt>+s"
HOTKEY_DISPLAY = "Alt + S (Option + S on Mac)"

# Default Geometry
DEFAULT_OVERLAY_GEOMETRY = (200, 200, 500, 350)
DEFAULT_RESULT_GEOMETRY = (720, 100, 460, 580)
