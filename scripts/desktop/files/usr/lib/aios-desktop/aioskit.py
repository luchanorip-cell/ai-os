"""Общие части приложений ИИ-ОС на Qt: стиль, язык, локальный API aiosd, один экземпляр окна."""
import json
import os
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPalette
from PySide6.QtNetwork import QLocalServer, QLocalSocket

API = os.environ.get("AIOS_API", "http://127.0.0.1:9080")
C = dict(bg="#0b1020", win="#121a2e", surface="#141b31", alt="#1a2440", raised="#202b4a", border="#2a3658",
         border2="#34406a", text="#e8ecf8", muted="#94a3c4", faint="#5d6886", accent="#6366f1", accent2="#8b5cf6",
         cyan="#22d3ee", ok="#34d399", warn="#fbbf24", err="#f87171")

QSS = f"""
* {{ font-family: Inter, 'DejaVu Sans'; }}
QWidget {{ color: {C['text']}; }}
QMainWindow, QDialog, #Root {{ background: {C['win']}; }}
QToolTip {{ background: {C['alt']}; color: {C['text']}; border: 1px solid {C['border']}; padding: 6px; border-radius: 6px; }}
QLabel#Muted {{ color: {C['muted']}; }}
QLabel#H1 {{ font-size: 20pt; font-weight: 700; }}
QLabel#H2 {{ font-size: 13pt; font-weight: 650; }}
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox {{
  background: {C['bg']}; border: 1px solid {C['border2']}; border-radius: 10px; padding: 8px 10px;
  selection-background-color: {C['accent']}; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus {{ border: 1px solid {C['accent2']}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox QAbstractItemView {{ background: {C['surface']}; border: 1px solid {C['border']}; selection-background-color: {C['accent']}; padding: 4px; }}
QPushButton {{ background: {C['raised']}; border: 1px solid {C['border2']}; border-radius: 10px; padding: 8px 16px; font-weight: 600; }}
QPushButton:hover {{ background: #283559; border-color: #46548a; }}
QPushButton:pressed {{ background: #1a2440; }}
QPushButton:disabled {{ color: {C['faint']}; }}
QPushButton#Primary {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {C['accent2']}, stop:1 {C['accent']}); border: none; color: white; }}
QPushButton#Primary:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #9d74f8, stop:1 #7577f5); }}
QPushButton#Ghost {{ background: transparent; border: 1px solid transparent; }}
QPushButton#Ghost:hover {{ background: rgba(255,255,255,0.07); }}
QPushButton#Chip {{ background: rgba(99,102,241,0.12); border: 1px solid rgba(139,92,246,0.35); border-radius: 15px; padding: 7px 14px; font-weight: 500; }}
QPushButton#Chip:hover {{ background: rgba(99,102,241,0.25); }}
QRadioButton, QCheckBox {{ spacing: 10px; padding: 4px; }}
QRadioButton::indicator, QCheckBox::indicator {{ width: 18px; height: 18px; }}
QRadioButton::indicator {{ border-radius: 10px; border: 2px solid {C['border2']}; background: {C['bg']}; }}
QRadioButton::indicator:hover {{ border-color: {C['accent2']}; }}
QRadioButton::indicator:checked {{ border: 5px solid {C['accent2']}; background: white; }}
QCheckBox::indicator {{ border-radius: 5px; border: 2px solid {C['border2']}; background: {C['bg']}; }}
QCheckBox::indicator:checked {{ border: 2px solid {C['accent2']}; background: {C['accent']}; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ padding: 10px 12px; border-radius: 10px; margin: 2px 4px; }}
QListWidget::item:hover {{ background: rgba(255,255,255,0.05); }}
QListWidget::item:selected {{ background: rgba(99,102,241,0.30); color: white; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {C['border2']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {C['border2']}; border-radius: 4px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QFrame#Card {{ background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 14px; }}
QFrame#Sidebar {{ background: #0f1526; border-right: 1px solid {C['border']}; }}
QMenuBar {{ background: {C['win']}; }} QMenuBar::item:selected {{ background: {C['raised']}; border-radius: 6px; }}
QMenu {{ background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 6px; }} QMenu::item:selected {{ background: {C['accent']}; }}
QStatusBar {{ background: #0f1526; color: {C['muted']}; }}
QTabWidget::pane {{ border: none; }} QTabBar::tab {{ background: transparent; padding: 8px 14px; color: {C['muted']}; }}
QTabBar::tab:selected {{ color: white; border-bottom: 2px solid {C['accent2']}; }}
"""


