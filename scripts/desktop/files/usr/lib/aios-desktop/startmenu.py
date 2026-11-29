#!/usr/bin/python3
"""Меню «Пуск» ИИ-ОС: поиск, закреплённые, недавние, все приложения по категориям, питание.

Окно без рамки aios-start у левого нижнего угла (правило labwc в setup.py), открывается кнопкой на панели и
клавишей Super; закрывается Esc, повторным нажатием и потерей фокуса. Закреплённые и недавние —
~/.config/aios/menu.json.
"""
import json
import os
import shutil
import subprocess
import sys

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QApplication, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QToolButton, QVBoxLayout, QWidget)

sys.path.insert(0, "/usr/lib/aios-desktop")
# aios-run (русификация) подставляет язык сеанса; без него — прямой запуск
RUN = ["aios-run"] if shutil.which("aios-run") else []
import aioskit as K  # noqa: E402
import appindex  # noqa: E402
import start_menu_model as SM  # noqa: E402

STATE = os.path.expanduser("~/.config/aios/menu.json")
DEFAULT_PINS = ["aios-chat", "pcmanfm-qt", "qterminal", "aios-editor", "aios-settings", "lximage-qt"]
TX = {"ru": dict(search="Поиск приложений", pinned="Закреплённые", recent="Недавние", all="Все приложения",
                 pin="Закрепить", unpin="Открепить", power="Выключение", nothing="Ничего не найдено"),
      "en": dict(search="Search apps", pinned="Pinned", recent="Recent", all="All apps", pin="Pin", unpin="Unpin",
                 power="Power", nothing="Nothing found")}
GROUP_EN = {"internet": "Internet", "office": "Office", "graphics": "Graphics", "media": "Multimedia",
            "dev": "Development", "system": "System", "utils": "Accessories", "other": "Other"}


def load_state():
    try:
        d = json.load(open(STATE, encoding="utf-8"))
        return d.get("pins", DEFAULT_PINS), SM.RecentApps.from_json(json.dumps(d.get("recent", [])))
    except (OSError, ValueError, SM.MenuError, AttributeError):
        return list(DEFAULT_PINS), SM.RecentApps()


class Menu(QWidget):
    def __init__(self, lang: str):
        super().__init__()
        self.lang, self.t = lang, TX[lang]
        self.setWindowTitle("ИИ-ОС" if lang == "ru" else "AI-OS")
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        self.setObjectName("Root")
        self.setFixedSize(600, 640)
        self.apps = appindex.load_apps(lang)
        self.pins, self.recent = load_state()
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 18, 18, 14)
        v.setSpacing(10)
        self.q = QLineEdit()
        self.q.setPlaceholderText("🔍 " + self.t["search"])
        self.q.textChanged.connect(self.refresh)
        self.q.returnPressed.connect(self.launch_first)
        v.addWidget(self.q)
        self.pin_lbl = QLabel(self.t["pinned"])
        self.pin_lbl.setObjectName("H2")
        v.addWidget(self.pin_lbl)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        v.addWidget(self.grid_host)
        self.list_lbl = QLabel(self.t["all"])
        self.list_lbl.setObjectName("H2")
        v.addWidget(self.list_lbl)
        self.lst = QListWidget()
        self.lst.setIconSize(QSize(24, 24))
        self.lst.setStyleSheet("QListWidget{background:transparent;border:none;}"
                               "QListWidget::item{padding:3px 8px;margin:0;min-height:30px;}")
        self.lst.itemActivated.connect(lambda it: self.launch(it.data(Qt.UserRole)))
        self.lst.itemClicked.connect(lambda it: self.launch(it.data(Qt.UserRole)))
        v.addWidget(self.lst, 1)
        bottom = QHBoxLayout()
        user = QLabel(f"👤 {os.environ.get('USER', '')}")
        user.setObjectName("Muted")
        bottom.addWidget(user, 1)
        pw = QPushButton(QIcon.fromTheme("system-shutdown"), self.t["power"])
        pw.clicked.connect(lambda: self.run(["aios-power"]))
        bottom.addWidget(pw)
        v.addLayout(bottom)
        self.refresh("")

    def icon(self, app_id):
        name = (self.apps.get(app_id) or {}).get("icon") or "application-x-executable"
        return QIcon(name) if name.startswith("/") else QIcon.fromTheme(name, QIcon.fromTheme("application-x-executable"))

    def refresh(self, text):
        text = text.strip()
        searching = bool(text)
        for w in (self.pin_lbl, self.grid_host):
            w.setVisible(not searching)
        while self.grid.count():
            self.grid.takeAt(0).widget().deleteLater()
        if not searching:
            for i, app_id in enumerate([p for p in self.pins if p in self.apps][:12]):
                b = QToolButton()
                b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
                b.setIcon(self.icon(app_id))
                b.setIconSize(QSize(40, 40))
                b.setText(self.apps[app_id]["name"])
                b.setFixedSize(QSize(130, 86))
                b.setAutoRaise(True)
                b.clicked.connect(lambda _=False, a=app_id: self.launch(a))
                self.grid.addWidget(b, i // 4, i % 4)
        self.lst.clear()
        if searching:
            self.list_lbl.setText(self.t["search"])
            ids = SM.search(text, self.apps)
            for app_id in ids:
                self.add_item(app_id)
            if not ids:
                self.lst.addItem(QListWidgetItem(self.t["nothing"]))
            return
        recent = [r for r in self.recent.items() if r in self.apps][:4]
        if recent:
            self.header(self.t["recent"])
            for app_id in recent:
                self.add_item(app_id)
        self.list_lbl.setText(self.t["all"])
        for g in SM.build_menu(self.apps):
            self.header(g["title"] if self.lang == "ru" else GROUP_EN.get(g["id"], g["title"]))
            for app_id in g["apps"]:
                self.add_item(app_id)

    def header(self, text):
        it = QListWidgetItem(text)
        it.setFlags(Qt.NoItemFlags)
        f = it.font()
        f.setBold(True)
        it.setFont(f)
        self.lst.addItem(it)

    def add_item(self, app_id):
        a = self.apps[app_id]
        it = QListWidgetItem(self.icon(app_id), a["name"] + (f"  —  {a['generic']}" if a.get("generic") else ""))
        it.setData(Qt.UserRole, app_id)
        self.lst.addItem(it)

    def launch_first(self):
        ids = SM.search(self.q.text(), self.apps)
        if ids:
            self.launch(ids[0])

    def launch(self, app_id):
        if not app_id or app_id not in self.apps:
            return
        try:
            self.run(appindex.argv(self.apps[app_id]))
        except SM.MenuError:
            return
        self.recent.launch(app_id)
        try:
            os.makedirs(os.path.dirname(STATE), exist_ok=True)
            json.dump({"pins": self.pins, "recent": self.recent.items()}, open(STATE, "w", encoding="utf-8"))
        except OSError:
            pass

    def run(self, argv):
        subprocess.Popen([*RUN, *argv], start_new_session=True, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        self.close()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(e)

    def changeEvent(self, e):  # потеря фокуса — закрыть, как обычное меню
        if e.type() == e.Type.ActivationChange and not self.isActiveWindow() and self.isVisible():
            self.close()
        super().changeEvent(e)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("aios-start")
    app.setDesktopFileName("aios-start")
    inst = K.SingleInstance("aios-start")
    if inst.send_existing("toggle"):
        return 0
    K.apply_style(app)
    m = Menu("en" if K.lang() == "en" else "ru")
    inst.message.connect(lambda _m: m.close())  # повторное нажатие кнопки/Super закрывает меню
    inst.listen()
    m.show()
    m.q.setFocus()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
