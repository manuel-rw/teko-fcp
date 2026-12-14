#!/usr/bin/env python3
"""FCP Qt6 desktop app (Linux) - single app for Host A and Host B.

Run from this directory:
    pip install -r requirements.txt
    python main.py

The app reuses the core library from the repository root (../../fcp).
Server tab = Host B (approves incoming transfers in a dialog window).
Client tab = Host A (authenticate, list remote files, send a file).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # repo root: fcp package

from PySide6.QtWidgets import QApplication

from main_window import MainWindow
from theme import apply_adwaita


def main() -> int:
    app = QApplication(sys.argv)
    apply_adwaita(app)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
