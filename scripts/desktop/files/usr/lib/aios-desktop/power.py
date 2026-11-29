#!/usr/bin/python3
"""Меню выключения ИИ-ОС: выключить, перезагрузить, выйти из сеанса (через локальный API aiosd)."""
import os
import subprocess
import sys

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout

sys.path.insert(0, "/usr/lib/aios-desktop")
import aioskit as K  # noqa: E402

RU = K.lang() == "ru"


def act(kind):
    if kind == "logout":
        subprocess.Popen(["labwc", "--exit"])
    else:
        K.api("/api/power", {"action": kind}, timeout=10)
    QApplication.quit()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("aios-power")
    app.setDesktopFileName("aios-power")
    K.apply_style(app)
    d = QDialog()
    d.setWindowTitle("ИИ-ОС" if RU else "AI-OS")
    d.setObjectName("Root")
    v = QVBoxLayout(d)
    v.setContentsMargins(28, 24, 28, 24)
    t = QLabel("Завершение работы" if RU else "Power")
    t.setObjectName("H1")
    t.setAlignment(Qt.AlignCenter)
    v.addWidget(t)
    s = QLabel(f"{os.environ.get('USER', '')}@{os.uname().nodename}")
    s.setObjectName("Muted")
    s.setAlignment(Qt.AlignCenter)
    v.addWidget(s)
    v.addSpacing(14)
    row = QHBoxLayout()
    row.setSpacing(14)
    for kind, icon, ru, en in (("poweroff", "system-shutdown", "Выключить", "Shut down"),
                               ("reboot", "system-reboot", "Перезагрузить", "Restart"),
                               ("logout", "system-log-out", "Выйти", "Log out")):
        b = QToolButton()
        b.setIcon(QIcon.fromTheme(icon))
        b.setIconSize(QSize(48, 48))
        b.setText(ru if RU else en)
        b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        b.setFixedSize(QSize(140, 120))
        b.setStyleSheet(f"QToolButton {{ background: {K.C['surface']}; border: 1px solid {K.C['border']}; border-radius: 16px;"
                        f" font-weight: 600; padding: 10px; }} QToolButton:hover {{ background: #283559; border-color: "
                        f"{K.C['accent2']}; }}")
        b.clicked.connect(lambda _=False, k=kind: act(k))
        row.addWidget(b)
    v.addLayout(row)
    v.addSpacing(10)
    c = QPushButton("Отмена" if RU else "Cancel")
    c.setObjectName("Ghost")
    c.clicked.connect(d.reject)
    v.addWidget(c, 0, Qt.AlignCenter)
    d.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
