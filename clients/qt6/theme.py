"""Adwaita / GNOME 50 styling for the FCP Qt6 app.

Qt has no native Adwaita style, so we use the Fusion style with a QSS
stylesheet whose colors come from the official libadwaita CSS variables
(GNOME 50 era, https://gnome.pages.gitlab.gnome.org/libadwaita/doc/main/css-variables.html):

  light: window #fafafb, view/card #ffffff, headerbar #ffffff, sidebar #ebebed,
         fg rgb(0 0 6 / 80%), accent blue #3584e4, destructive #e01b24,
         success #2ec27e, warning #e5a50a, borders rgb(0 0 6 / 7-12%)
  dark:  window #222226, view #1d1d20, headerbar/sidebar #2e2e32, fg #ffffff,
         accent #3584e4 (standalone #81d0ff), destructive #c01c28,
         success #26a269, warning #cd9309

The light/dark variant is picked from the platform color scheme.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette, QColor
from PySide6.QtWidgets import QApplication, QStyleFactory

ACCENT = "#3584e4"
GREEN = "#2ec27e"
RED = "#e01b24"

_LIGHT = {
    "window": "#fafafb", "base": "#ffffff", "headerbar": "#ffffff",
    "sidebar": "#ebebed", "text": "rgba(0, 0, 6, 0.8)",
    "button": "#ffffff", "button_hover": "#f0f0f2", "button_pressed": "#e4e4e8",
    "border": "rgba(0, 0, 6, 0.12)", "shade": "rgba(0, 0, 6, 0.07)",
    "tab": "#ebebed", "header": "#f0f0f2", "disabled": "rgba(0, 0, 6, 0.4)",
    "accent_text": "#1c71d8",
}
_DARK = {
    "window": "#222226", "base": "#1d1d20", "headerbar": "#2e2e32",
    "sidebar": "#2e2e32", "text": "#ffffff",
    "button": "#2e2e32", "button_hover": "#3a3a3f", "button_pressed": "#26262a",
    "border": "rgba(0, 0, 6, 0.36)", "shade": "rgba(0, 0, 6, 0.36)",
    "tab": "#2e2e32", "header": "#2e2e32", "disabled": "rgba(255, 255, 255, 0.4)",
    "accent_text": "#81d0ff",
}


def _qss(c: dict[str, str]) -> str:
    return f"""
* {{ font-family: "Cantarell", "Noto Sans", "Sans Serif"; color: {c['text']}; }}
QMainWindow, QDialog, QTabWidget, #qt_tabwidget_stackedwidget {{
    background: {c['window']};
}}
QGroupBox {{
    background: {c['base']}; border: 1px solid {c['border']};
    border-radius: 8px; margin-top: 14px; padding: 10px;
}}
QGroupBox::title {{
    subcontrol-origin: margin; subcontrol-position: top left;
    left: 12px; padding: 0 4px; color: {c['accent_text']}; font-weight: 600;
}}
QTabWidget::pane {{
    background: {c['base']}; border: 1px solid {c['border']};
    border-radius: 8px; top: -1px;
}}
QTabBar {{
    background: {c['headerbar']}; border-bottom: 1px solid {c['shade']};
}}
QTabBar::tab {{
    background: transparent; color: {c['text']}; padding: 8px 18px;
    border: none; border-top-left-radius: 6px; border-top-right-radius: 6px;
    margin-right: 2px;
}}
QTabBar::tab:selected {{ background: {c['base']}; font-weight: 600; }}
QTabBar::tab:hover:!selected {{ background: {c['button_hover']}; }}
QPushButton {{
    background: {c['button']}; border: 1px solid {c['border']};
    border-radius: 6px; padding: 6px 16px; color: {c['text']};
}}
QPushButton:hover {{ background: {c['button_hover']}; }}
QPushButton:pressed {{ background: {c['button_pressed']}; }}
QPushButton:disabled {{ color: {c['disabled']}; background: {c['button']}; }}
QPushButton:checked {{ background: {ACCENT}; color: #ffffff; border-color: {ACCENT}; }}
QLineEdit, QSpinBox, QPlainTextEdit, QTableWidget, QComboBox {{
    background: {c['base']}; border: 1px solid {c['border']};
    border-radius: 6px; padding: 5px 8px; color: {c['text']};
    selection-background-color: {ACCENT}; selection-color: #ffffff;
}}
QLineEdit:focus, QSpinBox:focus, QPlainTextEdit:focus, QTableWidget:focus, QComboBox:focus {{
    border: 1px solid {ACCENT};
}}
QLineEdit:disabled {{ color: {c['disabled']}; background: {c['button']}; }}
QHeaderView::section {{
    background: {c['header']}; color: {c['text']}; border: none;
    border-bottom: 1px solid {c['border']}; padding: 6px; font-weight: 600;
}}
QTableWidget {{ gridline-color: {c['shade']}; }}
QProgressBar {{
    background: {c['base']}; border: 1px solid {c['border']};
    border-radius: 7px; text-align: center; height: 16px; color: {c['text']};
}}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 6px; }}
QStatusBar {{
    background: {c['headerbar']}; border-top: 1px solid {c['shade']};
    color: {c['text']};
}}
QStatusBar QPushButton {{
    background: transparent; border: none; border-radius: 6px;
    padding: 2px 10px; font-weight: 600;
}}
QStatusBar QPushButton:hover {{ background: {c['button_hover']}; }}
QLabel {{ background: transparent; }}
QToolTip {{ background: {c['base']}; color: {c['text']}; border: 1px solid {c['border']}; }}
QDialogButtonBox QPushButton {{ min-width: 80px; }}
"""


def _gnome_dark() -> bool | None:
    """Ask GNOME (gsettings) for the color scheme; None if unavailable."""
    import subprocess
    try:
        out = subprocess.run(
            ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
            capture_output=True, text=True, timeout=3)
        if out.returncode == 0 and out.stdout.strip():
            return "dark" in out.stdout.lower()
    except Exception:
        pass
    return None


def detect_dark(app: QApplication) -> bool:
    """Detect dark mode: Qt color scheme, then GNOME gsettings, then palette."""
    scheme = app.styleHints().colorScheme()
    if scheme == Qt.ColorScheme.Dark:
        return True
    if scheme == Qt.ColorScheme.Unknown:
        gnome = _gnome_dark()
        if gnome is not None:
            return gnome
        return app.palette().color(QPalette.ColorRole.Window).lightness() < 128
    return False


def apply_adwaita(app: QApplication) -> None:
    """Apply the Adwaita/GNOME 50 look: Fusion style + palette + QSS."""
    app.setStyle(QStyleFactory.create("Fusion"))
    dark = detect_dark(app)
    c = _DARK if dark else _LIGHT
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(c["window"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(c["base"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(c["button"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(c["disabled"]))
    app.setPalette(palette)
    app.setStyleSheet(_qss(c))
    try:
        app.styleHints().colorSchemeChanged.connect(lambda _scheme: apply_adwaita(app))
    except RuntimeError:
        pass
