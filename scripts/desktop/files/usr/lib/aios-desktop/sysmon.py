#!/usr/bin/python3
"""Виджет системных показателей на рабочем столе ИИ-ОС: ЦП, память, диск (сеть, время работы — по выбору).
Окно без рамки aios-sysmon-<угол> под всеми окнами (правила labwc в setup.py). Настройки — ~/.config/aios/sysmon.json
(включает и настраивает инструмент модели desktop_widget или «Настройки»); enabled=false — виджет закрывается."""
import os
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QFrame, QGridLayout, QLabel, QProgressBar, QVBoxLayout, QWidget

sys.path.insert(0, "/usr/lib/aios-desktop")
import aioskit as K  # noqa: E402
import sysmon_logic as SL  # noqa: E402


class SysMon(QWidget):
    def __init__(self, cfg: dict, lang: str):
        super().__init__()
        self.cfg, self.lang = cfg, lang
        self.setWindowTitle("ИИ-ОС — показатели" if lang == "ru" else "AI-OS — system monitor")
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        box = QFrame(self)
        box.setObjectName("SysMon")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(box)
        self.grid = QGridLayout(box)
        self.grid.setContentsMargins(14, 10, 14, 10)
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(4)
        self.rows = []
        self.sampler = SL.Sampler()
        self.setStyleSheet(f"""
#SysMon {{ background: rgba(18,26,46,0.82); border: 1px solid {K.C['border']}; border-radius: 12px; }}
QLabel {{ color: {K.C['text']}; font-size: 9pt; }}
QLabel#K {{ color: {K.C['muted']}; }}
QProgressBar {{ background: {K.C['raised']}; border: none; border-radius: 3px; max-height: 6px; }}
QProgressBar::chunk {{ background: {K.C['accent']}; border-radius: 3px; }}
""")
        self.build()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(self.cfg["interval"] * 1000)
        self.mtime = self._mtime()
        self.tick()

    @staticmethod
    def _mtime():
        try:
            return os.path.getmtime(SL.CONF)
        except OSError:
            return 0

    def build(self):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.rows = []
        for i, _it in enumerate(self.cfg["items"]):
            k, v, b = QLabel(), QLabel(), QProgressBar()
            k.setObjectName("K")
            b.setRange(0, 100)
            b.setTextVisible(False)
            b.setFixedWidth(90)
            self.grid.addWidget(k, i, 0)
            self.grid.addWidget(b, i, 1)
            self.grid.addWidget(v, i, 2)
            self.rows.append((k, v, b))
        self.setFixedWidth(300)

    def tick(self):
        m = self._mtime()
        if m != self.mtime:  # настройки поменялись (инструмент desktop_widget)
            self.mtime = m
            new = SL.load()
            if not new["enabled"]:
                QApplication.quit()
                return
            if new["corner"] != self.cfg["corner"]:
                os.execv(sys.executable, [sys.executable, *sys.argv])  # новый app_id — новое место окна
            changed = new["items"] != self.cfg["items"]
            self.cfg = new
            self.timer.setInterval(new["interval"] * 1000)
            if changed:
                self.build()
        for (k, v, b), (name, val, pct) in zip(self.rows, self.sampler.sample(self.cfg["items"], self.lang)):
            k.setText(name)
            v.setText(val)
            b.setVisible(pct >= 0)
            b.setValue(int(max(0, pct)))


def main():
    cfg = SL.load()
    if not cfg["enabled"] and "--force" not in sys.argv:
        return 0
    app = QApplication(sys.argv[:1])
    name = f"aios-sysmon-{cfg['corner']}"
    app.setApplicationName(name)
    app.setDesktopFileName(name)
    K.apply_style(app)
    inst = K.SingleInstance("aios-sysmon")
    if inst.send_existing("noop"):
        return 0
    inst.listen()
    w = SysMon(cfg, K.lang())
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
