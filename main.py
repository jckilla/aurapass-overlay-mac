import os
import sys
import time
import subprocess
import requests
from pathlib import Path

# Ensure PyQt6 always discovers bundled Qt plugins & DLLs cleanly in frozen builds
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    _meipass = Path(sys._MEIPASS)
    _qt6_dir = _meipass / "PyQt6" / "Qt6"
    _plugins_dir = _qt6_dir / "plugins"
    _platforms_dir = _plugins_dir / "platforms"
    _qt6_bin = _qt6_dir / "bin"
    if _plugins_dir.is_dir():
        os.environ["QT_PLUGIN_PATH"] = str(_plugins_dir)
    if _platforms_dir.is_dir():
        os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(_platforms_dir)
    if sys.platform == "win32" and hasattr(os, "add_dll_directory"):
        for _d in (_meipass, _qt6_bin, _platforms_dir):
            if _d.is_dir():
                try:
                    os.add_dll_directory(str(_d))
                except Exception:
                    pass

import config
import threading
from PyQt6.QtCore import QObject, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox
from ui_overlay import ResizableOverlayFrame, ResultWidget
from screen_capture import capture_screen_region, check_mac_permissions
from gemini_solver import GeminiSolverWorker, get_http_session, get_keepalive_session
from hotkey_listener import GlobalHotkeyListener
from license_dialog import LicenseActivationDialog, get_saved_license_key, get_machine_id

def ensure_local_backend():
    """If configured to localhost and offline, auto-start the local backend server."""
    if "localhost" in config.BACKEND_URL or "127.0.0.1" in config.BACKEND_URL:
        try:
            r = requests.get(f"{config.BACKEND_URL}/docs", timeout=1.0)
            if r.status_code == 200:
                return
        except Exception:
            pass

        base_dir = Path(__file__).resolve().parent
        backend_dir = base_dir / "backend"
        if not (backend_dir / "server.py").exists():
            base_dir = Path(sys.argv[0]).resolve().parent
            backend_dir = base_dir / "backend"

        if (backend_dir / "server.py").exists():
            python_exe = sys.executable
            venv_py = base_dir / "venv" / "Scripts" / "python.exe"
            if venv_py.exists():
                python_exe = str(venv_py)

            flags = 0
            if sys.platform == "win32":
                flags = subprocess.CREATE_NO_WINDOW

            try:
                subprocess.Popen(
                    [python_exe, "-m", "uvicorn", "server:app", "--host", "127.0.0.1", "--port", "8000"],
                    cwd=str(backend_dir),
                    creationflags=flags
                )
                time.sleep(1.5)
            except Exception as e:
                print(f"Could not auto-start backend: {e}")

