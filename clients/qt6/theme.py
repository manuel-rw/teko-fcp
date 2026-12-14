"""Adwaita / GNOME styling for the FCP Qt6 app.

Qt has no native Adwaita style, so we use the Fusion style with a QSS
stylesheet modelled on libadwaita (GNOME): rounded 6-8 px corners, the
#3584e4 accent blue, #fafafa window background (light) / #242424 (dark),
subtle borders, and a headerbar-like status bar.  The variant is picked
from the platform color scheme (light/dark).
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette, QColor
from PySide6.QtWidgets import QApplication, QStyleFactory

ACCENT = "#3584e4"
GREEN = "#2ec27e"
RED = "#e01b24"

_LIGHT = {
    "window": "#fafafa", "base": "#ffffff", "text": "#241f31",
    "button": "#f6f5f4", "button_hover": "#ebebeb", "button_pressed": "#deddda",
    "border": "#c7c6c4", "pane_border": "#d5d4d2", "disabled": "#9a9996",
    "tab": "#ebebeb", "header": "#ebebeb", "statusbar": "#ebebeb",
}
_DARK = {
    "window": "#242424", "base": "#1e1e1e", "text": "#ffffff",
    "button": "#383838", "button_hover": "#444444", "button_pressed": "#2e2e2e",
    "border": "#4a4a4a", "pane_border": "#3d3d3d", "disabled": "#7a7a7a",
    "tab": "#2e2e2e", "header": "#2e2e2e", "statusbar": "#2e2e2e",
}


def _qss(c: dict[str, str]) -> str:
    return f"""
* {{ font-family: "Cantarell", "Noto Sans", "Sans Serif"; color: {c['text']}; }}
QMainWindow, QDialog {{ background: {c['window']}; }}
QWidget {{ background: transparent; }}
QGroupBox {{
    background: {c['base']}; border: 1px solid {c['pane_border']};
    border-radius: 8px; margin-top: 14px; padding: 10px;
}}
QGroupBox::title {{
    subcontrol-origin: margin; subcontrol-position: top left;
    left: 12px; padding: 0 4px; color: {ACCENT}; font-weight: 600;
}}
QTabWidget::pane {{
    background: {c['base']}; border: 1px solid {c['pane_border']};
    border-radius: 8px; top: -1px;
}}
QTabBar::tab {{
    background: {c['tab']}; color: {c['text']}; padding: 8px 18px;
    border: 1px solid {c['pane_border']}; border-bottom: none;
    border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px;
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
    border-bottom: 1px solid {c['pane_border']}; padding: 6px; font-weight: 600;
}}
QTableWidget {{ gridline-color: {c['pane_border']}; }}
QProgressBar {{
    background: {c['base']}; border: 1px solid {c['border']};
    border-radius: 7px; text-align: center; height: 16px; color: {c['text']};
}}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 6px; }}
QStatusBar {{
    background: {c['statusbar']}; border-top: 1px solid {c['pane_border']};
    color: {c['text']};
}}
QLabel {{ background: transparent; }}
QToolTip {{ background: {c['base']}; color: {c['text']}; border: 1px solid {c['border']}; }}
"""


def apply_adwaita(app: QApplication) -> None:
    """Apply the Adwaita/GNOME look: Fusion style + palette + QSS."""
    app.setStyle(QStyleFactory.create("Fusion"))
    dark = app.styleHints().colorScheme() == Qt.ColorScheme.Dark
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
