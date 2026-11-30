import sys
import re
import config
from PyQt6.QtCore import Qt, QRect, QPoint, pyqtSignal, QTimer, QEvent
from PyQt6.QtGui import QPainter, QColor, QPen, QFont, QCursor
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QFrame, QGraphicsDropShadowEffect, QApplication, QMessageBox,
    QScrollArea, QSizeGrip
)

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    GWL_EXSTYLE = -20
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_LAYERED = 0x00080000

    GetWindowLongPtr = getattr(user32, 'GetWindowLongPtrW', user32.GetWindowLongW)
    GetWindowLongPtr.argtypes = [wintypes.HWND, ctypes.c_int]
    GetWindowLongPtr.restype = ctypes.c_ssize_t

    SetWindowLongPtr = getattr(user32, 'SetWindowLongPtrW', user32.SetWindowLongW)
    SetWindowLongPtr.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    SetWindowLongPtr.restype = ctypes.c_ssize_t

    def win32_set_clickthrough(hwnd_int: int, enable: bool):
        try:
            hwnd = wintypes.HWND(hwnd_int)
            style = GetWindowLongPtr(hwnd, GWL_EXSTYLE)
            if enable:
                SetWindowLongPtr(hwnd, GWL_EXSTYLE, style | WS_EX_TRANSPARENT | WS_EX_LAYERED)
            else:
                SetWindowLongPtr(hwnd, GWL_EXSTYLE, style & ~WS_EX_TRANSPARENT)
        except Exception as e:
            print(f"[Warning] Could not set Win32 clickthrough style: {e}")
else:
    def win32_set_clickthrough(hwnd_int: int, enable: bool):
        pass