class OverlayApp(QObject):
    def __init__(self):
        super().__init__()
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        self.app = QApplication(sys.argv)
        self.app.setApplicationName("AuraPass AI Solver")

        # Auto-start local backend server if offline
        ensure_local_backend()

        # Check startup license
        self.license_expires_at = None
        self.verify_startup_license()

        # Instantiate UI Windows
        self.overlay = ResizableOverlayFrame()
        self.result_widget = ResultWidget()
        if self.license_expires_at:
            self.result_widget.set_license_expiration(self.license_expires_at)
        
        self.current_worker = None
        self._workers = set()
        self._ping_in_flight = False

        # Connect Selection Overlay Signals
        self.overlay.capture_requested.connect(self.process_capture)
        self.overlay.clickthrough_toggled.connect(self.result_widget.set_clickthrough_state)

        # Connect Global Hotkey Listener
        self.hotkey_listener = GlobalHotkeyListener(config.GLOBAL_HOTKEY)
        self.hotkey_listener.hotkey_triggered.connect(self.overlay.trigger_capture)
        self.hotkey_listener.toggle_hotkey_triggered.connect(self.toggle_overlay_visibility)
        self.hotkey_listener.clickthrough_hotkey_triggered.connect(self.toggle_click_through)
        self.hotkey_listener.reset_hotkey_triggered.connect(self.reset_positions)
        self.hotkey_listener.start()

        # Position result widget next to selection frame
        self.result_widget.position_next_to(self.overlay.geometry())
        self.result_widget.retry_requested.connect(self.process_retry)
        self.result_widget.clickthrough_toggle_requested.connect(self.toggle_click_through)

        # Show windows
        self.overlay.show()
        self.overlay.raise_()
        self.overlay.activateWindow()
        self.result_widget.show()
        self.result_widget.raise_()
        self.result_widget.activateWindow()

        # Clean shutdown hook
        self.app.aboutToQuit.connect(self._on_quit)

        # Background keep-alive heartbeat every 5 minutes using dedicated keepalive session
        self.keepalive_timer = QTimer(self)
        self.keepalive_timer.timeout.connect(self.ping_server_keepalive)
        self.keepalive_timer.start(5 * 60 * 1000)  # 5 minutes
        QTimer.singleShot(500, self._warmup_solver_connection)
        if sys.platform == "darwin":
            QTimer.singleShot(800, self._check_macos_permissions)

    def _check_macos_permissions(self):
        screen_ok, ax_ok = check_mac_permissions()
        if not screen_ok or not ax_ok:
            missing = []
            if not screen_ok:
                missing.append("• Screen Recording (to capture questions underneath the frame)")
            if not ax_ok:
                missing.append("• Accessibility (for Option + S / Option + C global hotkeys)")
            QMessageBox.information(
                self.result_widget,
                "Mac Permissions Required",
                "To enable screen capture & hotkeys on macOS, please turn ON AuraPass AI in:\n"
                "System Settings → Privacy & Security:\n\n"
                + "\n".join(missing)
                + "\n\nAfter toggling ON, quit and reopen AuraPass AI."
            )

    def _warmup_solver_connection(self):
        """Warms up the solver HTTP session's TLS socket on launch so Question #1 is instant."""
        def _warm():
            try:
                get_http_session().get(f"{config.BACKEND_URL}/", timeout=10)
            except Exception:
                pass
        threading.Thread(target=_warm, daemon=True).start()

    def ping_server_keepalive(self):
        """Sends a lightweight background heartbeat via dedicated keepalive session to prevent Render sleep."""
        if self._ping_in_flight:
            return
        self._ping_in_flight = True
        def _ping():
            try:
                get_keepalive_session().get(f"{config.BACKEND_URL}/", timeout=10)
            except Exception:
                pass
            finally:
                self._ping_in_flight = False
        threading.Thread(target=_ping, daemon=True).start()

    def _on_quit(self):
        try:
            self.keepalive_timer.stop()
        except Exception:
            pass
        try:
            self.hotkey_listener.stop()
        except Exception:
            pass
        for w in list(self._workers):
            try:
                w.cancel()
                w.wait(500)
            except Exception:
                pass

    def reset_positions(self):
        """Emergency reset: Centers both windows on the primary monitor with Alt + R."""
        screen = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else QRect(0, 0, 1920, 1080)
        
        # Reset Selection Frame
        fw, fh = 520, 360
        fx = screen.x() + max(40, (screen.width() - (fw + 480)) // 2)
        fy = screen.y() + max(40, (screen.height() - fh) // 2)
        self.overlay.resize(fw, fh)
        self.overlay.move(fx, fy)
        self.overlay.show()
        self.overlay.raise_()
        self.overlay.activateWindow()

        # Reset Result Widget
        rw, rh = 460, 580
        rx = fx + fw + 16
        ry = fy
        self.result_widget.is_docked_to_frame = True
        self.result_widget.is_fit_screen = False
        self.result_widget.btn_fit.setText("⤢ Fit Screen")
        self.result_widget.resize(rw, rh)
        self.result_widget.move(rx, ry)
        self.result_widget.show()
        self.result_widget.raise_()
        self.result_widget.activateWindow()

    def toggle_overlay_visibility(self):
        """Toggle entire overlay visibility with Alt + H."""
        if self.overlay.isVisible() or self.result_widget.isVisible():
            self.overlay.hide()
            self.result_widget.hide()
        else:
            # Check if windows are off-screen
            all_screens = QApplication.screens()
            rw_visible_on_any = any(s.geometry().intersects(self.result_widget.geometry()) for s in all_screens)
            ov_visible_on_any = any(s.geometry().intersects(self.overlay.geometry()) for s in all_screens)

            if not rw_visible_on_any or not ov_visible_on_any:
                self.reset_positions()
                return

            self.overlay.show()
            self.overlay.raise_()
            self.overlay.activateWindow()
            self.result_widget.show()
            self.result_widget.raise_()
            self.result_widget.activateWindow()

    def toggle_click_through(self):
        """Toggle click-through passthrough with Alt + C or UI buttons."""
        self.set_click_through(not self.overlay.is_click_through)

    def set_click_through(self, enabled: bool):
        """Sets click-through state on overlay and updates widgets."""
        self.overlay.set_click_through(enabled)
        self.result_widget.set_clickthrough_state(enabled)

    def on_solve_success(self, response_text: str):
        """Called when Gemini returns answer: displays result & auto-enables click-through."""
        self.result_widget.set_result(response_text)
        # Automatically enable click-through so user can immediately click their answers!
        self.set_click_through(True)

    def verify_startup_license(self):
        key = get_saved_license_key()
        if not key:
            self.prompt_license_activation("No active license found. Enter your License Key or Stripe purchase email.")
            return

        # Contact backend verification endpoint (allow up to 30s for Render cold start)
        try:
            url = f"{config.BACKEND_URL}/api/v1/verify"
            headers = {
                "X-License-Key": key,
                "X-Client-HWID": get_machine_id()
            }
            resp = requests.get(url, headers=headers, timeout=30)
            if resp.status_code == 200:
                data = resp.json()
                self.license_expires_at = data.get("expires_at")
                if hasattr(self, 'result_widget') and self.result_widget:
                    self.result_widget.set_license_expiration(self.license_expires_at)
            else:
                err_msg = resp.json().get("detail", "License is expired or invalid.")
                self.prompt_license_activation(err_msg)
        except Exception:
            # Server unreachable or offline warning
            pass

    def prompt_license_activation(self, reason_msg: str = ""):
        dialog = LicenseActivationDialog(reason_msg=reason_msg)
        if dialog.exec() != LicenseActivationDialog.DialogCode.Accepted:
            sys.exit(0)

    def process_capture(self, bbox: tuple[int, int, int, int], is_retry: bool = False):
        """Triggered when user clicks 'Analyze' or presses Alt + S."""
        self.last_bbox = bbox

        # Hide result_widget briefly if visible & overlapping capture box so it never covers question text
        from PyQt6.QtCore import QRect
        rw_was_hidden = False
        if self.result_widget.isVisible() and self.result_widget.geometry().intersects(QRect(*bbox)):
            self.result_widget.hide()
            QApplication.processEvents()
            rw_was_hidden = True

        try:
            _, img_bytes = capture_screen_region(bbox)
        except Exception as e:
            if rw_was_hidden:
                self.result_widget.show()
            self.result_widget.set_error(f"Screen capture failed: {str(e)}")
            return

        # Reset click-through & show loading panel AFTER clean pixels are captured
        if self.overlay.is_click_through:
            self.set_click_through(False)
        self.result_widget.position_next_to(self.overlay.geometry())
        self.result_widget.set_loading()

        # Safely cancel and detach previous background worker WITHOUT destroying running QThread
        if self.current_worker and self.current_worker.isRunning():
            old_worker = self.current_worker
            old_worker.cancel()
            for sig in (
                old_worker.started_analysis,
                old_worker.status_updated,
                old_worker.finished_analysis,
                old_worker.error_occurred,
                old_worker.license_required,
            ):
                try:
                    sig.disconnect()
                except Exception:
                    pass
            self.current_worker = None

        # Create worker thread for backend server API call; retain ref until finished
        is_tutor_active = getattr(self.result_widget, "is_tutor_mode", False)
        worker = GeminiSolverWorker(image_bytes=img_bytes, is_retry=is_retry, is_tutor=is_tutor_active, parent=self)
        self._workers.add(worker)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w))
        worker.status_updated.connect(self.result_widget.update_status)
        worker.finished_analysis.connect(self.on_solve_success)
        worker.error_occurred.connect(self.result_widget.set_error)
        worker.license_required.connect(self.handle_license_required)

        self.current_worker = worker
        worker.start()

    def _cleanup_worker(self, worker):
        self._workers.discard(worker)
        if self.current_worker is worker:
            self.current_worker = None
        worker.deleteLater()

    def process_retry(self):
        """Triggered when user clicks '🔄 Alt Answer' on ResultWidget."""
        if hasattr(self, 'last_bbox') and self.last_bbox:
            self.process_capture(self.last_bbox, is_retry=True)
        else:
            self.overlay.trigger_capture()

    def handle_license_required(self, reason_msg: str):
        self.result_widget.set_error(f"License Required: {reason_msg}")
        self.prompt_license_activation(reason_msg)

    def run(self):
        sys.exit(self.app.exec())

if __name__ == "__main__":
    app = OverlayApp()
    app.run()
