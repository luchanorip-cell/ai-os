#!/usr/bin/python3
"""Окно чата ИИ-ОС на Qt (PySide6): чат с ИИ, вызовы инструментов, язык ru/en, настройки «Модель».

Работает поверх локального API aiosd (http://127.0.0.1:9080, локальные клиенты без токена).
"""
import json
import sys
import threading
import urllib.request

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMainWindow, QMessageBox, QPushButton, QTextBrowser, QVBoxLayout, QWidget)

API = "http://127.0.0.1:9080"
TEXT = {
    "ru": {"title": "ИИ-ОС — чат", "send": "Отправить", "ph": "Спросите ИИ или попросите что-то сделать…",
           "model": "Модель…", "who": "Кто ты?", "you": "Вы", "ai": "ИИ-ОС", "wait": "думаю…",
           "settings": "Настройки модели", "choice": "Модель", "url": "URL API", "token": "Токен", "name": "Имя модели",
           "save": "Сохранить", "small": "Qwen3-8B (встроенная)", "next": "Qwen3-Next-80B (встроенная, докачка)",
           "custom": "Своя модель по URL"},
    "en": {"title": "AI-OS — chat", "send": "Send", "ph": "Ask the AI or tell it what to do…",
           "model": "Model…", "who": "Who are you?", "you": "You", "ai": "AI-OS", "wait": "thinking…",
           "settings": "Model settings", "choice": "Model", "url": "API URL", "token": "Token", "name": "Model name",
           "save": "Save", "small": "Qwen3-8B (built-in)", "next": "Qwen3-Next-80B (built-in, download)",
           "custom": "Custom API by URL"},
}


def api(path, body=None, timeout=900):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


class Bus(QObject):
    reply = Signal(dict)


class Settings(QDialog):
    def __init__(self, t, parent=None):
        super().__init__(parent)
        self.t = t
        self.setWindowTitle(t["settings"])
        lay = QFormLayout(self)
        self.choice = QComboBox()
        for key in ("small", "next", "custom"):
            self.choice.addItem(t[key], key)
        self.url, self.token, self.name = QLineEdit(), QLineEdit(), QLineEdit()
        self.token.setEchoMode(QLineEdit.Password)
        self.url.setPlaceholderText("https://host:port/v1")
        lay.addRow(t["choice"], self.choice)
        lay.addRow(t["url"], self.url)
        lay.addRow(t["token"], self.token)
        lay.addRow(t["name"], self.name)
        btn = QPushButton(t["save"])
        btn.clicked.connect(self.save)
        lay.addRow(btn)
        try:
            st = api("/api/status", timeout=5)
            idx = {"small": 0, "next": 1, "custom": 2}.get(st.get("model_choice"), 0)
            self.choice.setCurrentIndex(idx)
        except Exception:  # noqa: BLE001
            pass

    def save(self):
        form = {"choice": self.choice.currentData()}
        if form["choice"] == "custom":
            form |= {"url": self.url.text().strip(), "token": self.token.text(), "model": self.name.text().strip() or None}
        try:
            res = api("/api/model", form, timeout=120)
        except urllib.error.HTTPError as exc:
            res = json.loads(exc.read().decode() or "{}")
        except Exception as exc:  # noqa: BLE001
            res = {"message": str(exc)}
        self.token.clear()
        QMessageBox.information(self, self.t["settings"], res.get("message") or json.dumps(res.get("errors"), ensure_ascii=False))
        self.accept()


