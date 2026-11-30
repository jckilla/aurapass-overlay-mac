import config
from PyQt6.QtCore import QObject, pyqtSignal
from pynput import keyboard

class GlobalHotkeyListener(QObject):
    hotkey_triggered = pyqtSignal()
    toggle_hotkey_triggered = pyqtSignal()
    clickthrough_hotkey_triggered = pyqtSignal()
    reset_hotkey_triggered = pyqtSignal()

    def __init__(self, hotkey_str: str = config.GLOBAL_HOTKEY, toggle_hotkey_str: str = "<alt>+h", clickthrough_hotkey_str: str = "<alt>+c", reset_hotkey_str: str = "<alt>+r"):
        super().__init__()
        self.hotkey_str = hotkey_str
        self.toggle_hotkey_str = toggle_hotkey_str
        self.clickthrough_hotkey_str = clickthrough_hotkey_str
        self.reset_hotkey_str = reset_hotkey_str
        self._listener = None

    def start(self):
        """Starts background listener thread for global hotkey."""
        try:
            hotkeys = {
                self.hotkey_str: self._on_triggered,
                self.toggle_hotkey_str: self._on_toggle_triggered,
                self.clickthrough_hotkey_str: self._on_clickthrough_triggered,
                self.reset_hotkey_str: self._on_reset_triggered
            }
            self._listener = keyboard.GlobalHotKeys(hotkeys)
            self._listener.daemon = True
            self._listener.start()
        except Exception as e:
            print(f"[Warning] Could not register global hotkey ({self.hotkey_str}): {e}")

    def _on_triggered(self):
        self.hotkey_triggered.emit()

    def _on_toggle_triggered(self):
        self.toggle_hotkey_triggered.emit()

    def _on_clickthrough_triggered(self):
        self.clickthrough_hotkey_triggered.emit()

    def _on_reset_triggered(self):
        self.reset_hotkey_triggered.emit()

    def stop(self):
        if self._listener:
            try:
                self._listener.stop()
            except Exception:
                pass