def apply_style(app) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in ((QPalette.Window, C["win"]), (QPalette.WindowText, C["text"]), (QPalette.Base, C["bg"]),
                      (QPalette.AlternateBase, C["alt"]), (QPalette.Text, C["text"]), (QPalette.Button, C["raised"]),
                      (QPalette.ButtonText, C["text"]), (QPalette.Highlight, C["accent"]),
                      (QPalette.HighlightedText, "#ffffff"), (QPalette.ToolTipBase, C["alt"]),
                      (QPalette.ToolTipText, C["text"]), (QPalette.PlaceholderText, C["faint"]),
                      (QPalette.Link, "#8fb2ff")):
        pal.setColor(role, QColor(col))
    app.setPalette(pal)
    app.setFont(QFont("Inter", 10))
    app.setStyleSheet(QSS)
    if not QIcon.themeName():
        QIcon.setThemeName("Papirus-Dark")


def mono_font(size: int = 11) -> QFont:
    f = QFont("JetBrains Mono", size)
    f.setStyleHint(QFont.Monospace)
    return f


def mark_session(name: str) -> None:
    """Отметка старта сеанса «имя uptime» в /run/aios/session-events (для /perf)."""
    try:
        up = open("/proc/uptime").read().split()[0]
        with open("/run/aios/session-events", "a") as f:
            f.write(f"{name} {up}\n")
    except OSError:
        pass


def api(path: str, body=None, timeout: float = 900):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode()
            try:
                return json.loads(raw)
            except ValueError:
                return {"text": raw}
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read().decode() or "{}") | {"http_status": exc.code}
        except ValueError:
            return {"error": f"HTTP {exc.code}"}


def lang() -> str:
    try:
        return api("/api/status", timeout=3).get("lang", "ru")
    except Exception:  # noqa: BLE001
        l = os.environ.get("LANG", "ru")
        return "en" if l.startswith("en") else "ru"


class SingleInstance(QObject):
    """Один экземпляр окна на пользователя: повторный запуск передаёт команду (show/toggle) уже работающему."""
    message = Signal(str)

    def __init__(self, name: str):
        super().__init__()
        self.name = f"{name}-{os.getuid()}"
        self.server = None

    def send_existing(self, msg: str) -> bool:
        s = QLocalSocket()
        s.connectToServer(self.name)
        if not s.waitForConnected(300):
            return False
        s.write(msg.encode())
        s.flush()
        s.waitForBytesWritten(300)
        s.disconnectFromServer()
        return True

    def listen(self) -> None:
        QLocalServer.removeServer(self.name)
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._conn)
        self.server.listen(self.name)

    def _conn(self) -> None:
        c = self.server.nextPendingConnection()
        c.waitForReadyRead(300)
        self.message.emit(bytes(c.readAll()).decode() or "show")
        c.disconnectFromServer()


def elide_label(text: str = "", object_name: str = ""):
    """QLabel с обрезкой «…»: не задаёт минимальную ширину окна (длинный текст не растягивает окно)."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel, QSizePolicy

    class ElideLabel(QLabel):
        def __init__(self, t):
            super().__init__()
            self._full = ""
            self.setTextFormat(Qt.PlainText)
            self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            self.setMinimumWidth(0)
            self.setText(t)

        def setText(self, t):  # noqa: N802
            self._full = str(t)
            self.setToolTip(self._full)
            self._apply()

        def fullText(self):  # noqa: N802
            return self._full

        def _apply(self):
            QLabel.setText(self, self.fontMetrics().elidedText(self._full, Qt.ElideRight, max(0, self.width() - 2)))

        def resizeEvent(self, e):  # noqa: N802
            super().resizeEvent(e)
            self._apply()

        def minimumSizeHint(self):  # noqa: N802
            h = super().minimumSizeHint()
            h.setWidth(0)
            return h

    lb = ElideLabel(text)
    if object_name:
        lb.setObjectName(object_name)
    return lb
