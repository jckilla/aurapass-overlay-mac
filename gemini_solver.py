import io
import threading
import requests
from requests.adapters import HTTPAdapter
import config
from PyQt6.QtCore import QThread, pyqtSignal
from license_dialog import get_saved_license_key, get_machine_id

_SOLVER_LOCK = threading.Lock()
_SOLVER_SESSION: requests.Session | None = None
_KEEPALIVE_LOCK = threading.Lock()
_KEEPALIVE_SESSION: requests.Session | None = None
_CACHED_HWID: str | None = None

def _build_session() -> requests.Session:
    s = requests.Session()
    adapter = HTTPAdapter(pool_connections=4, pool_maxsize=4)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s

def get_http_session() -> requests.Session:
    """Returns the dedicated persistent HTTP session for question-solving requests."""
    global _SOLVER_SESSION
    with _SOLVER_LOCK:
        if _SOLVER_SESSION is None:
            _SOLVER_SESSION = _build_session()
        return _SOLVER_SESSION

def reset_http_session() -> requests.Session:
    """Closes and replaces a stale solver HTTP session (e.g., after laptop sleep/wake)."""
    global _SOLVER_SESSION
    with _SOLVER_LOCK:
        if _SOLVER_SESSION is not None:
            try:
                _SOLVER_SESSION.close()
            except Exception:
                pass
        _SOLVER_SESSION = _build_session()
        return _SOLVER_SESSION

def get_keepalive_session() -> requests.Session:
    """Returns a separate HTTP session for background keepalive pings so it never races solver requests."""
    global _KEEPALIVE_SESSION
    with _KEEPALIVE_LOCK:
        if _KEEPALIVE_SESSION is None:
            _KEEPALIVE_SESSION = _build_session()
        return _KEEPALIVE_SESSION

def _get_hwid() -> str:
    global _CACHED_HWID
    if _CACHED_HWID is None:
        _CACHED_HWID = get_machine_id()
    return _CACHED_HWID

class GeminiSolverWorker(QThread):
    started_analysis = pyqtSignal()
    status_updated = pyqtSignal(str)
    finished_analysis = pyqtSignal(str)
    error_occurred = pyqtSignal(str)
    license_required = pyqtSignal(str)

    def __init__(self, image=None, image_bytes: bytes | None = None, is_retry: bool = False, is_tutor: bool = False, parent=None):
        super().__init__(parent)
        self.image = image
        self.image_bytes = image_bytes
        self.is_retry = is_retry
        self.is_tutor = is_tutor
        self._is_cancelled = False

    def cancel(self):
        self._is_cancelled = True

    def run(self):
        license_key = get_saved_license_key()
        if not license_key:
            self.license_required.emit("Missing License Key. Please activate your 7-Day Access Pass.")
            return

        self.started_analysis.emit()
        if self.is_tutor:
            self.status_updated.emit("Tutor Mode: Analyzing question breakdown & math steps...")
        elif self.is_retry:
            self.status_updated.emit("Re-analyzing image with deep-reasoning mode...")
        else:
            self.status_updated.emit("Solving...")

        raw_bytes = self.image_bytes
        if not raw_bytes and self.image is not None:
            from PIL import Image
            img_to_send = self.image
            max_dim = 1024
            if img_to_send.width > max_dim or img_to_send.height > max_dim:
                img_to_send = img_to_send.copy()
                img_to_send.thumbnail((max_dim, max_dim), Image.Resampling.BILINEAR)
            buf = io.BytesIO()
            img_to_send.save(buf, format="JPEG", quality=75)
            raw_bytes = buf.getvalue()

        if not raw_bytes:
            self.error_occurred.emit("Failed to capture image bytes.")
            return

        form_data = {
            "is_retry": "true" if self.is_retry else "false",
            "is_tutor": "true" if self.is_tutor else "false"
        }
        headers = {
            "X-License-Key": license_key,
            "X-Client-HWID": _get_hwid()
        }

        url = f"{config.BACKEND_URL}/api/v1/solve"

        try:
            resp = None
            last_conn_err = None
            # Try pooled session first; if stale socket dropped (after sleep/idle), reset and retry once cleanly
            for attempt in range(2):
                if self._is_cancelled:
                    return
                session = get_http_session() if attempt == 0 else reset_http_session()
                try:
                    files = {"file": ("capture.jpg", io.BytesIO(raw_bytes), "image/jpeg")}
                    resp = session.post(url, files=files, data=form_data, headers=headers, timeout=45)
                    break
                except (requests.exceptions.ConnectionError, requests.exceptions.ChunkedEncodingError, requests.exceptions.ReadTimeout) as ce:
                    last_conn_err = ce
                    if attempt == 0:
                        if ("localhost" in config.BACKEND_URL or "127.0.0.1" in config.BACKEND_URL):
                            try:
                                from main import ensure_local_backend
                                ensure_local_backend()
                            except Exception:
                                pass
                        continue
                    raise ce

            if self._is_cancelled or resp is None:
                return

            if resp.status_code == 200:
                data = resp.json()
                answer = data.get("answer_text", "")
                if not self._is_cancelled:
                    if answer:
                        self.finished_analysis.emit(answer)
                    else:
                        self.error_occurred.emit("Empty response received from solver server.")
            elif resp.status_code == 403:
                try:
                    err_msg = resp.json().get("detail", "Subscription expired.")
                except Exception:
                    err_msg = "Subscription expired."
                if not self._is_cancelled:
                    self.license_required.emit(err_msg)
            else:
                try:
                    err_detail = resp.json().get("detail", f"Server HTTP {resp.status_code}")
                except Exception:
                    err_detail = f"Server HTTP {resp.status_code}"
                if not self._is_cancelled:
                    self.error_occurred.emit(f"Server Error: {err_detail}")

        except Exception as e:
            if not self._is_cancelled:
                self.error_occurred.emit(
                    f"Network Error: Could not reach server at {config.BACKEND_URL}.\n"
                    f"Please press Alt + S to try again.\n\n({str(e)})"
                )