class Chat(QMainWindow):
    def __init__(self):
        super().__init__()
        try:
            self.lang = api("/api/status", timeout=5).get("lang", "ru")
        except Exception:  # noqa: BLE001
            self.lang = "ru"
        self.bus = Bus()
        self.bus.reply.connect(self.on_reply)
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        self.status = QLabel()
        self.lang_btn = QPushButton()
        self.lang_btn.clicked.connect(self.toggle_lang)
        self.model_btn = QPushButton()
        self.model_btn.clicked.connect(lambda: Settings(self.t, self).exec())
        self.who_btn = QPushButton()
        self.who_btn.clicked.connect(lambda: self.send("/who"))
        top.addWidget(self.status, 1)
        for b in (self.who_btn, self.model_btn, self.lang_btn):
            top.addWidget(b)
        v.addLayout(top)
        self.view = QTextBrowser()
        self.view.setFont(QFont("Inter", 11))
        v.addWidget(self.view, 1)
        row = QHBoxLayout()
        self.inp = QLineEdit()
        self.inp.returnPressed.connect(lambda: self.send(self.inp.text()))
        self.btn = QPushButton()
        self.btn.clicked.connect(lambda: self.send(self.inp.text()))
        row.addWidget(self.inp, 1)
        row.addWidget(self.btn)
        v.addLayout(row)
        self.setCentralWidget(w)
        self.resize(900, 640)
        self.retranslate()
        self.refresh_status()
        self.seen = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(2000)
        self.inp.setFocus()

    def poll(self):
        """Общая лента aiosd: реплики из веб-чата, API и этого окна (без дублей)."""
        try:
            ents = api(f"/api/transcript?since={self.seen}", timeout=5).get("entries", [])
        except Exception:  # noqa: BLE001
            return
        for e in ents:
            self.seen = max(self.seen, e["n"])
            if e["role"] == "user":
                self.add(self.t["you"], e["text"], "#60a5fa")
            else:
                self.show_reply({"reply": None if e.get("error") else e["text"], "error": e["text"],
                                 "tool_calls": e.get("tool_calls"), "speed": e.get("speed")})
        if ents:
            self.refresh_status()

    @property
    def t(self):
        return TEXT.get(self.lang, TEXT["ru"])

    def retranslate(self):
        self.setWindowTitle(self.t["title"])
        self.btn.setText(self.t["send"])
        self.inp.setPlaceholderText(self.t["ph"])
        self.model_btn.setText(self.t["model"])
        self.who_btn.setText(self.t["who"])
        self.lang_btn.setText("EN" if self.lang == "ru" else "RU")

    def refresh_status(self):
        try:
            st = api("/api/status", timeout=5)
            m = ", ".join(st.get("models") or []) or st.get("engine_backend")
            ok = "●" if st.get("model_connected") else "○"
            self.status.setText(f"{ok} {m}  ·  {st.get('memory', {}).get('MemAvailable_MiB', '?')} MiB free")
        except Exception as exc:  # noqa: BLE001
            self.status.setText(f"aiosd: {exc}")

    def toggle_lang(self):
        self.lang = "en" if self.lang == "ru" else "ru"
        try:
            api("/api/lang", {"lang": self.lang}, timeout=10)
        except Exception:  # noqa: BLE001
            pass
        self.retranslate()

    def add(self, who, text, color):
        esc = text.replace("&", "&amp;").replace("<", "&lt;").replace("\n", "<br>")
        self.view.append(f"<p><b style='color:{color}'>{who}:</b> {esc}</p>")

    def send(self, text):
        text = text.strip()
        if not text:
            return
        self.inp.clear()
        self.view.append(f"<i style='color:#94a3b8'>{self.t['wait']}</i>")
        self.btn.setEnabled(False)
        threading.Thread(target=self.worker, args=(text,), daemon=True).start()

    def worker(self, text):
        try:
            res = api("/chat", {"message": text})
        except urllib.error.HTTPError as exc:
            res = json.loads(exc.read().decode() or "{}")
        except Exception as exc:  # noqa: BLE001
            res = {"error": f"aiosd: {exc}", "local": True}
        self.bus.reply.emit(res)

    def on_reply(self, res):  # сам ответ придёт через ленту (poll)
        self.btn.setEnabled(True)
        if res.get("local"):  # aiosd недоступен — в ленте этого не будет
            self.add(self.t["ai"], res.get("error", "?"), "#f87171")
        self.poll()

    def show_reply(self, res):
        for c in res.get("tool_calls") or []:
            self.add("⚙ " + c.get("tool", "?"), json.dumps(c.get("args"), ensure_ascii=False) + " → " +
                     str(c.get("result", ""))[:600], "#facc15")
        if res.get("reply"):
            sp = res.get("speed") or {}
            tail = f"\n[{sp.get('gen_tok_s')} tok/s]" if sp.get("gen_tok_s") else ""
            self.add(self.t["ai"], res["reply"] + tail, "#4ade80")
        else:
            self.add(self.t["ai"], res.get("error", "?"), "#f87171")
        self.refresh_status()


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet("QWidget { background: #111827; color: #e5e7eb; } QLineEdit, QTextBrowser, QComboBox "
                      "{ background: #1b2434; border: 1px solid #667894; border-radius: 6px; padding: 6px; }"
                      " QPushButton { background: #253149; border-radius: 6px; padding: 6px 12px; }")
    if "--settings" in sys.argv:
        Settings(TEXT["ru"]).exec()
        return 0
    win = Chat()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
