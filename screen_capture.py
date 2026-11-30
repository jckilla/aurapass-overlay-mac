import io
import os
import sys
import subprocess
import tempfile
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QBuffer, QIODevice, QRect, Qt

MAX_CAPTURE_DIM = 1024
JPEG_QUALITY = 75

def check_mac_permissions() -> tuple[bool, bool]:
    """
    On macOS, checks whether Screen Recording and Accessibility permissions are granted.
    Returns (screen_recording_ok, accessibility_ok). Non-Mac always returns (True, True).
    """
    if sys.platform != "darwin":
        return True, True

    screen_ok = True
    ax_ok = True
    try:
        import ctypes
        cg = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
        screen_ok = bool(cg.CGPreflightScreenCaptureAccess())
        if not screen_ok:
            cg.CGRequestScreenCaptureAccess.restype = ctypes.c_bool
            cg.CGRequestScreenCaptureAccess()
    except Exception:
        pass

    try:
        import ctypes
        app_svc = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        app_svc.AXIsProcessTrusted.restype = ctypes.c_bool
        ax_ok = bool(app_svc.AXIsProcessTrusted())
    except Exception:
        pass

    return screen_ok, ax_ok

def _mac_screencapture_fallback(left: int, top: int, width: int, height: int) -> bytes | None:
    """Fallback capture on macOS using built-in /usr/sbin/screencapture CLI."""
    if sys.platform != "darwin":
        return None
    tmp_path = None
    try:
        fd, tmp_path = tempfile.mkstemp(suffix=".jpg")
        os.close(fd)
        subprocess.run(
            ["/usr/sbin/screencapture", "-x", "-t", "jpg", f"-R{int(left)},{int(top)},{int(width)},{int(height)}", tmp_path],
            check=True,
            timeout=5,
        )
        with open(tmp_path, "rb") as f:
            data = f.read()
        if data:
            from PIL import Image
            img = Image.open(io.BytesIO(data)).convert("RGB")
            if img.width > MAX_CAPTURE_DIM or img.height > MAX_CAPTURE_DIM:
                img.thumbnail((MAX_CAPTURE_DIM, MAX_CAPTURE_DIM), Image.Resampling.BILINEAR)
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=JPEG_QUALITY)
            return out.getvalue()
    except Exception:
        return None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except Exception:
                pass
    return None

def capture_screen_region(bbox: tuple[int, int, int, int]) -> tuple[None, bytes]:
    """
    Captures screen area defined by bbox (left, top, width, height) using Qt's native screen grabber,
    scales in C++ if larger than MAX_CAPTURE_DIM, and encodes once directly to lightweight JPEG bytes.
    """
    left, top, width, height = bbox
    if width <= 0 or height <= 0:
        raise ValueError("Invalid selection frame dimensions.")

    app = QApplication.instance()
    if not app:
        import mss
        from PIL import Image
        with mss.mss() as sct:
            monitor = {
                "top": int(top),
                "left": int(left),
                "width": int(width),
                "height": int(height)
            }
            sct_img = sct.grab(monitor)
            img = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")
            if img.width > MAX_CAPTURE_DIM or img.height > MAX_CAPTURE_DIM:
                img.thumbnail((MAX_CAPTURE_DIM, MAX_CAPTURE_DIM), Image.Resampling.BILINEAR)
            buffer = io.BytesIO()
            img.save(buffer, format="JPEG", quality=JPEG_QUALITY)
            return None, buffer.getvalue()

    target_rect = QRect(int(left), int(top), int(width), int(height))
    target_screen = None
    for s in app.screens():
        if s.geometry().intersects(target_rect):
            target_screen = s
            break

    if not target_screen:
        target_screen = app.primaryScreen()

    # On macOS multi-monitor setups, adjust coordinates relative to target_screen geometry
    if sys.platform == "darwin" and target_screen:
        sg = target_screen.geometry()
        rel_x = int(left) - sg.x()
        rel_y = int(top) - sg.y()
        pixmap = target_screen.grabWindow(0, rel_x, rel_y, int(width), int(height))
    else:
        pixmap = target_screen.grabWindow(0, int(left), int(top), int(width), int(height))

    if pixmap.isNull():
        pixmap = app.primaryScreen().grabWindow(0, int(left), int(top), int(width), int(height))

    if pixmap.isNull() and sys.platform == "darwin":
        mac_bytes = _mac_screencapture_fallback(int(left), int(top), int(width), int(height))
        if mac_bytes:
            return None, mac_bytes

    if pixmap.width() > MAX_CAPTURE_DIM or pixmap.height() > MAX_CAPTURE_DIM:
        pixmap = pixmap.scaled(
            MAX_CAPTURE_DIM,
            MAX_CAPTURE_DIM,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )

    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.ReadWrite)
    saved = pixmap.save(buffer, "JPEG", JPEG_QUALITY)
    raw_bytes = bytes(buffer.data())
    buffer.close()

    if not saved or not raw_bytes:
        # Fallback to Qt PNG -> Pillow JPEG if Qt JPEG plugin is unavailable
        from PIL import Image
        png_buf = QBuffer()
        png_buf.open(QIODevice.OpenModeFlag.ReadWrite)
        pixmap.save(png_buf, "PNG")
        png_bytes = bytes(png_buf.data())
        png_buf.close()
        pil_img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
        out = io.BytesIO()
        pil_img.save(out, format="JPEG", quality=JPEG_QUALITY)
        raw_bytes = out.getvalue()

    return None, raw_bytes