class ResizableOverlayFrame(QWidget):
    """
    Translucent, frameless overlay selection window that is movable and resizable.
    Allows capturing screen region coordinates for analysis.
    """
    capture_requested = pyqtSignal(tuple) # (left, top, width, height)
    clickthrough_toggled = pyqtSignal(bool)

    HANDLE_SIZE = 10

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumSize(200, 140)
        w, h = 520, 360
        screen = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else QRect(0, 0, 1920, 1080)
        init_x = screen.x() + max(40, (screen.width() - (w + 480)) // 2)
        init_y = screen.y() + max(40, (screen.height() - h) // 2)
        self.resize(w, h)
        self.move(init_x, init_y)

        self.is_click_through = False
        self._dragging = False
        self._resizing = False
        self._drag_start = QPoint()
        self._active_handle = None

        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(0)

        self.control_bar = QFrame(self)
        self.control_bar.setStyleSheet("""
            QFrame {
                background-color: rgba(15, 23, 42, 0.4);
                border: 1px solid rgba(255, 255, 255, 0.2);
                border-radius: 8px;
            }
            QLabel {
                color: #ffffff;
                font-family: 'Segoe UI', sans-serif;
                font-size: 12px;
                background: transparent;
            }
            QPushButton {
                background-color: rgba(59, 130, 246, 0.75);
                color: white;
                border: none;
                border-radius: 5px;
                padding: 4px 12px;
                font-weight: bold;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: rgba(37, 99, 235, 0.95);
            }
            QPushButton:pressed {
                background-color: #1d4ed8;
            }
        """)

        bar_layout = QHBoxLayout(self.control_bar)
        bar_layout.setContentsMargins(8, 4, 8, 4)

        self.title_lbl = QLabel("🎯 Selection Frame", self.control_bar)
        self.title_lbl.setStyleSheet("font-weight: bold; color: #93c5fd;")

        self.size_lbl = QLabel("", self.control_bar)
        self.size_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        self.update_size_label()

        hotkey_badge = QLabel("Alt+S (Solve) | Alt+C (Pass)", self.control_bar)
        hotkey_badge.setStyleSheet("background-color: rgba(59, 130, 246, 0.3); color: #bfdbfe; font-weight: bold; border-radius: 4px; padding: 2px 6px; font-size: 11px;")

        self.btn_clickthrough = QPushButton("🖱️ Pass: OFF", self.control_bar)
        self.btn_clickthrough.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clickthrough.setToolTip("Toggle click-through passthrough (Alt + C) to click directly into the browser underneath")
        self.btn_clickthrough.setStyleSheet("""
            QPushButton {
                background-color: rgba(100, 116, 139, 0.4);
                color: #cbd5e1;
                border-radius: 5px;
                padding: 4px 8px;
                font-weight: bold;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: rgba(148, 163, 184, 0.6);
                color: white;
            }
        """)
        self.btn_clickthrough.clicked.connect(self.toggle_click_through)

        btn_analyze = QPushButton("⚡ Analyze", self.control_bar)
        btn_analyze.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_analyze.clicked.connect(self.trigger_capture)

        btn_min = QPushButton("—", self.control_bar)
        btn_min.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_min.setStyleSheet("""
            QPushButton {
                background-color: rgba(100, 116, 139, 0.4);
                color: #cbd5e1;
                border-radius: 5px;
                padding: 4px 8px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: rgba(148, 163, 184, 0.6);
                color: white;
            }
        """)
        btn_min.clicked.connect(self.hide)

        btn_close = QPushButton("✕", self.control_bar)
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.setStyleSheet("""
            QPushButton {
                background-color: rgba(239, 68, 68, 0.4);
                color: #fca5a5;
                border-radius: 5px;
                padding: 4px 8px;
            }
            QPushButton:hover {
                background-color: #ef4444;
                color: white;
            }
        """)
        btn_close.clicked.connect(QApplication.instance().quit)

        bar_layout.addWidget(self.title_lbl)
        bar_layout.addWidget(self.size_lbl)
        bar_layout.addStretch()
        bar_layout.addWidget(hotkey_badge)
        bar_layout.addWidget(self.btn_clickthrough)
        bar_layout.addWidget(btn_analyze)
        bar_layout.addWidget(btn_min)
        bar_layout.addWidget(btn_close)

        main_layout.addWidget(self.control_bar)
        main_layout.addStretch()

    def set_click_through(self, enabled: bool):
        self.is_click_through = enabled
        
        # 1. Update OS-native click-through (Win32 WS_EX_TRANSPARENT / macOS Cocoa WindowTransparentForInput)
        try:
            win32_set_clickthrough(int(self.winId()), enabled)
        except Exception:
            pass

        if sys.platform == "darwin":
            try:
                self.setWindowFlag(Qt.WindowType.WindowTransparentForInput, enabled)
                self.show()
                self.raise_()
            except Exception:
                pass

        # 2. Update Qt mouse events attribute
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, enabled)

        # 3. Update UI styling
        if enabled:
            self.title_lbl.setText("🎯 Selection Frame [🖱️ CLICK-THROUGH ON]")
            self.title_lbl.setStyleSheet("font-weight: bold; color: #34d399;")
            self.btn_clickthrough.setText("🖱️ Pass: ON")
            self.btn_clickthrough.setStyleSheet("""
                QPushButton {
                    background-color: rgba(16, 185, 129, 0.85);
                    color: white;
                    border: 1px solid #10b981;
                    border-radius: 5px;
                    padding: 4px 8px;
                    font-weight: bold;
                    font-size: 11px;
                }
                QPushButton:hover {
                    background-color: rgba(5, 150, 105, 0.95);
                }
            """)
        else:
            self.title_lbl.setText("🎯 Selection Frame")
            self.title_lbl.setStyleSheet("font-weight: bold; color: #93c5fd;")
            self.btn_clickthrough.setText("🖱️ Pass: OFF")
            self.btn_clickthrough.setStyleSheet("""
                QPushButton {
                    background-color: rgba(100, 116, 139, 0.4);
                    color: #cbd5e1;
                    border-radius: 5px;
                    padding: 4px 8px;
                    font-weight: bold;
                    font-size: 11px;
                }
                QPushButton:hover {
                    background-color: rgba(148, 163, 184, 0.6);
                    color: white;
                }
            """)

        self.update()
        self.clickthrough_toggled.emit(enabled)

    def toggle_click_through(self):
        self.set_click_through(not self.is_click_through)

    def update_size_label(self):
        screen = self.screen() if self.screen() else QApplication.primaryScreen()
        dpr = screen.devicePixelRatio() if screen else 1.0
        w = int(self.width() * dpr)
        h = int(self.height() * dpr)
        self.size_lbl.setText(f"{w}×{h}px")

    def trigger_capture(self):
        # Briefly hide control bar during pixel grab so overlay UI elements never obscure underlying text
        self.control_bar.hide()
        self.repaint()
        QApplication.processEvents()

        pos = self.mapToGlobal(QPoint(0, 0))
        left = int(pos.x())
        top = int(pos.y())
        width = int(self.width())
        height = int(self.height())

        self.capture_requested.emit((left, top, width, height))

        # Re-show control bar
        self.control_bar.show()

    def get_handles(self) -> dict:
        w, h = self.width(), self.height()
        s = self.HANDLE_SIZE
        return {
            "top_left": QRect(0, 0, s, s),
            "top_right": QRect(w - s, 0, s, s),
            "bottom_left": QRect(0, h - s, s, s),
            "bottom_right": QRect(w - s, h - s, s, s),
            "top": QRect(s, 0, w - 2 * s, s),
            "bottom": QRect(s, h - s, w - 2 * s, s),
            "left": QRect(0, s, s, h - 2 * s),
            "right": QRect(w - s, s, s, h - 2 * s),
        }

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            handles = self.get_handles()
            
            for handle_name, rect in handles.items():
                if rect.contains(pos):
                    self._resizing = True
                    self._active_handle = handle_name
                    self._drag_start = event.globalPosition().toPoint()
                    return

            if not self.control_bar.geometry().contains(pos):
                self._dragging = True
                self._drag_start = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        handles = self.get_handles()

        if not self._resizing and not self._dragging:
            if handles["top_left"].contains(pos) or handles["bottom_right"].contains(pos):
                self.setCursor(QCursor(Qt.CursorShape.SizeFDiagCursor))
            elif handles["top_right"].contains(pos) or handles["bottom_left"].contains(pos):
                self.setCursor(QCursor(Qt.CursorShape.SizeBDiagCursor))
            elif handles["top"].contains(pos) or handles["bottom"].contains(pos):
                self.setCursor(QCursor(Qt.CursorShape.SizeVerCursor))
            elif handles["left"].contains(pos) or handles["right"].contains(pos):
                self.setCursor(QCursor(Qt.CursorShape.SizeHorCursor))
            else:
                self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))

        if self._dragging:
            self.move(event.globalPosition().toPoint() - self._drag_start)

        elif self._resizing and self._active_handle:
            global_pos = event.globalPosition().toPoint()
            geom = self.geometry()

            if "left" in self._active_handle:
                new_w = geom.right() - global_pos.x()
                if new_w >= self.minimumWidth():
                    geom.setLeft(global_pos.x())
            if "right" in self._active_handle:
                geom.setRight(global_pos.x())
            if "top" in self._active_handle:
                new_h = geom.bottom() - global_pos.y()
                if new_h >= self.minimumHeight():
                    geom.setTop(global_pos.y())
            if "bottom" in self._active_handle:
                geom.setBottom(global_pos.y())

            self.setGeometry(geom)
            self.update_size_label()

    def mouseReleaseEvent(self, event):
        self._dragging = False
        self._resizing = False
        self._active_handle = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_size_label()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect()
        if self.is_click_through:
            fill_color = QColor(16, 185, 129, 15)
            border_pen = QPen(QColor(16, 185, 129, 230), 2, Qt.PenStyle.DashLine)
            handle_color = QColor(52, 211, 153, 220)
        else:
            fill_color = QColor(59, 130, 246, 25)
            border_pen = QPen(QColor(59, 130, 246, 230), 2, Qt.PenStyle.DashLine)
            handle_color = QColor(96, 165, 250, 255)

        painter.fillRect(rect, fill_color)
        painter.setPen(border_pen)
        painter.drawRect(rect.adjusted(1, 1, -1, -1))

        painter.setBrush(handle_color)
        painter.setPen(Qt.PenStyle.NoPen)
        
        handles = self.get_handles()
        for name in ["top_left", "top_right", "bottom_left", "bottom_right"]:
            r = handles[name]
            painter.drawRoundedRect(r, 2, 2)


