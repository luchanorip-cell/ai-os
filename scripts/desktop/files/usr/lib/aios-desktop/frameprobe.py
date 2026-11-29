#!/usr/bin/python3
"""Замер плавности: окно с анимацией 60 Гц (точный таймер 16 мс → update()); в лог — время каждого
отрисованного кадра. Под labwc (pixman) Qt не ограничивает перерисовку frame callback'ами, поэтому кадры задаёт
таймер: интервалы > 16.7 мс (p95, рывки) показывают, где интерфейс не успевает под нагрузкой.
Пишет «frame <мс>» для aios.perf_desktop.parse_frame_log. Запускает aiosd (/perf frames) в сеансе пользователя.
    frameprobe.py [--seconds 3] [--out /tmp/aios-frames.log]
"""
import sys

from PySide6.QtCore import QElapsedTimer, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QRasterWindow


class Probe(QRasterWindow):
    def __init__(self, seconds: float, out: str):
        super().__init__()
        self.setTitle("AI-OS frame probe")
        self.resize(420, 140)
        self.seconds, self.out = seconds, out
        self.clock = QElapsedTimer()
        self.frames: list[float] = []
        self.running = False
        self.tick = QTimer()
        self.tick.setTimerType(Qt.PreciseTimer)
        self.tick.timeout.connect(self.update)

    def begin(self):
        self.clock.start()
        self.running = True
        self.tick.start(16)
        QTimer.singleShot(int(self.seconds * 1000), self.finish)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(0, 0, self.width(), self.height(), QColor("#0b1020"))
        if self.running:
            ms = self.clock.nsecsElapsed() / 1e6
            self.frames.append(ms)
            x = int((ms / 4) % max(1, self.width() - 60))
            p.fillRect(x, 40, 60, 60, QColor("#6366f1"))
        p.end()

    def finish(self):
        self.running = False
        self.tick.stop()
        with open(self.out, "w") as f:
            f.write("".join(f"frame {t:.2f}\n" for t in self.frames))
        QGuiApplication.quit()


def main():
    seconds = float(sys.argv[sys.argv.index("--seconds") + 1]) if "--seconds" in sys.argv else 3.0
    out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "/tmp/aios-frames.log"
    QGuiApplication.setDesktopFileName("aios-frameprobe")
    app = QGuiApplication(sys.argv[:1])
    w = Probe(seconds, out)
    w.show()
    QTimer.singleShot(400, w.begin)  # пропустить первые кадры появления окна
    QTimer.singleShot(int((seconds + 10) * 1000), app.quit)  # страховка
    app.exec()


if __name__ == "__main__":
    main()
