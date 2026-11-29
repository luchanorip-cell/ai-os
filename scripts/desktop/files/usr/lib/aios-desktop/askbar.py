#!/usr/bin/python3
"""Строка ввода на рабочем столе ИИ-ОС: спросить ИИ, запустить приложение, остановить ответ.

Окно без рамки aios-askbar у верхнего края по центру, под всеми окнами (правило labwc в setup.py).
Enter: вопрос/команда → правая панель ассистента (aios-chat --panel --send=…); «открой …» → приложение;
«стоп» → /api/stop. ↑/↓ — история (общая с прошлых запусков), Esc — очистить.
"""
import json
import os
import re
import shutil
import subprocess
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QWidget

sys.path.insert(0, "/usr/lib/aios-desktop")
# aios-run (русификация) подставляет язык сеанса; без него — прямой запуск
RUN = ["aios-run"] if shutil.which("aios-run") else []
import aioskit as K  # noqa: E402
import appindex  # noqa: E402
import askbar_logic as AB  # noqa: E402

# кодовое слово владельца не сохраняется в истории ввода (та же форма, что в aios.owner)
OWNER_RE = re.compile(r"(?:/owner|/владелец|owner\s*:|владелец\s*:)[ \t]+(\S+)", re.IGNORECASE)
OWNER_SUB = {"off", "выкл", "выход", "status", "статус"}


def has_owner_word(text: str) -> bool:
    return any(m.group(1).lower() not in OWNER_SUB for m in OWNER_RE.finditer(text or ""))

HIST = os.path.expanduser("~/.config/aios/askbar-history.json")
PH = {"ru": "Спросите ИИ или скажите «открой калькулятор»…  (Enter)",
      "en": "Ask AI or say “open calculator”…  (Enter)"}


def run(argv):
    subprocess.Popen([*RUN, *argv], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class AskBar(QWidget):
    def __init__(self, lang: str):
        super().__init__()
        self.lang = lang
        self.setWindowTitle("ИИ-ОС" if lang == "ru" else "AI-OS")
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        try:
            items = json.load(open(HIST, encoding="utf-8"))
        except (OSError, ValueError):
            items = []
        self.hist = AB.History([x for x in items if isinstance(x, str)])
        frame = QFrame(self)
        frame.setObjectName("AskBar")
        frame.setStyleSheet("#AskBar{background:rgba(20,27,49,235);border:1px solid #2b3556;border-radius:24px;}"
                            "QLineEdit{background:transparent;border:none;font-size:13pt;color:#e8ecf8;}")
        h = QHBoxLayout(frame)
        h.setContentsMargins(18, 6, 18, 6)
        ic = QLabel()
        ic.setPixmap(QIcon("/usr/share/aios/brand/logo.svg").pixmap(26, 26))
        h.addWidget(ic)
        self.inp = QLineEdit()
        self.inp.setPlaceholderText(PH[lang])
        self.inp.returnPressed.connect(self.submit)
        h.addWidget(self.inp, 1)
        out = QHBoxLayout(self)
        out.setContentsMargins(0, 0, 0, 0)
        out.addWidget(frame)
        g = AB.askbar_geometry(*self.screen_size())
        self.setFixedSize(g["w"], g["h"] + 4)

    def screen_size(self):
        scr = QApplication.primaryScreen()
        return (scr.geometry().width(), scr.geometry().height()) if scr else (1280, 800)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Up:
            self.inp.setText(self.hist.prev(self.inp.text()))
        elif e.key() == Qt.Key_Down:
            self.inp.setText(self.hist.next())
        elif e.key() == Qt.Key_Escape:
            self.inp.clear()
        else:
            super().keyPressEvent(e)

    def submit(self):
        text = self.inp.text()
        try:
            c = AB.classify(text)
        except AB.AskError:
            self.inp.setText(text[:AB.MAX_LEN])
            return
        if not has_owner_word(text):
            self.hist.add(text)
        try:
            os.makedirs(os.path.dirname(HIST), exist_ok=True)
            json.dump(self.hist.items(), open(HIST, "w", encoding="utf-8"), ensure_ascii=False)
        except OSError:
            pass
        r = AB.route(c["kind"])
        if r["target"] == "launcher":
            apps = appindex.load_apps(self.lang)
            ids = AB.match_apps(c["payload"], appindex.for_askbar(apps), limit=1)
            if ids:
                run(appindex.argv(apps[ids[0]]))
                self.inp.clear()
                return
            r = AB.route("ask")
            c = {"kind": "ask", "payload": text.strip()}
        if r["target"] == "stop":
            try:
                K.api("/api/stop", {}, timeout=5)
            except Exception:  # noqa: BLE001
                pass
        elif r["target"] == "aiosd":
            run(["aios-chat", "--panel", f"--send={c['payload']}"])
        self.inp.clear()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("aios-askbar")
    app.setDesktopFileName("aios-askbar")
    inst = K.SingleInstance("aios-askbar")
    if inst.send_existing("show"):
        return 0
    K.apply_style(app)
    w = AskBar("en" if K.lang() == "en" else "ru")
    inst.message.connect(lambda m: (w.show(), w.raise_(), w.activateWindow(), w.inp.setFocus()))
    inst.listen()
    w.show()
    QTimer.singleShot(0, lambda: K.mark_session("askbar"))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