class ResultWidget(QWidget):
    """
    Floating, always-on-top result widget displaying multi-question answers, loading state, and error handling.
    """
    retry_requested = pyqtSignal()
    clickthrough_toggle_requested = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumSize(420, 260)
        w, h = 540, 620
        screen = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else QRect(0, 0, 1920, 1080)
        init_x = screen.x() + max(40, (screen.width() - (520 + 540)) // 2) + 536
        init_y = screen.y() + max(40, (screen.height() - h) // 2)
        self.resize(w, h)
        self.move(init_x, init_y)

        self.HANDLE_SIZE = 10
        self._drag_start = QPoint()
        self._dragging = False
        self._resizing = False
        self._active_handle = None
        self._initial_geom = QRect()
        self.is_docked_to_frame = True
        self.is_fit_screen = False
        self.pre_fit_geom = None

        self.setMouseTracking(True)
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)

        self.card = QFrame(self)
        self.card.setStyleSheet("""
            QFrame#card {
                background-color: rgba(15, 23, 42, 0.95);
                border: 1px solid rgba(255, 255, 255, 0.15);
                border-radius: 12px;
            }
        """)
        self.card.setObjectName("card")
        self.card.setMouseTracking(True)
        self.card.installEventFilter(self)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(14, 12, 14, 10)
        card_layout.setSpacing(8)

        # Header Frame with 2 Tiers to prevent text truncation
        self.header_frame = QFrame(self.card)
        self.header_frame.setStyleSheet("background: transparent;")
        header_vlayout = QVBoxLayout(self.header_frame)
        header_vlayout.setContentsMargins(0, 0, 0, 0)
        header_vlayout.setSpacing(6)

        # Tier 1: Branding, Status, License & Window Actions
        top_header_layout = QHBoxLayout()
        top_header_layout.setSpacing(6)

        title_lbl = QLabel("✨ AuraPass AI", self.header_frame)
        title_lbl.setStyleSheet("color: #60a5fa; font-size: 13px; font-weight: bold; font-family: 'Segoe UI';")

        self.status_pill = QLabel("Ready", self.header_frame)
        self.status_pill.setStyleSheet("""
            background-color: rgba(59, 130, 246, 0.15);
            color: #60a5fa;
            border-radius: 10px;
            padding: 2px 8px;
            font-size: 10px;
            font-weight: bold;
        """)

        self.timer_lbl = QLabel("⏳ 7d 0h", self.header_frame)
        self.timer_lbl.setStyleSheet("""
            background-color: rgba(52, 211, 153, 0.15);
            color: #34d399;
            border: 1px solid rgba(52, 211, 153, 0.3);
            border-radius: 10px;
            padding: 2px 8px;
            font-size: 10px;
            font-weight: bold;
        """)
        self.timer_lbl.setToolTip("Remaining subscription time before renewal")

        self.btn_monitor = QPushButton("🖥️ Screen 2", self.header_frame)
        self.btn_monitor.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_monitor.setStyleSheet("""
            QPushButton {
                background-color: rgba(99, 102, 241, 0.18);
                color: #a5b4fc;
                border: 1px solid rgba(99, 102, 241, 0.35);
                border-radius: 5px;
                padding: 3px 8px;
                font-size: 10px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #6366f1;
                color: white;
            }
        """)
        self.btn_monitor.setToolTip("Send panel to other monitor (instantly fits screen)")
        self.btn_monitor.clicked.connect(self.move_to_next_monitor)

        self.btn_fit = QPushButton("⤢ Fit Screen", self.header_frame)
        self.btn_fit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_fit.setStyleSheet("""
            QPushButton {
                background-color: rgba(148, 163, 184, 0.15);
                color: #94a3b8;
                border: 1px solid rgba(148, 163, 184, 0.3);
                border-radius: 5px;
                padding: 3px 8px;
                font-size: 10px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: rgba(59, 130, 246, 0.2);
                color: #93c5fd;
            }
        """)
        self.btn_fit.setToolTip("Fit / maximize panel on current monitor (toggle size)")
        self.btn_fit.clicked.connect(self.toggle_fit_screen)

        btn_min = QPushButton("—", self.header_frame)
        btn_min.setFixedSize(22, 22)
        btn_min.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_min.setStyleSheet("""
            QPushButton {
                background: transparent; color: #94a3b8; border: none; font-weight: bold; font-size: 13px;
            }
            QPushButton:hover { color: #ffffff; }
        """)
        btn_min.setToolTip("Minimize / Hide result panel")
        btn_min.clicked.connect(self.hide)

        btn_close = QPushButton("✕", self.header_frame)
        btn_close.setFixedSize(22, 22)
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.setStyleSheet("""
            QPushButton {
                background: transparent; color: #94a3b8; border: none; font-weight: bold; font-size: 12px;
            }
            QPushButton:hover { color: #fca5a5; }
        """)
        btn_close.setToolTip("Close result panel")
        btn_close.clicked.connect(self.hide)

        top_header_layout.addWidget(title_lbl)
        top_header_layout.addWidget(self.status_pill)
        top_header_layout.addWidget(self.timer_lbl)
        top_header_layout.addStretch()
        top_header_layout.addWidget(self.btn_monitor)
        top_header_layout.addWidget(self.btn_fit)
        top_header_layout.addWidget(btn_min)
        top_header_layout.addWidget(btn_close)

        # Tier 2: Action Toolbar (Pass Button, Retry Alt Answer, Tutor Mode)
        toolbar_layout = QHBoxLayout()
        toolbar_layout.setSpacing(8)

        self.btn_clickthrough = QPushButton("🖱️ Pass: OFF", self.header_frame)
        self.btn_clickthrough.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clickthrough.setStyleSheet("""
            QPushButton {
                background-color: rgba(148, 163, 184, 0.15);
                color: #94a3b8;
                border: 1px solid rgba(148, 163, 184, 0.3);
                border-radius: 5px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: rgba(16, 185, 129, 0.2);
                color: #34d399;
            }
        """)
        self.btn_clickthrough.setToolTip("Toggle Click-Through Passthrough on selection frame (Alt + C). When answers appear, click this to unlock frame for next question!")
        self.btn_clickthrough.clicked.connect(self.clickthrough_toggle_requested.emit)

        btn_retry = QPushButton("🔄 Alt Answer", self.header_frame)
        btn_retry.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_retry.setStyleSheet("""
            QPushButton {
                background-color: rgba(129, 140, 248, 0.2);
                color: #c7d2fe;
                border: 1px solid rgba(129, 140, 248, 0.4);
                border-radius: 5px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #6366f1;
                color: white;
            }
        """)
        btn_retry.setToolTip("Re-analyze question image with deep reasoning to evaluate alternative choices")
        btn_retry.clicked.connect(self.retry_requested.emit)

        self.is_tutor_mode = False
        self.btn_tutor = QPushButton("🎓 Tutor: OFF", self.header_frame)
        self.btn_tutor.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tutor.setStyleSheet("""
            QPushButton {
                background-color: rgba(148, 163, 184, 0.15);
                color: #94a3b8;
                border: 1px solid rgba(148, 163, 184, 0.3);
                border-radius: 5px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: rgba(16, 185, 129, 0.2);
                color: #34d399;
            }
        """)
        self.btn_tutor.setToolTip("Toggle Tutor Mode ON to receive detailed step-by-step reasoning breakdowns & math formulas")
        self.btn_tutor.clicked.connect(self.toggle_tutor_mode)

        toolbar_layout.addWidget(self.btn_clickthrough)
        toolbar_layout.addWidget(btn_retry)
        toolbar_layout.addWidget(self.btn_tutor)
        toolbar_layout.addStretch()

        header_vlayout.addLayout(top_header_layout)
        header_vlayout.addLayout(toolbar_layout)

        # Allow dragging the window from empty areas of header_frame
        self.header_frame.mousePressEvent = self._header_mouse_press
        self.header_frame.mouseMoveEvent = self._header_mouse_move
        self.header_frame.mouseReleaseEvent = self._header_mouse_release

        # Scroll Area for Multi-Question Results
        self.scroll_area = QScrollArea(self.card)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setStyleSheet("""
            QScrollArea {
                border: none;
                background: transparent;
            }
            QScrollBar:vertical {
                background: rgba(255, 255, 255, 0.05);
                width: 6px;
                border-radius: 3px;
            }
            QScrollBar::handle:vertical {
                background: rgba(255, 255, 255, 0.2);
                border-radius: 3px;
            }
        """)

        self.results_container = QWidget()
        self.results_container.setStyleSheet("background: transparent;")
        self.results_layout = QVBoxLayout(self.results_container)
        self.results_layout.setContentsMargins(0, 0, 0, 0)
        self.results_layout.setSpacing(8)

        self.scroll_area.setWidget(self.results_container)

        # Footer Bar with Buyer Tip & Corner Size Grip
        footer_frame = QFrame(self.card)
        footer_frame.setStyleSheet("background: transparent;")
        footer_layout = QHBoxLayout(footer_frame)
        footer_layout.setContentsMargins(2, 2, 0, 0)
        footer_layout.setSpacing(8)

        footer_hint = QLabel("💡 Click 'Pass' (Alt+C) to unlock frame • Drag edges or ↘ corner to resize", footer_frame)
        footer_hint.setStyleSheet("color: #64748b; font-size: 10px; font-family: 'Segoe UI';")
        footer_layout.addWidget(footer_hint, 1)

        self.size_grip = QSizeGrip(self)
        self.size_grip.setStyleSheet("""
            QSizeGrip {
                width: 16px;
                height: 16px;
                background-color: transparent;
            }
        """)
        footer_layout.addWidget(self.size_grip, 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)

        card_layout.addWidget(self.header_frame)
        card_layout.addWidget(self.scroll_area, 1)
        card_layout.addWidget(footer_frame)

        layout.addWidget(self.card)

        # Initial instructions view
        self.set_initial_state()

    def _header_mouse_press(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_start = QCursor.pos() - self.frameGeometry().topLeft()
            self.is_docked_to_frame = False
            self.is_fit_screen = False
            self.btn_fit.setText("⤢ Fit Screen")
            event.accept()

    def _header_mouse_move(self, event):
        if self._dragging:
            self.move(QCursor.pos() - self._drag_start)
            event.accept()

    def _header_mouse_release(self, event):
        self._dragging = False
        event.accept()

    def set_license_expiration(self, expires_at_iso: str):
        """Calculates remaining subscription time and updates timer badge."""
        if not expires_at_iso:
            return
        try:
            from datetime import datetime
            expires_at = datetime.fromisoformat(expires_at_iso)
            now = datetime.utcnow()
            diff = expires_at - now
            
            if diff.total_seconds() <= 0:
                self.timer_lbl.setText("⚠️ Expired")
                self.timer_lbl.setStyleSheet("""
                    background-color: rgba(239, 68, 68, 0.2);
                    color: #fca5a5; border: 1px solid rgba(239, 68, 68, 0.4);
                    border-radius: 10px; padding: 2px 8px; font-size: 10px; font-weight: bold;
                """)
            else:
                days = diff.days
                hours = int(diff.seconds // 3600)
                self.timer_lbl.setText(f"⏳ {days}d {hours}h left")
                self.timer_lbl.setStyleSheet("""
                    background-color: rgba(52, 211, 153, 0.15);
                    color: #34d399; border: 1px solid rgba(52, 211, 153, 0.3);
                    border-radius: 10px; padding: 2px 8px; font-size: 10px; font-weight: bold;
                """)
        except Exception:
            pass

    def toggle_tutor_mode(self):
        """Toggles Tutor Mode state between ON and OFF."""
        self.is_tutor_mode = not self.is_tutor_mode
        if self.is_tutor_mode:
            self.btn_tutor.setText("🎓 Tutor: ON")
            self.btn_tutor.setStyleSheet("""
                QPushButton {
                    background-color: rgba(16, 185, 129, 0.25);
                    color: #34d399;
                    border: 1px solid #10b981;
                    border-radius: 5px;
                    padding: 2px 8px;
                    font-size: 10px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: #10b981;
                    color: white;
                }
            """)
            self.status_pill.setText("Tutor Mode Active")
        else:
            self.btn_tutor.setText("🎓 Tutor: OFF")
            self.btn_tutor.setStyleSheet("""
                QPushButton {
                    background-color: rgba(148, 163, 184, 0.15);
                    color: #94a3b8;
                    border: 1px solid rgba(148, 163, 184, 0.3);
                    border-radius: 5px;
                    padding: 2px 8px;
                    font-size: 10px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: rgba(16, 185, 129, 0.2);
                    color: #34d399;
                }
            """)
            self.status_pill.setText("Ready (Alt+S / ⌥S)")

    def set_clickthrough_state(self, enabled: bool):
        if enabled:
            self.btn_clickthrough.setText("🖱️ Pass: ON (Unlock Frame)")
            self.btn_clickthrough.setStyleSheet("""
                QPushButton {
                    background-color: rgba(16, 185, 129, 0.35);
                    color: #a7f3d0;
                    border: 1px solid #10b981;
                    border-radius: 5px;
                    padding: 4px 10px;
                    font-size: 11px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: #10b981;
                    color: white;
                }
            """)
        else:
            self.btn_clickthrough.setText("🖱️ Pass: OFF")
            self.btn_clickthrough.setStyleSheet("""
                QPushButton {
                    background-color: rgba(148, 163, 184, 0.15);
                    color: #94a3b8;
                    border: 1px solid rgba(148, 163, 184, 0.3);
                    border-radius: 5px;
                    padding: 4px 10px;
                    font-size: 11px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: rgba(16, 185, 129, 0.2);
                    color: #34d399;
                }
            """)

    def clear_results(self):
        self.loading_txt_lbl = None
        while self.results_layout.count():
            item = self.results_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

    def set_initial_state(self):
        self.clear_results()
        self.status_pill.setText("Ready (Alt+S / ⌥S)")
        self.status_pill.setStyleSheet("""
            background-color: rgba(59, 130, 246, 0.15);
            color: #60a5fa; border-radius: 10px; padding: 2px 8px; font-size: 10px; font-weight: bold;
        """)
        
        guide_frame = QFrame()
        guide_frame.setStyleSheet("""
            QFrame {
                background-color: rgba(30, 41, 59, 0.6);
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 8px;
            }
        """)
        gf_layout = QVBoxLayout(guide_frame)
        gf_layout.setContentsMargins(12, 10, 12, 10)
        gf_layout.setSpacing(6)

        g_title = QLabel("📌 <b>Quick Start Guide for Buyers:</b>")
        g_title.setStyleSheet("color: #60a5fa; font-size: 12px; font-family: 'Segoe UI';")

        g_text = QLabel(
            "1. Position & resize the selection frame over the exam question.<br>"
            "2. Press <b>Alt + S</b> (or click <b>⚡ Analyze</b>) to solve.<br>"
            "3. Once answers appear, <b>Click-Through (Pass)</b> activates automatically so you can click test choices directly on screen.<br>"
            "4. ⚠️ <b>Important:</b> To resize or move the selection frame for the next question, click the top <b>[🖱️ Pass: ON]</b> button (or press <b>Alt + C</b>) to unlock edit mode!"
        )
        g_text.setWordWrap(True)
        g_text.setStyleSheet("color: #cbd5e1; font-size: 11px; line-height: 140%; font-family: 'Segoe UI';")

        g_tip = QLabel("💡 <i>Tip: Click <b>🖥️ Screen 2</b> to move this panel to your second monitor! Drag any border or ↘ corner to resize.</i>")
        g_tip.setWordWrap(True)
        g_tip.setStyleSheet("color: #94a3b8; font-size: 10px; font-family: 'Segoe UI';")

        gf_layout.addWidget(g_title)
        gf_layout.addWidget(g_text)
        gf_layout.addWidget(g_tip)
        self.results_layout.addWidget(guide_frame)

    def position_next_to(self, overlay_geom: QRect):
        """Positions result widget immediately to the right or bottom of the overlay frame if docked."""
        if not getattr(self, 'is_docked_to_frame', True):
            return

        cur_screen = self.screen() if self.screen() else QApplication.primaryScreen()
        screen = cur_screen.availableGeometry() if cur_screen else QRect(0, 0, 1920, 1080)
        
        target_x = overlay_geom.right() + 12
        target_y = overlay_geom.top()

        # If placing to the right overflows screen width, place to left or below
        if target_x + self.width() > screen.right() - 20:
            target_x = overlay_geom.left() - self.width() - 12
            if target_x < screen.left() + 20:
                target_x = overlay_geom.left()
                target_y = overlay_geom.bottom() + 12

        self.move(max(screen.left() + 10, target_x), max(screen.top() + 10, target_y))

    def set_loading(self):
        self.clear_results()
        self.show()
        self.raise_()
        self.activateWindow()

        self.status_pill.setText("Analyzing...")
        self.status_pill.setStyleSheet("""
            background-color: rgba(234, 179, 8, 0.2);
            color: #fde047; border-radius: 10px; padding: 2px 8px; font-size: 10px; font-weight: bold;
        """)

        loading_frame = QFrame()
        loading_frame.setStyleSheet("background-color: rgba(255, 255, 255, 0.04); border-radius: 8px;")
        l_layout = QHBoxLayout(loading_frame)
        l_layout.setContentsMargins(12, 12, 12, 12)

        icon_lbl = QLabel("⏳")
        icon_lbl.setStyleSheet("font-size: 24px;")

        self.loading_txt_lbl = QLabel(f"Reading question image & querying {config.PRIMARY_MODEL}...\nPlease wait...")
        self.loading_txt_lbl.setStyleSheet("color: #fde047; font-size: 12px; font-family: 'Segoe UI'; font-weight: 500;")
        self.loading_txt_lbl.setWordWrap(True)

        l_layout.addWidget(icon_lbl)
        l_layout.addWidget(self.loading_txt_lbl, 1)

        self.results_layout.addWidget(loading_frame)

    def update_status(self, message: str):
        """Dynamic status updates during retries and fallback model switches."""
        self.status_pill.setText("Analyzing...")
        self.status_pill.setStyleSheet("""
            background-color: rgba(234, 179, 8, 0.2);
            color: #fde047; border-radius: 10px; padding: 2px 8px; font-size: 10px; font-weight: bold;
        """)
        lbl = getattr(self, 'loading_txt_lbl', None)
        if lbl is not None:
            try:
                lbl.setText(f"{message}\nPlease wait...")
            except RuntimeError:
                self.loading_txt_lbl = None

    def set_result(self, response_text: str):
        self.clear_results()
        self.show()
        self.raise_()
        self.activateWindow()

        self.status_pill.setText("Done")
        self.status_pill.setStyleSheet("""
            background-color: rgba(34, 197, 94, 0.2);
            color: #4ade80; border-radius: 10px; padding: 2px 8px; font-size: 10px; font-weight: bold;
        """)

        lines = [line.strip() for line in response_text.strip().split("\n") if line.strip()]

        if not lines:
            self.set_error("Gemini returned empty text response.")
            return

        # Dynamically scale widget height if docked, respecting current active monitor
        if getattr(self, 'is_docked_to_frame', True):
            cur_s = QApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()
            screen_h = cur_s.availableGeometry().height() if cur_s else 1080
            target_h = max(380, min(140 + len(lines) * 56, screen_h - 120))
            self.resize(self.width(), target_h)

        # Passthrough guidance banner
        pass_banner = QFrame()
        pass_banner.setStyleSheet("""
            QFrame {
                background-color: rgba(16, 185, 129, 0.18);
                border: 1px solid rgba(16, 185, 129, 0.5);
                border-radius: 8px;
            }
            QLabel {
                font-family: 'Segoe UI';
            }
        """)
        pb_layout = QVBoxLayout(pass_banner)
        pb_layout.setContentsMargins(10, 8, 10, 8)
        pb_layout.setSpacing(4)

        pb_title = QLabel("🎯 <b>Click-Through Mode Active</b> — Click answers directly on screen!", pass_banner)
        pb_title.setStyleSheet("color: #34d399; font-size: 11px; font-weight: bold;")

        pb_desc = QLabel("⚠️ <b>To resize or move the overlay frame for the next question:</b> Click top <b>[🖱️ Pass: ON (Unlock Frame)]</b> button or press <b>Alt + C</b>.", pass_banner)
        pb_desc.setWordWrap(True)
        pb_desc.setStyleSheet("color: #a7f3d0; font-size: 11px; font-weight: 500;")

        pb_layout.addWidget(pb_title)
        pb_layout.addWidget(pb_desc)
        self.results_layout.addWidget(pass_banner)

        for line in lines:
            row_frame = QFrame()
            row_frame.setStyleSheet("""
                QFrame {
                    background-color: rgba(30, 41, 59, 0.7);
                    border: 1px solid rgba(255, 255, 255, 0.08);
                    border-radius: 8px;
                }
            """)
            r_layout = QHBoxLayout(row_frame)
            r_layout.setContentsMargins(8, 6, 8, 6)
            r_layout.setSpacing(10)

            # Match patterns like "#1: A - Explanation" or "A - Explanation" or "#2: B"
            q_num_match = re.match(r"^#?(\d+)?[\:\.]?\s*([A-E])\b\s*[-:\s]*(.*)", line, re.IGNORECASE)

            if q_num_match:
                q_num = q_num_match.group(1) or "1"
                ans_letter = q_num_match.group(2).upper()
                explanation = q_num_match.group(3).strip()

                badge = QLabel(f"#{q_num}: {ans_letter}")
                badge.setFixedSize(58, 34)
                badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
                badge.setStyleSheet("""
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #10b981, stop:1 #047857);
                    color: white;
                    font-size: 14px;
                    font-weight: bold;
                    border-radius: 6px;
                """)

                exp_lbl = QLabel(explanation if explanation else "Correct option selected.")
                exp_lbl.setWordWrap(True)
                exp_lbl.setStyleSheet("color: #e2e8f0; font-size: 12px; font-family: 'Segoe UI'; font-weight: 500;")

                r_layout.addWidget(badge)
                r_layout.addWidget(exp_lbl, 1)
            else:
                txt_lbl = QLabel(line)
                txt_lbl.setWordWrap(True)
                txt_lbl.setStyleSheet("color: #e2e8f0; font-size: 12px; font-family: 'Segoe UI';")
                r_layout.addWidget(txt_lbl, 1)

            self.results_layout.addWidget(row_frame)

        self.results_layout.addStretch()

    def set_error(self, message: str):
        self.clear_results()
        self.show()
        self.raise_()
        self.activateWindow()

        self.status_pill.setText("Error")
        self.status_pill.setStyleSheet("""
            background-color: rgba(239, 68, 68, 0.2);
            color: #fca5a5; border-radius: 10px; padding: 2px 8px; font-size: 10px; font-weight: bold;
        """)

        err_frame = QFrame()
        err_frame.setStyleSheet("background-color: rgba(239, 68, 68, 0.15); border: 1px solid rgba(239, 68, 68, 0.3); border-radius: 8px;")
        e_layout = QHBoxLayout(err_frame)
        e_layout.setContentsMargins(10, 10, 10, 10)

        icon_lbl = QLabel("⚠️")
        icon_lbl.setStyleSheet("font-size: 22px;")

        err_lbl = QLabel(message)
        err_lbl.setWordWrap(True)
        err_lbl.setStyleSheet("color: #fca5a5; font-size: 12px; font-family: 'Segoe UI'; font-weight: 600;")

        e_layout.addWidget(icon_lbl)
        e_layout.addWidget(err_lbl, 1)

        self.results_layout.addWidget(err_frame)

        # Trigger visible Pop-up Alert dialog so user is immediately notified
        msg_box = QMessageBox(self)
        msg_box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        msg_box.setIcon(QMessageBox.Icon.Critical)
        msg_box.setWindowTitle("Gemini Overlay Error")
        msg_box.setText("An error occurred during analysis:")
        msg_box.setInformativeText(message)
        msg_box.setStandardButtons(QMessageBox.StandardButton.Ok)
        msg_box.show()

    def get_handles(self) -> dict:
        w, h = self.width(), self.height()
        s = self.HANDLE_SIZE
        return {
            "top_left": QRect(0, 0, s, s),
            "top_right": QRect(w - s, 0, s, s),
            "bottom_left": QRect(0, h - s, s, s),
            "bottom_right": QRect(w - s, h - s, s, s),
            "top": QRect(s, 0, w - 2 * s, s),
            "bottom": QRect(s, h - s, w - 2 * s, s),
            "left": QRect(0, s, s, h - 2 * s),
            "right": QRect(w - s, s, s, h - 2 * s),
        }

    def toggle_fit_screen(self):
        """Fits or restores result panel to the current active monitor."""
        if not self.is_fit_screen:
            self.pre_fit_geom = self.geometry()
            center_pt = self.geometry().center()
            cur_screen = QApplication.screenAt(center_pt) or self.screen() or QApplication.primaryScreen()
            avail = cur_screen.availableGeometry()
            
            # 16px margins for a clean floating dashboard appearance
            pad_x = 16
            pad_y = 16
            self.setGeometry(
                avail.x() + pad_x,
                avail.y() + pad_y,
                avail.width() - (pad_x * 2),
                avail.height() - (pad_y * 2)
            )
            self.btn_fit.setText("⤡ Restore")
            self.btn_fit.setStyleSheet("""
                QPushButton {
                    background-color: rgba(59, 130, 246, 0.35);
                    color: #bfdbfe;
                    border: 1px solid #3b82f6;
                    border-radius: 5px;
                    padding: 3px 8px;
                    font-size: 10px;
                    font-weight: bold;
                }
            """)
            self.is_fit_screen = True
            self.is_docked_to_frame = False
        else:
            if hasattr(self, 'pre_fit_geom') and self.pre_fit_geom:
                self.setGeometry(self.pre_fit_geom)
            else:
                self.resize(540, 620)
            self.btn_fit.setText("⤢ Fit Screen")
            self.btn_fit.setStyleSheet("""
                QPushButton {
                    background-color: rgba(148, 163, 184, 0.15);
                    color: #94a3b8;
                    border: 1px solid rgba(148, 163, 184, 0.3);
                    border-radius: 5px;
                    padding: 3px 8px;
                    font-size: 10px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: rgba(59, 130, 246, 0.2);
                    color: #93c5fd;
                }
            """)
            self.is_fit_screen = False

    def move_to_next_monitor(self):
        """Safely moves ResultWidget to the other monitor and fits screen dimensions."""
        screens = QApplication.screens()
        if len(screens) < 2:
            return

        center_pt = self.geometry().center()
        cur_screen = QApplication.screenAt(center_pt) or self.screen() or QApplication.primaryScreen()

        cur_idx = 0
        for i, s in enumerate(screens):
            if s == cur_screen or s.name() == cur_screen.name():
                cur_idx = i
                break

        next_idx = (cur_idx + 1) % len(screens)
        target_screen = screens[next_idx]
        avail = target_screen.availableGeometry()

        # If vertical monitor (height > width), expand height to fit all questions comfortably
        if avail.height() > avail.width():
            new_w = min(max(self.width(), 620), avail.width() - 40)
            new_h = avail.height() - 80
            new_x = avail.x() + (avail.width() - new_w) // 2
            new_y = avail.y() + 30
        else:
            new_w = min(self.width(), avail.width() - 40)
            new_h = min(self.height(), avail.height() - 60)
            new_x = avail.x() + (avail.width() - new_w) // 2
            new_y = avail.y() + (avail.height() - new_h) // 2

        self.setGeometry(new_x, new_y, new_w, new_h)
        self.is_docked_to_frame = False
        self.is_fit_screen = False
        self.btn_fit.setText("⤢ Fit Screen")

        dest_num = (next_idx + 1) % len(screens) + 1
        self.btn_monitor.setText(f"🖥️ Screen {dest_num}")

    def _perform_resize(self, cur_pos: QPoint):
        delta_x = cur_pos.x() - self._drag_start.x()
        delta_y = cur_pos.y() - self._drag_start.y()
        geom = QRect(self._initial_geom)

        if "left" in self._active_handle:
            new_w = geom.width() - delta_x
            if new_w >= self.minimumWidth():
                geom.setLeft(geom.left() + delta_x)
        if "right" in self._active_handle:
            new_w = geom.width() + delta_x
            if new_w >= self.minimumWidth():
                geom.setRight(geom.right() + delta_x)
        if "top" in self._active_handle:
            new_h = geom.height() - delta_y
            if new_h >= self.minimumHeight():
                geom.setTop(geom.top() + delta_y)
        if "bottom" in self._active_handle:
            new_h = geom.height() + delta_y
            if new_h >= self.minimumHeight():
                geom.setBottom(geom.bottom() + delta_y)

        self.setGeometry(geom)

    def eventFilter(self, obj, event):
        if obj == self.card:
            t = event.type()
            if t in (QEvent.Type.MouseMove, QEvent.Type.HoverMove):
                if self._dragging:
                    self.move(QCursor.pos() - self._drag_start)
                    return True
                elif self._resizing and self._active_handle:
                    self._perform_resize(QCursor.pos())
                    return True
                else:
                    pos = event.position().toPoint()
                    cw, ch = self.card.width(), self.card.height()
                    b = 10
                    on_l = pos.x() <= b
                    on_r = pos.x() >= cw - b
                    on_t = pos.y() <= b
                    on_b = pos.y() >= ch - b
                    if (on_t and on_l) or (on_b and on_r):
                        self.setCursor(QCursor(Qt.CursorShape.SizeFDiagCursor))
                    elif (on_t and on_r) or (on_b and on_l):
                        self.setCursor(QCursor(Qt.CursorShape.SizeBDiagCursor))
                    elif on_t or on_b:
                        self.setCursor(QCursor(Qt.CursorShape.SizeVerCursor))
                    elif on_l or on_r:
                        self.setCursor(QCursor(Qt.CursorShape.SizeHorCursor))
                    else:
                        self.setCursor(QCursor(Qt.CursorShape.ArrowCursor))

            elif t == QEvent.Type.MouseButtonPress:
                if event.button() == Qt.MouseButton.LeftButton:
                    pos = event.position().toPoint()
                    cw, ch = self.card.width(), self.card.height()
                    b = 10
                    on_l = pos.x() <= b
                    on_r = pos.x() >= cw - b
                    on_t = pos.y() <= b
                    on_b = pos.y() >= ch - b
                    if on_l or on_r or on_t or on_b:
                        self._resizing = True
                        h_parts = []
                        if on_l: h_parts.append("left")
                        if on_r: h_parts.append("right")
                        if on_t: h_parts.append("top")
                        if on_b: h_parts.append("bottom")
                        self._active_handle = "_".join(h_parts)
                        self._drag_start = QCursor.pos()
                        self._initial_geom = self.geometry()
                        self.is_docked_to_frame = False
                        self.is_fit_screen = False
                        self.btn_fit.setText("⤢ Fit Screen")
                        return True

            elif t == QEvent.Type.MouseButtonRelease:
                if self._resizing or self._dragging:
                    self._resizing = False
                    self._dragging = False
                    self._active_handle = None
                    return True

        return super().eventFilter(obj, event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            handles = self.get_handles()
            
            for handle_name, rect in handles.items():
                if rect.contains(pos):
                    self._resizing = True
                    self._active_handle = handle_name
                    self._drag_start = QCursor.pos()
                    self._initial_geom = self.geometry()
                    self.is_docked_to_frame = False
                    self.is_fit_screen = False
                    self.btn_fit.setText("⤢ Fit Screen")
                    return

            self._dragging = True
            self._drag_start = QCursor.pos() - self.frameGeometry().topLeft()
            self.is_docked_to_frame = False
            self.is_fit_screen = False
            self.btn_fit.setText("⤢ Fit Screen")

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        handles = self.get_handles()

        if not self._resizing and not self._dragging:
            if handles["top_left"].contains(pos) or handles["bottom_right"].contains(pos):
                self.setCursor(QCursor(Qt.CursorShape.SizeFDiagCursor))
            elif handles["top_right"].contains(pos) or handles["bottom_left"].contains(pos):
                self.setCursor(QCursor(Qt.CursorShape.SizeBDiagCursor))
            elif handles["top"].contains(pos) or handles["bottom"].contains(pos):
                self.setCursor(QCursor(Qt.CursorShape.SizeVerCursor))
            elif handles["left"].contains(pos) or handles["right"].contains(pos):
                self.setCursor(QCursor(Qt.CursorShape.SizeHorCursor))
            else:
                self.setCursor(QCursor(Qt.CursorShape.ArrowCursor))

        if self._dragging:
            cur_pos = QCursor.pos()
            self.move(cur_pos - self._drag_start)

        elif self._resizing and self._active_handle:
            self._perform_resize(QCursor.pos())

    def mouseReleaseEvent(self, event):
        self._dragging = False
        self._resizing = False
        self._active_handle = None
