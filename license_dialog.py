import json
import os
import threading
import webbrowser
import requests
from pathlib import Path
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QFrame, QMessageBox, QApplication
)

import config

USER_DATA_DIR = Path(os.getenv("APPDATA", Path.home())) / "GeminiSolver"
USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
LICENSE_CACHE_FILE = USER_DATA_DIR / "license.json"

import uuid
import hashlib
import platform

def get_machine_id() -> str:
    """Generates an anonymized hardware fingerprint hash for device locking."""
    raw = f"{platform.node()}-{uuid.getnode()}"
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]

def get_saved_license_key() -> str:
    if LICENSE_CACHE_FILE.exists():
        try:
            with open(LICENSE_CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("license_key", "")
        except Exception:
            return ""
    return ""

def save_license_key(key: str):
    data = {"license_key": key.strip()}
    with open(LICENSE_CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

class LicenseActivationDialog(QDialog):
    license_activated = pyqtSignal(str)

    def __init__(self, parent=None, reason_msg: str = ""):
        super().__init__(parent)
        self.setWindowTitle("AuraPass AI - License Activation")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.resize(470, 310)
        self.setStyleSheet("background-color: #0f172a;")

        self.reason_msg = reason_msg
        self._init_ui()
        # Wake up cloud backend in background while user types key or email
        threading.Thread(target=self._warmup_server, daemon=True).start()

    def _warmup_server(self):
        try:
            requests.get(f"{config.BACKEND_URL}/", timeout=25)
        except Exception:
            pass

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        card = QFrame(self)
        card.setStyleSheet("""
            QFrame {
                background-color: rgba(30, 41, 59, 0.9);
                border: 1px solid rgba(255, 255, 255, 0.12);
                border-radius: 12px;
            }
            QLabel {
                color: #e2e8f0;
                font-family: 'Segoe UI', sans-serif;
            }
            QLineEdit {
                background-color: #1e293b;
                color: #60a5fa;
                border: 1px solid #3b82f6;
                border-radius: 6px;
                padding: 10px 12px;
                font-family: monospace;
                font-size: 13px;
                font-weight: bold;
            }
            QPushButton#btn_activate {
                background-color: #2563eb;
                color: white;
                border: none;
                border-radius: 6px;
                padding: 9px 18px;
                font-weight: bold;
                font-size: 12px;
            }
            QPushButton#btn_activate:hover {
                background-color: #1d4ed8;
            }
            QPushButton#btn_portal {
                background-color: transparent;
                color: #38bdf8;
                border: none;
                font-size: 11px;
                text-align: left;
                padding: 0px;
            }
            QPushButton#btn_portal:hover {
                color: #7dd3fc;
                text-decoration: underline;
            }
        """)

        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(18, 18, 18, 18)
        c_layout.setSpacing(12)

        title = QLabel("Activate AuraPass AI (7-Day Pass)", card)
        title.setStyleSheet("font-size: 15px; font-weight: bold; color: #60a5fa;")

        sub_info = QLabel(
            "Enter your License Key (EXAM-XXXX-XXXX-XXXX) OR simply type the Stripe email you paid with:",
            card
        )
        sub_info.setWordWrap(True)
        sub_info.setStyleSheet("font-size: 11px; color: #cbd5e1;")

        if self.reason_msg:
            err_lbl = QLabel(self.reason_msg, card)
            err_lbl.setWordWrap(True)
            err_lbl.setStyleSheet("font-size: 11px; color: #fca5a5; font-weight: 600;")
            c_layout.addWidget(err_lbl)

        self.key_input = QLineEdit(card)
        self.key_input.setPlaceholderText("EXAM-XXXX-XXXX-XXXX  or  your@email.com")
        self.key_input.returnPressed.connect(self.verify_and_activate)

        # Pre-fill cached key if available
        cached_key = get_saved_license_key()
        if cached_key:
            self.key_input.setText(cached_key)

        self.btn_activate = QPushButton("Activate & Launch", card)
        self.btn_activate.setObjectName("btn_activate")
        self.btn_activate.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_activate.clicked.connect(self.verify_and_activate)

        btn_cancel = QPushButton("Exit", card)
        btn_cancel.setStyleSheet("background: transparent; color: #94a3b8; border: none; font-size: 12px;")
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.clicked.connect(self.reject)

        btn_portal = QPushButton("Buy Pass / Account Portal", card)
        btn_portal.setObjectName("btn_portal")
        btn_portal.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_portal.clicked.connect(lambda: webbrowser.open("https://aurapassoverlay.com/portal.html"))

        btn_layout = QHBoxLayout()
        btn_layout.addWidget(btn_portal)
        btn_layout.addStretch()
        btn_layout.addWidget(btn_cancel)
        btn_layout.addWidget(self.btn_activate)

        c_layout.addWidget(title)
        c_layout.addWidget(sub_info)
        c_layout.addWidget(self.key_input)
        c_layout.addLayout(btn_layout)

        layout.addWidget(card)

    def _lookup_key_by_email(self, email: str) -> str:
        """Looks up an active license key for a Stripe purchase email."""
        url = f"{config.BACKEND_URL}/api/v1/portal-lookup"
        resp = requests.post(url, json={"email": email}, timeout=35)
        if resp.status_code != 200:
            return ""
        data = resp.json()
        for lic in data.get("licenses", []):
            if lic.get("is_active", True) and not lic.get("is_expired", False):
                return lic.get("license_key", "")
        return ""

    def verify_and_activate(self):
        entry = self.key_input.text().strip()
        if not entry:
            QMessageBox.warning(self, "License Error", "Please enter your License Key or Stripe purchase email.")
            return

        self.btn_activate.setEnabled(False)
        self.btn_activate.setText("Activating...")
        QApplication.processEvents()

        try:
            key = entry
            # Allow activating directly with purchase email!
            if "@" in entry and "." in entry:
                found_key = self._lookup_key_by_email(entry)
                if not found_key:
                    QMessageBox.warning(
                        self,
                        "No Active Pass Found",
                        f"Could not find an active pass for {entry}.\n\n"
                        "If you just purchased, wait 10 seconds and click Activate again, or visit aurapassoverlay.com/portal.html."
                    )
                    return
                key = found_key
                self.key_input.setText(key)

            # Contact backend verification endpoint (long timeout for cold-start safety)
            url = f"{config.BACKEND_URL}/api/v1/verify"
            headers = {
                "X-License-Key": key,
                "X-Client-HWID": get_machine_id()
            }

            resp = requests.get(url, headers=headers, timeout=35)
            if resp.status_code == 200:
                data = resp.json()
                save_license_key(key)
                QMessageBox.information(
                    self,
                    "Subscription Active",
                    f"License Verified Successfully!\n\nKey: {key}\nEmail: {data.get('customer_email')}\nStatus: {data.get('message')}"
                )
                self.license_activated.emit(key)
                self.accept()
            else:
                try:
                    err_detail = resp.json().get("detail", "Invalid license key or expired subscription.")
                except Exception:
                    err_detail = f"Server returned HTTP {resp.status_code}"
                QMessageBox.critical(self, "Activation Failed", err_detail)
        except Exception as e:
            QMessageBox.critical(
                self,
                "Connection Error",
                f"Could not connect to License Server at {config.BACKEND_URL}.\nPlease wait 10 seconds and click Activate again.\n\nError: {str(e)}"
            )
        finally:
            self.btn_activate.setEnabled(True)
            self.btn_activate.setText("Activate & Launch")
