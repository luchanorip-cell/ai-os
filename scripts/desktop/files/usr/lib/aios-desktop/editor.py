#!/usr/bin/python3
"""Текстовый редактор ИИ-ОС: вкладки, номера строк, поиск, UTF-8. aios-editor [файл…]"""
import os
import sys

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPainter, QTextCursor, QTextFormat
from PySide6.QtWidgets import (QApplication, QFileDialog, QInputDialog, QMainWindow, QMessageBox, QPlainTextEdit,
                               QTabWidget, QTextEdit, QWidget)

sys.path.insert(0, "/usr/lib/aios-desktop")
import aioskit as K  # noqa: E402

RU = os.environ.get("LANG", "ru").startswith("ru")
L = (lambda ru, en: ru if RU else en)


class Gutter(QWidget):
    def __init__(self, ed):
        super().__init__(ed)
        self.ed = ed

    def sizeHint(self):
        return QSize(self.ed.gutter_width(), 0)

    def paintEvent(self, e):
        self.ed.paint_gutter(e)


class Editor(QPlainTextEdit):
    def __init__(self, path=None):
        super().__init__()
        self.path = path
        self.setFont(K.mono_font(11))
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setTabStopDistance(4 * self.fontMetrics().horizontalAdvance(" "))
        self.setStyleSheet(f"QPlainTextEdit {{ background: {K.C['bg']}; border: none; border-radius: 0; padding: 4px; }}")
        self.g = Gutter(self)
        self.blockCountChanged.connect(lambda _: self.setViewportMargins(self.gutter_width(), 0, 0, 0))
        self.updateRequest.connect(self._upd)
        self.cursorPositionChanged.connect(self._hl)
        self.setViewportMargins(self.gutter_width(), 0, 0, 0)
        self._hl()
        if path and os.path.exists(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                self.setPlainText(f.read())
            self.document().setModified(False)

    def gutter_width(self):
        return 18 + self.fontMetrics().horizontalAdvance("9") * max(3, len(str(self.blockCount())))

    def _upd(self, rect, dy):
        if dy:
            self.g.scroll(0, dy)
        else:
            self.g.update(0, rect.y(), self.g.width(), rect.height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        cr = self.contentsRect()
        self.g.setGeometry(QRect(cr.left(), cr.top(), self.gutter_width(), cr.height()))

    def paint_gutter(self, e):
        p = QPainter(self.g)
        p.fillRect(e.rect(), QColor("#0d1324"))
        b = self.firstVisibleBlock()
        top = round(self.blockBoundingGeometry(b).translated(self.contentOffset()).top())
        cur = self.textCursor().blockNumber()
        while b.isValid() and top <= e.rect().bottom():
            bottom = top + round(self.blockBoundingRect(b).height())
            if b.isVisible():
                p.setPen(QColor("#c9d2ea" if b.blockNumber() == cur else "#4b5675"))
                p.drawText(0, top, self.g.width() - 8, self.fontMetrics().height(), Qt.AlignRight, str(b.blockNumber() + 1))
            b = b.next()
            top = bottom

    def _hl(self):
        sel = QTextEdit.ExtraSelection()
        sel.format.setBackground(QColor("#151d36"))
        sel.format.setProperty(QTextFormat.FullWidthSelection, True)
        sel.cursor = self.textCursor()
        sel.cursor.clearSelection()
        self.setExtraSelections([sel])
        self.g.update()


class Main(QMainWindow):
    def __init__(self, files):
        super().__init__()
        self.setWindowIcon(QIcon("/usr/share/icons/hicolor/scalable/apps/aios-editor.svg"))
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(lambda _: self.upd_title())
        self.setCentralWidget(self.tabs)
        m = self.menuBar()
        fm = m.addMenu(L("Файл", "File"))
        for txt, key, fn in ((L("Новый", "New"), QKeySequence.New, lambda: self.open_tab(None)),
                             (L("Открыть…", "Open…"), QKeySequence.Open, self.open_dlg),
                             (L("Сохранить", "Save"), QKeySequence.Save, self.save),
                             (L("Сохранить как…", "Save as…"), QKeySequence.SaveAs, lambda: self.save(True)),
                             (L("Выход", "Quit"), QKeySequence.Quit, self.close)):
            a = QAction(txt, self)
            a.setShortcut(key)
            a.triggered.connect(fn)
            fm.addAction(a)
        em = m.addMenu(L("Правка", "Edit"))
        for txt, key, fn in ((L("Отменить", "Undo"), QKeySequence.Undo, lambda: self.ed().undo()),
                             (L("Повторить", "Redo"), QKeySequence.Redo, lambda: self.ed().redo()),
                             (L("Найти…", "Find…"), QKeySequence.Find, self.find)):
            a = QAction(txt, self)
            a.setShortcut(key)
            a.triggered.connect(fn)
            em.addAction(a)
        for f in files or [None]:
            self.open_tab(f)
        self.resize(1000, 680)

    def ed(self) -> Editor:
        return self.tabs.currentWidget()

    def open_tab(self, path):
        e = Editor(path)
        e.cursorPositionChanged.connect(self.upd_status)
        e.document().modificationChanged.connect(lambda _: self.upd_title())
        i = self.tabs.addTab(e, os.path.basename(path) if path else L("Без имени", "Untitled"))
        self.tabs.setCurrentIndex(i)
        self.upd_title()

    def open_dlg(self):
        p, _ = QFileDialog.getOpenFileName(self, L("Открыть", "Open"), os.path.expanduser("~"))
        if p:
            self.open_tab(p)

    def save(self, as_=False):
        e = self.ed()
        if not e:
            return
        if as_ or not e.path:
            p, _ = QFileDialog.getSaveFileName(self, L("Сохранить", "Save"), e.path or os.path.expanduser("~/Documents"))
            if not p:
                return
            e.path = p
        with open(e.path, "w", encoding="utf-8") as f:
            f.write(e.toPlainText())
        e.document().setModified(False)
        self.tabs.setTabText(self.tabs.currentIndex(), os.path.basename(e.path))
        self.statusBar().showMessage(L("Сохранено: ", "Saved: ") + e.path, 3000)

    def find(self):
        s, ok = QInputDialog.getText(self, L("Найти", "Find"), L("Текст:", "Text:"))
        if ok and s and not self.ed().find(s):
            self.ed().moveCursor(QTextCursor.Start)
            self.ed().find(s)

    def close_tab(self, i):
        e = self.tabs.widget(i)
        if e.document().isModified() and QMessageBox.question(
                self, "ИИ-ОС", L("Закрыть без сохранения?", "Close without saving?")) != QMessageBox.Yes:
            return
        self.tabs.removeTab(i)
        if not self.tabs.count():
            self.open_tab(None)

    def upd_title(self):
        e = self.ed()
        if e:
            name = os.path.basename(e.path) if e.path else L("Без имени", "Untitled")
            self.setWindowTitle(("● " if e.document().isModified() else "") + name + L(" — Редактор", " — Editor"))
            self.upd_status()

    def upd_status(self):
        c = self.ed().textCursor()
        self.statusBar().showMessage(L(f"Строка {c.blockNumber() + 1}, столбец {c.positionInBlock() + 1}  ·  UTF-8",
                                       f"Ln {c.blockNumber() + 1}, Col {c.positionInBlock() + 1}  ·  UTF-8"))


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("aios-editor")
    app.setDesktopFileName("aios-editor")
    K.apply_style(app)
    w = Main([a for a in sys.argv[1:] if not a.startswith("-")])
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
