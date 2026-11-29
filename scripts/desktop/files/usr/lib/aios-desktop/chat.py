#!/usr/bin/python3
"""Ассистент ИИ-ОС: окно чата с ИИ (обычное окно рабочего стола, Super+Space — показать/скрыть).

Работает поверх локального API aiosd (http://127.0.0.1:9080; локальным клиентам токен не нужен).
Общая лента с веб-чатом (/api/transcript). Ключи: --background (запуск скрытым), --toggle, --show, --settings.
--panel — правая выдвижная панель (как Copilot): отдельный экземпляр aios-panel без рамки,
на всю высоту над панелью задач; место у правого края задаёт правило окна labwc (setup.py), Esc — скрыть.
"""
import json
import re
import sys
import threading
import time

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QKeySequence, QPixmap, QShortcut, QTextDocument
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit,
                               QPushButton, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

sys.path.insert(0, "/usr/lib/aios-desktop")
import aioskit as K  # noqa: E402
import toolsummary as TS  # noqa: E402
import panel_logic as PL  # noqa: E402
import i18n  # noqa: E402

TX = {
    "ru": dict(title="ИИ-ОС — Ассистент", name="Ассистент ИИ-ОС", hello="Чем помочь?",
               sub="Я встроенный ИИ этой системы: управляю файлами, процессами, пакетами и настройками.\n"
                   "Перед любыми изменениями делаю снапшот, опасные действия — только с вашего подтверждения.",
               ph="Спросите или попросите что-нибудь сделать…  (Enter — отправить, Shift+Enter — новая строка)",
               new="Новый диалог", model="Модель", stop="Остановить (Esc)", think="думаю", you="Вы", hint="Super+C — показать/скрыть окно", hint_panel="Super+Space — скрыть панель · Esc — стоп/скрыть",
               s=["Кто ты и что умеешь?", "Сколько свободной памяти?", "Покажи последние снапшоты", "Какие у меня диски?"],
               allow="Разрешить", deny="Отмена", off="модель не подключена", free="свободно", tool="инструмент", err="Ошибка"),
    "en": dict(title="AI-OS — Assistant", name="AI-OS Assistant", hello="How can I help?",
               sub="I am the built-in AI of this system: I manage files, processes, packages and settings.\n"
                   "I take a snapshot before any change; risky actions need your confirmation.",
               ph="Ask anything or tell me what to do…  (Enter — send, Shift+Enter — new line)",
               new="New chat", model="Model", stop="Stop (Esc)", think="thinking", you="You", hint="Super+C — show/hide window", hint_panel="Super+Space — hide panel · Esc — stop/hide",
               s=["Who are you and what can you do?", "How much free memory?", "Show recent snapshots",
                  "What disks do I have?"],
               allow="Allow", deny="Cancel", off="model offline", free="free", tool="tool", err="Error"),
}


def tr(key: str, lang: str, **fmt) -> str:
    return i18n.tr(key, lang, **fmt)


class QueueRow(QFrame):
    """Пункт очереди над полем ввода: текст и кнопки «изменить», «выполнить сейчас», «убрать»."""

    def __init__(self, item: dict, lang: str, on_act):
        super().__init__()
        self.setObjectName("QueueRow")
        h = QHBoxLayout(self)
        h.setContentsMargins(10, 3, 4, 3)
        h.setSpacing(2)
        lbl = K.elide_label("• " + " ".join(item["text"].split()), "")
        lbl.setToolTip(item["text"])
        h.addWidget(lbl, 1)
        for icon, glyph, key, act in (("document-edit", "✎", "queue_edit", "edit"),
                                      ("media-playback-start", "▶", "queue_now", "run_now"),
                                      ("edit-delete", "✕", "queue_remove", "remove")):
            b = QToolButton()
            b.setObjectName("QBtn")
            ic = QIcon.fromTheme(icon)
            if ic.isNull():
                b.setText(glyph)
            else:
                b.setIcon(ic)
            b.setToolTip(tr(key, lang))
            b.setAutoRaise(True)
            b.clicked.connect(lambda _=False, a=act: on_act(a, item))
            h.addWidget(b)


class Bus(QObject):
    done = Signal(dict)
    status = Signal(dict)
    feed = Signal(object)
    chats = Signal(dict)


class Input(QPlainTextEdit):
    def __init__(self, on_send):
        super().__init__()
        self.on_send = on_send
        self.setObjectName("ChatInput")
        self.setFixedHeight(54)
        self.textChanged.connect(self._grow)

    def _grow(self):
        lines = max(1, min(6, int(self.document().size().height())))
        self.setFixedHeight(30 + 22 * lines)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not (e.modifiers() & Qt.ShiftModifier):
            self.on_send()
            return
        super().keyPressEvent(e)


STOP_WORDS = {"/stop", "/стоп", "стоп", "stop", "остановись", "хватит"}  # как aios.gencancel.STOP_WORDS


def is_stop_word(text: str) -> bool:
    return (text or "").strip().lower().rstrip("!. ") in STOP_WORDS


def logo(size: int) -> QLabel:
    lb = QLabel()
    lb.setPixmap(QIcon("/usr/share/aios/brand/logo.svg").pixmap(QSize(size, size)))
    lb.setFixedSize(size, size)
    return lb


def soft_break(text: str, run: int = 48) -> str:
    """Точки переноса (U+200B) в длинных словах без пробелов (JSON, пути, ссылки): QLabel с переносом
    по словам не разрывает их и пузырь вылезает за узкую панель."""
    return re.sub(r"\S{%d,}" % (run + 1),
                  lambda m: "\u200b".join(m.group(0)[i:i + run] for i in range(0, len(m.group(0)), run)), text)


class Bubble(QFrame):
    def __init__(self, role: str, text: str, meta: str = "", error: bool = False, max_w: int = 660):
        super().__init__()
        if max_w < 660:  # узкая панель
            text = soft_break(text)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 4, 0, 4)
        card = QFrame()
        card.setObjectName({"user": "UserBubble", "ai": "AiBubble", "tool": "ToolBubble"}[role] +
                           ("Err" if error else ""))
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 11, 16, 11)
        v.setSpacing(4)
        body = QLabel()
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
        body.setOpenExternalLinks(False)
        if role == "ai" and not error:
            body.setTextFormat(Qt.MarkdownText)
        else:
            body.setTextFormat(Qt.PlainText)
        if role == "tool":
            body.setFont(K.mono_font(9))
        body.setText(text)
        body.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        # естественная ширина текста (иначе QLabel с переносом сжимается до узкой колонки)
        doc = QTextDocument()
        doc.setDefaultFont(body.font())
        if role == "ai" and not error:
            doc.setMarkdown(text)
        else:
            doc.setPlainText(text)
        body.setMinimumWidth(int(min(max_w, doc.idealWidth() + 8)))
        v.addWidget(body)
        if meta:
            m = QLabel(meta)
            m.setObjectName("Meta")
            v.addWidget(m)
        card.setMaximumWidth(max_w + 60)
        if role == "user":
            row.addStretch(1)
            row.addWidget(card)
        else:
            row.addWidget(logo(30) if role == "ai" else QLabel("   "), 0, Qt.AlignTop)
            row.addSpacing(6)
            row.addWidget(card)
            row.addStretch(1)


class ThinkBlock(QFrame):
    """Размышления модели над ответом: приглушённый сворачиваемый блок «▸ Размышления». Раскрыт, пока идёт
    генерация (если мысли пришли раньше ответа), после ответа свёрнут; в историю модели не попадают."""

    def __init__(self, text: str, lang: str, expanded: bool = False, max_w: int = 660):
        super().__init__()
        self.setObjectName("ThinkLine")
        self.text, self.lang = text, lang
        outer = QHBoxLayout(self)
        outer.setContentsMargins(36, 1, 0, 1)
        card = QFrame()
        card.setObjectName("ThinkCard")
        card.setMaximumWidth(max_w + 60)
        card.setMinimumWidth(min(max_w, 260))
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        card.setStyleSheet(f"#ThinkCard {{ border-left: 2px solid {K.C.get('muted', '#64748b')}; }}")
        v = QVBoxLayout(card)
        v.setContentsMargins(10, 2, 6, 2)
        v.setSpacing(2)
        self.head = QPushButton()
        self.head.setObjectName("ToolHead")
        self.head.setFlat(True)
        self.head.setCursor(Qt.PointingHandCursor)
        self.head.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.head.setStyleSheet(f"color: {K.C['muted']}; text-align: left;")
        self.head.clicked.connect(self.toggle)
        v.addWidget(self.head)
        self.body = QLabel(soft_break(text) if max_w < 660 else text)
        self.body.setObjectName("Muted")
        self.body.setWordWrap(True)
        self.body.setTextFormat(Qt.PlainText)
        self.body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.body.setStyleSheet("font-style: italic;")
        self.body.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Minimum)
        v.addWidget(self.body)
        outer.addWidget(card, 1)
        self.set_expanded(expanded)

    def set_expanded(self, on: bool):
        self.expanded = on
        self.body.setVisible(on)
        words = len(self.text.split())
        self.head.setText(("▾ " if on else "▸ ") + i18n.tr("thinking", self.lang) + f"  · {words}")

    def toggle(self):
        self.set_expanded(not self.expanded)


class ToolLine(QFrame):
    """Служебный вызов инструмента — одна строка «✓ Установлен Калькулятор»; клик раскрывает подробности.
    Если действие ждёт подтверждения — кнопки «Разрешить» / «Отмена» (без ввода /confirm)."""

    def __init__(self, call: dict, lang: str, t: dict, on_answer=None):
        super().__init__()
        self.call, self.lang, self.t, self.on_answer = call, lang, t, on_answer
        self.setObjectName("ToolLine")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(36, 1, 0, 1)
        card = QFrame()
        card.setObjectName("ToolCard")
        card.setMaximumWidth(720)
        v = QVBoxLayout(card)
        v.setContentsMargins(10, 4, 10, 4)
        v.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.head = QPushButton()
        self.head.setObjectName("ToolHead")
        self.head.setFlat(True)
        self.head.setCursor(Qt.PointingHandCursor)
        self.head.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.head.setMinimumWidth(0)
        self.head.clicked.connect(self.toggle)
        top.addWidget(self.head, 1)
        self.b_allow = self.b_deny = None
        if TS.state(call) == "pending" and on_answer:
            self.b_allow = QPushButton(t["allow"])
            self.b_allow.setObjectName("AllowBtn")
            self.b_deny = QPushButton(t["deny"])
            self.b_deny.setObjectName("DenyBtn")
            self.b_allow.clicked.connect(lambda: self.answer(True))
            self.b_deny.clicked.connect(lambda: self.answer(False))
            top.addWidget(self.b_allow)
            top.addWidget(self.b_deny)
        v.addLayout(top)
        self.body = QLabel(TS.details(call))
        self.body.setObjectName("ToolDetails")
        self.body.setFont(K.mono_font(9))
        self.body.setWordWrap(True)
        self.body.setTextFormat(Qt.PlainText)
        self.body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.body.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Minimum)
        self.body.hide()
        v.addWidget(self.body)
        outer.addWidget(card, 1)
        self.set_state(None)

    def set_state(self, resolved: dict | None):
        text = TS.summarize(self.call, self.lang, resolved)
        st = TS.state(self.call, resolved)
        self.head.setProperty("st", st)
        self.head.setText(("▸ " if self.body.isHidden() else "▾ ") + text)
        self.head.setToolTip(text)
        self.head.style().unpolish(self.head)
        self.head.style().polish(self.head)
        if st != "pending" and self.b_allow:
            self.b_allow.hide()
            self.b_deny.hide()

    def resolve(self, resolved: dict):
        self.set_state(resolved)

    def toggle(self):
        self.body.setVisible(self.body.isHidden())
        t = self.head.text()
        self.head.setText(("▾ " if self.body.isVisible() else "▸ ") + t[2:])

    def answer(self, approve: bool):
        for b in (self.b_allow, self.b_deny):
            b.setEnabled(False)
        (self.b_allow if approve else self.b_deny).setText("…")
        self.on_answer(self.call.get("pending"), approve)


class Chat(QMainWindow):
    def __init__(self, lang: str, compact: bool = False):
        super().__init__()
        self.chat_id = ""          # чат, показанный в окне (следует за текущим чатом aiosd)
        self.queue_sig = None      # последнее состояние очереди (перерисовка только при изменениях)
        self.server_busy = False
        self.lang = lang
        self.bubble_w = 270 if compact else 660  # ширина текста пузыря: в панели ~420 px
        self.compact = compact  # узкая правая панель: кнопки без подписей, подсказки столбиком
        self.bus = Bus()
        self.bus.done.connect(self.on_done)
        self.bus.status.connect(self.on_status)
        self.bus.feed.connect(self.on_feed)
        self.bus.chats.connect(self.on_chats)
        self.seen = -1
        self.busy = False
        self.tool_lines: dict = {}   # pid -> ToolLine с кнопками «Разрешить»/«Отмена»
        self.resolved: dict = {}     # pid -> allowed|denied
        self.setObjectName("ChatWin")
        self.setWindowIcon(QIcon.fromTheme("aios-chat", QIcon("/usr/share/icons/hicolor/scalable/apps/aios-chat.svg")))
        root = QWidget()
        root.setObjectName("Root")
        col = QVBoxLayout(root)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        # шапка
        head = QFrame()
        head.setObjectName("Head")
        h = QHBoxLayout(head)
        h.setContentsMargins(18, 12, 14, 12)
        h.addWidget(logo(34))
        tv = QVBoxLayout()
        tv.setSpacing(0)
        self.h_name = K.elide_label("", "H2")
        # статус: точка-индикатор + «профиль · модель · свободно»; обрезается «…», окно не растягивает
        srow = QHBoxLayout()
        srow.setSpacing(5)
        self.h_dot = QLabel("●")
        self.h_status = K.elide_label("…", "Muted")
        srow.addWidget(self.h_dot)
        srow.addWidget(self.h_status, 1)
        tv.addWidget(self.h_name)
        tv.addLayout(srow)
        h.addSpacing(8)
        h.addLayout(tv, 1)
        # список чатов: текущий чат ▾ → меню (переключить, новый, переименовать, удалить с подтверждением)
        self.b_chats = QPushButton("…")
        self.b_chats.setObjectName("Ghost")
        self.b_chats.setIcon(QIcon.fromTheme("view-list-details", QIcon.fromTheme("format-justify-fill")))
        self.b_chats.clicked.connect(self.chats_menu)
        self.b_chats.setMaximumWidth(150 if compact else 260)
        h.addWidget(self.b_chats)
        self.b_new = QPushButton()
        self.b_new.setObjectName("Ghost")
        self.b_new.setIcon(QIcon.fromTheme("document-new"))
        self.b_new.clicked.connect(self.new_chat)
        self.b_model = QPushButton()
        self.b_model.setObjectName("Ghost")
        self.b_model.setIcon(QIcon.fromTheme("preferences-system"))
        self.b_model.clicked.connect(self.pick_model)
        self.b_lang = QPushButton()
        self.b_lang.setObjectName("Ghost")
        self.b_lang.clicked.connect(self.toggle_lang)
        for b in (self.b_new, self.b_model, self.b_lang):
            h.addWidget(b)
        col.addWidget(head)
        # лента
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.feed_w = QWidget()
        self.feed_w.setObjectName("Feed")
        self.feed = QVBoxLayout(self.feed_w)
        self.feed.setContentsMargins(*((10, 12, 10, 12) if compact else (22, 18, 22, 18)))
        self.feed.setSpacing(6)
        self.feed.addStretch(1)
        self.scroll.setWidget(self.feed_w)
        col.addWidget(self.scroll, 1)
        # пустое состояние
        self.empty = QWidget()
        ev = QVBoxLayout(self.empty)
        ev.setAlignment(Qt.AlignCenter)
        big = logo(84)
        ev.addWidget(big, 0, Qt.AlignHCenter)
        self.e_hello = QLabel()
        self.e_hello.setObjectName("H1")
        self.e_hello.setAlignment(Qt.AlignCenter)
        self.e_hello.setWordWrap(compact)
        self.e_sub = QLabel()
        self.e_sub.setObjectName("Muted")
        self.e_sub.setAlignment(Qt.AlignCenter)
        self.e_sub.setWordWrap(True)
        ev.addSpacing(10)
        ev.addWidget(self.e_hello)
        ev.addWidget(self.e_sub)
        ev.addSpacing(16)
        self.chips = QVBoxLayout() if compact else QHBoxLayout()
        self.chips.setAlignment(Qt.AlignCenter)
        ev.addLayout(self.chips)
        self.feed.insertWidget(0, self.empty)
        # ввод
        bottom = QFrame()
        bottom.setObjectName("Bottom")
        bv = QVBoxLayout(bottom)
        bv.setContentsMargins(18, 10, 18, 10)
        # очередь задач над полем ввода (общая для окна, панели и строки ввода — живёт в aiosd)
        self.qbox = QFrame()
        self.qbox.setObjectName("Queue")
        self.qv = QVBoxLayout(self.qbox)
        self.qv.setContentsMargins(6, 6, 6, 6)
        self.qv.setSpacing(2)
        qh = QHBoxLayout()
        self.q_title = QLabel()
        self.q_title.setObjectName("Muted")
        qh.addWidget(self.q_title, 1)
        self.q_clear = QPushButton()
        self.q_clear.setObjectName("Ghost")
        self.q_clear.setIcon(QIcon.fromTheme("edit-clear-all", QIcon.fromTheme("edit-clear")))
        self.q_clear.clicked.connect(lambda: self.queue_act("clear", None))
        qh.addWidget(self.q_clear)
        self.qv.addLayout(qh)
        self.q_rows = QVBoxLayout()
        self.q_rows.setSpacing(2)
        self.qv.addLayout(self.q_rows)
        self.qbox.hide()
        bv.addWidget(self.qbox)
        box = QFrame()
        box.setObjectName("InputBox")
        bh = QHBoxLayout(box)
        bh.setContentsMargins(6, 4, 6, 4)
        self.inp = Input(self.send_current)
        bh.addWidget(self.inp, 1)
        self.b_send = QPushButton()
        self.b_send.setObjectName("Send")
        self.b_send.setIcon(QIcon.fromTheme("go-up", QIcon.fromTheme("document-send")))
        self.b_send.setIconSize(QSize(20, 20))
        self.b_send.setFixedSize(42, 42)
        self.b_send.clicked.connect(self.on_send_button)
        # Esc — остановить генерацию (окно и панель ассистента)
        QShortcut(QKeySequence(Qt.Key_Escape), self, activated=self.stop_generation)
        bh.addWidget(self.b_send, 0, Qt.AlignBottom)
        bv.addWidget(box)
        self.hint = QLabel()
        self.hint.setObjectName("Hint")
        self.hint.setAlignment(Qt.AlignCenter)
        bv.addWidget(self.hint)
        col.addWidget(bottom)
        self.setCentralWidget(root)
        self.setStyleSheet(f"""
#Head {{ background: #0f1526; border-bottom: 1px solid {K.C['border']}; }}
#Feed {{ background: {K.C['win']}; }}
#Bottom {{ background: {K.C['win']}; }}
#InputBox {{ background: {K.C['bg']}; border: 1px solid {K.C['border2']}; border-radius: 16px; }}
#ChatInput {{ background: transparent; border: none; font-size: 11pt; padding: 6px; }}
#Send {{ border-radius: 21px; border: none; background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {K.C['accent2']}, stop:1 {K.C['accent']}); }}
#Send:disabled {{ background: {K.C['raised']}; }}
#Send[stopmode="true"] {{ background: {K.C['err']}; }}
#UserBubble {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #5b4ce0, stop:1 #4f46e5); border-radius: 16px; border-bottom-right-radius: 4px; }}
#UserBubble QLabel {{ color: white; font-size: 11pt; }}
#AiBubble {{ background: {K.C['surface']}; border: 1px solid {K.C['border']}; border-radius: 16px; border-top-left-radius: 4px; }}
#AiBubble QLabel {{ font-size: 11pt; }}
#AiBubbleErr {{ background: rgba(248,113,113,0.10); border: 1px solid rgba(248,113,113,0.45); border-radius: 14px; }}
#ToolCard {{ background: rgba(34,211,238,0.05); border: 1px solid rgba(34,211,238,0.22); border-radius: 10px; }}
#ToolHead {{ text-align: left; color: #a5f3fc; background: transparent; border: none; padding: 3px 2px; }}
#ToolHead[st="error"] {{ color: #fca5a5; }}
#ToolHead[st="pending"] {{ color: #fde68a; }}
#ToolHead[st="denied"] {{ color: #94a3b8; }}
#ToolDetails {{ color: #94a3b8; }}
#AllowBtn {{ background: #0891b2; color: white; border-radius: 8px; padding: 4px 14px; }}
#DenyBtn {{ background: rgba(148,163,184,0.18); color: #e2e8f0; border-radius: 8px; padding: 4px 14px; }}
#ToolBubble {{ background: rgba(34,211,238,0.06); border: 1px dashed rgba(34,211,238,0.40); border-radius: 12px; }}
#ToolBubble QLabel {{ color: #a5f3fc; }}
#Meta {{ color: {K.C['faint']}; font-size: 8pt; }}
#Hint {{ color: {K.C['faint']}; font-size: 8pt; padding-top: 4px; }}
#Queue {{ background: {K.C['surface']}; border: 1px solid {K.C['border']}; border-radius: 12px; margin-bottom: 6px; }}
#QueueRow {{ background: {K.C['alt']}; border-radius: 8px; }}
#QueueRow QLabel {{ font-size: 10pt; }}
""")
        self.resize(1000, 720)
        self.retranslate()
        self.refresh_chat_title()
        threading.Thread(target=self._status_worker, daemon=True).start()
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: threading.Thread(target=self._feed_worker, daemon=True).start())
        self.timer.start(2000)
        self.dots = 0
        self.wait_lbl = None
        self.anim = QTimer(self)
        self.anim.timeout.connect(self._tick)

    @property
    def t(self):
        return TX.get(self.lang, TX["ru"])

    def retranslate(self):
        t = self.t
        self.setWindowTitle(t["title"])
        self.h_name.setText(t["name"])
        self.b_new.setText("" if self.compact else tr("chat_new", self.lang))
        self.b_chats.setToolTip(tr("chats", self.lang))
        self.q_clear.setText("" if self.compact else tr("queue_clear", self.lang))
        self.q_clear.setToolTip(tr("queue_clear", self.lang))
        self.b_model.setText("" if self.compact else t["model"])
        self.b_new.setToolTip(tr("chat_new", self.lang))
        self.b_model.setToolTip(t["model"])
        self.b_lang.setText("EN" if self.lang == "ru" else "RU")
        self.e_hello.setText(t["hello"])
        self.e_sub.setText(t["sub"])
        self.inp.setPlaceholderText(t["ph"])
        # Qt6 QPlainTextEdit перерисовывает подсказку только при смене её видимости, не текста
        self.inp.viewport().update()
        self.hint.setText(t["hint_panel"] if self.compact else t["hint"])
        while self.chips.count():
            w = self.chips.takeAt(0).widget()
            if w:
                w.deleteLater()
        for s in t["s"]:
            b = QPushButton(s)
            b.setObjectName("Chip")
            b.clicked.connect(lambda _=False, s=s: self.send(s))
            self.chips.addWidget(b)

    # --- статус модели ---------------------------------------------------------------------------
    def _status_worker(self):
        while True:
            try:
                self.bus.status.emit(K.api("/api/status", timeout=5))
            except Exception as exc:  # noqa: BLE001
                self.bus.status.emit({"error": str(exc)})
            time.sleep(10)

    def on_status(self, st):
        if st.get("error"):
            self.h_dot.setStyleSheet(f"color: {K.C['err']};")
            self.h_status.setText(f"aiosd: {st['error']}")
            return
        ok = st.get("model_connected")
        self.h_dot.setStyleSheet(f"color: {K.C['ok'] if ok else K.C['warn']};")
        # только профиль и текущая модель (весь список — в выборе по кнопке «Модель»)
        label = st.get("model_label") or str(st.get("engine_backend", ""))
        free = (st.get("memory") or {}).get("MemAvailable_MiB")
        tail = f"  ·  {free} MiB {self.t['free']}" if free else ""
        self.h_status.setText(f"{label if ok else self.t['off']}{tail}")
        if st.get("lang") and st["lang"] != self.lang:
            self.lang = st["lang"]
            self.retranslate()

    # --- лента -------------------------------------------------------------------------------------
    def _feed_worker(self):
        try:
            since = max(self.seen, 0)
            r = K.api(f"/api/transcript?since={since}&chat={self.chat_id}", timeout=5)
            if r.get("current") and r["current"] != self.chat_id:  # чат переключили (в другом окне или здесь)
                r = K.api(f"/api/transcript?since=0&chat={r['current']}", timeout=5) | {"reset": True}
            self.bus.feed.emit(r)
        except Exception:  # noqa: BLE001
            pass

    def on_feed(self, r):
        if isinstance(r, list):
            r = {"entries": r}
        if r.get("reset"):
            self.chat_id = r.get("chat") or ""
            self.clear_feed()
            self.refresh_chat_title()
        ents = r.get("entries", [])
        if ents and any(e.get("role") == "user" for e in ents):
            self.refresh_chat_title()  # новый чат получает название по первому сообщению
        first = self.seen < 0
        for e in ents:
            self.seen = max(self.seen, e["n"])
            self.render_entry(e)
        if first and self.seen < 0:
            self.seen = 0
        if "queue" in r:  # после реплик: «думаю…» — под последним сообщением
            self.on_queue(r["queue"])

    def clear_feed(self):
        while self.feed.count() > 2:
            w = self.feed.takeAt(1).widget()
            if w:
                w.deleteLater()
        self.wait_lbl = None
        self.tool_lines, self.resolved = {}, {}
        self.seen = 0
        self.empty.show()

    # --- чаты ----------------------------------------------------------------------------------------
    def refresh_chat_title(self):
        def work():
            try:
                self.bus.chats.emit(K.api("/api/chats", timeout=5))
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=work, daemon=True).start()

    def on_chats(self, r):
        self.chat_list = r.get("chats") or []
        cur = next((c for c in self.chat_list if c["current"]), None)
        if cur:
            self.b_chats.setText(("" if self.compact else "") + cur["title"] + " ▾")
            self.b_chats.setToolTip(tr("chats", self.lang) + ": " + cur["title"])

    def chats_menu(self):
        try:
            r = K.api("/api/chats", timeout=5)
        except Exception:  # noqa: BLE001
            return
        self.on_chats(r)
        m = QMenu(self)
        for c in r.get("chats") or []:
            a = m.addAction(("● " if c["current"] else "   ") + c["title"] + (f"  · {c['queued']}" if c.get("queued") else ""))
            a.triggered.connect(lambda _=False, cid=c["id"]: self.chat_action("switch", cid))
        m.addSeparator()
        m.addAction(QIcon.fromTheme("document-new"), tr("chat_new", self.lang)).triggered.connect(self.new_chat)
        m.addAction(QIcon.fromTheme("edit-rename", QIcon.fromTheme("document-edit")),
                    tr("chat_rename", self.lang)).triggered.connect(self.rename_chat)
        m.addAction(QIcon.fromTheme("edit-clear-history", QIcon.fromTheme("edit-clear")),
                    tr("chat_clear", self.lang)).triggered.connect(self.clear_chat)
        m.addAction(QIcon.fromTheme("edit-delete"), tr("chat_delete", self.lang)).triggered.connect(self.delete_chat)
        m.exec(self.b_chats.mapToGlobal(self.b_chats.rect().bottomLeft()))

    def chat_action(self, action: str, cid: str = "", **kw):
        try:
            r = K.api("/api/chats", {"action": action, "id": cid, **kw}, timeout=10)
        except Exception:  # noqa: BLE001
            return
        if r.get("error"):
            QMessageBox.warning(self, tr("chats", self.lang), r["error"])
            return
        self.on_chats(r)
        if r.get("current") != self.chat_id:
            self.chat_id = r.get("current", "")
            self.clear_feed()
            self.seen = 0
            self.queue_sig = None
        threading.Thread(target=self._feed_worker, daemon=True).start()

    def current_title(self) -> str:
        return next((c["title"] for c in getattr(self, "chat_list", []) if c["current"]), "")

    def rename_chat(self):
        title, ok = QInputDialog.getText(self, tr("chat_rename", self.lang), tr("chat_rename_q", self.lang),
                                         text=self.current_title())
        if ok and title.strip():
            self.chat_action("rename", self.chat_id, title=title.strip())

    def delete_chat(self):
        title = self.current_title()
        if QMessageBox.question(self, tr("chat_delete", self.lang), tr("chat_delete_q", self.lang, title=title),
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.chat_action("delete", self.chat_id, confirm=True)

    def clear_chat(self):
        K.api("/api/reset", {}, timeout=10)
        self.clear_feed()

    # --- очередь задач -------------------------------------------------------------------------------
    def on_queue(self, q):
        items = q.get("items") or []
        sig = (tuple((i["id"], i["text"]) for i in items), q.get("busy"), q.get("running_chat"))
        busy = bool(q.get("busy"))
        if busy != self.server_busy:
            self.server_busy = busy
            if not self.busy:  # ход идёт из другого окна/очереди — «Стоп» доступен и здесь
                self.set_stop_mode(busy)
                if busy and q.get("running_chat") == self.chat_id and not self.wait_lbl:
                    self.start_wait()
                elif not busy:
                    self.stop_wait()
        if sig == self.queue_sig:
            return
        self.queue_sig = sig
        while self.q_rows.count():
            w = self.q_rows.takeAt(0).widget()
            if w:
                w.deleteLater()
        for it in items:
            self.q_rows.addWidget(QueueRow(it, self.lang, self.queue_act))
        self.q_title.setText(tr("queue_n", self.lang, n=len(items)))
        self.qbox.setVisible(bool(items))

    def queue_act(self, action: str, item):
        body = {"action": action, "chat": self.chat_id}
        if item:
            body["id"] = item["id"]
        if action == "edit":
            text, ok = QInputDialog.getMultiLineText(self, tr("queue_edit", self.lang), tr("queue_edit_q", self.lang),
                                                     item["text"])
            if not ok or not text.strip():
                return
            body["text"] = text.strip()

        def work():
            try:
                q = K.api("/api/queue", body, timeout=10)
                self.bus.feed.emit({"entries": [], "queue": q})
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=work, daemon=True).start()

    def enqueue(self, text: str):
        """Модель занята: сообщение — в очередь (не теряется и не прерывает текущую задачу)."""
        self.queue_act_add(text)

    def queue_act_add(self, text: str):
        body = {"action": "add", "chat": self.chat_id, "text": text}

        def work():
            try:
                q = K.api("/api/queue", body, timeout=10)
                self.bus.feed.emit({"entries": [], "queue": q})
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=work, daemon=True).start()

    def render_entry(self, e):
        self.empty.hide()
        if e["role"] == "user":
            if e["text"] == getattr(self, "seen_skip_user", None):
                self.seen_skip_user = None  # свою реплику уже показали при отправке
                return
            self.add(Bubble("user", e["text"], max_w=self.bubble_w))
            return
        self.reply_seen = True
        self.stop_wait()
        if e.get("resolved"):
            self.resolved |= TS.resolutions([e])
            w = self.tool_lines.get(e["resolved"])
            if w:
                w.resolve(self.resolved)
        for c in e.get("tool_calls") or []:
            w = ToolLine(c, self.lang, self.t, on_answer=self.answer_pending)
            if c.get("pending"):
                self.tool_lines[c["pending"]] = w
                w.resolve(self.resolved)
            self.add(w)
        if not (e.get("text") or "").strip():
            return
        if e.get("thinking"):
            self.add(ThinkBlock(e["thinking"], self.lang, expanded=False, max_w=self.bubble_w))
        sp = e.get("speed") or {}
        meta = f"{sp.get('gen_tok_s')} ток/с" if sp.get("gen_tok_s") else ""
        self.add(Bubble("ai", e["text"], meta, error=bool(e.get("error")), max_w=self.bubble_w))

    def add(self, w):
        self.feed.insertWidget(self.feed.count() - 1, w)
        QTimer.singleShot(60, lambda: self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum()))

    def start_wait(self):
        self.wait_lbl = QLabel()
        self.wait_lbl.setObjectName("Muted")
        wrap = QWidget()
        hl = QHBoxLayout(wrap)
        hl.setContentsMargins(0, 4, 0, 4)
        hl.addWidget(logo(30), 0, Qt.AlignTop)
        hl.addSpacing(6)
        hl.addWidget(self.wait_lbl)
        hl.addStretch(1)
        self.wait_w = wrap
        self.add(wrap)
        self.anim.start(400)
        self._tick()

    def _tick(self):
        if self.wait_lbl:
            self.dots = (self.dots + 1) % 4
            self.wait_lbl.setText(self.t["think"] + " " + "●" * self.dots + "○" * (3 - self.dots))

    def stop_wait(self):
        self.anim.stop()
        if self.wait_lbl:
            self.wait_w.deleteLater()
            self.wait_lbl = None

    # --- отправка ------------------------------------------------------------------------------------
    def on_send_button(self):
        # пока модель отвечает, кнопка отправки — «Стоп»
        if self.busy:
            self.stop_generation()
        else:
            self.send_current()

    def set_stop_mode(self, on: bool):
        self.b_send.setProperty("stopmode", "true" if on else "false")
        self.b_send.setIcon(QIcon.fromTheme("media-playback-stop") if on
                            else QIcon.fromTheme("go-up", QIcon.fromTheme("document-send")))
        self.b_send.setToolTip(self.t["stop"] if on else "")
        self.b_send.style().unpolish(self.b_send)
        self.b_send.style().polish(self.b_send)

    def stop_generation(self):
        if not self.busy:
            if self.compact:  # в панели Esc без ответа в работе — скрыть панель
                self.hide()
            return
        threading.Thread(target=lambda: K.api("/api/stop", {}, timeout=10), daemon=True).start()

    def send_current(self):
        text = self.inp.toPlainText().strip()
        if not text:
            return
        if self.busy and is_stop_word(text):
            self.inp.clear()
            self.stop_generation()
            return
        self.inp.clear()
        self.send(text)

    def send(self, text):
        if self.busy or self.server_busy or self.queue_sig and self.queue_sig[0]:
            self.enqueue(text)
            return
        self.busy = True
        self.set_stop_mode(True)
        self.empty.hide()
        self.add(Bubble("user", text, max_w=self.bubble_w))
        self.seen_skip_user = text
        self.reply_seen = False
        self.start_wait()
        threading.Thread(target=self._worker, args=(text,), daemon=True).start()

    def _worker(self, text):
        try:
            res = K.api("/chat", {"message": text, "chat": self.chat_id})
        except Exception as exc:  # noqa: BLE001
            res = {"error": f"aiosd: {exc}", "local": True}
        self.bus.done.emit(res)

    def on_done(self, res):
        self.busy = False
        self.set_stop_mode(False)
        # реплики пришли в общую ленту; свою реплику пользователя уже показали — пропускаем дубль
        try:
            ents = K.api(f"/api/transcript?since={max(self.seen, 0)}&chat={self.chat_id}", timeout=5).get("entries", [])
        except Exception:  # noqa: BLE001
            ents = []
        for e in ents:
            self.seen = max(self.seen, e["n"])
            self.render_entry(e)
        if res.get("queued"):  # aiosd поставил в очередь (занят ходом из другого окна) — видно над полем ввода
            self.stop_wait()
            threading.Thread(target=self._feed_worker, daemon=True).start()
            return
        if res.get("confirm"):
            self.stop_wait()
            return
        if not getattr(self, "reply_seen", False):
            self.stop_wait()
            if res.get("thinking"):
                self.add(ThinkBlock(res["thinking"], self.lang, expanded=False, max_w=self.bubble_w))
            self.add(Bubble("ai", res.get("reply") or res.get("error", "?"), error=not res.get("reply"), max_w=self.bubble_w))
        self.inp.setFocus()

    def answer_pending(self, pid: str, approve: bool):
        """Кнопки «Разрешить»/«Отмена»: POST /api/confirm; результат придёт в общую ленту."""
        if approve:
            self.start_wait()
        def work():
            try:
                K.api("/api/confirm", {"id": pid, "approve": approve}, timeout=900)
            except Exception:  # noqa: BLE001
                pass
            self.bus.done.emit({"reply": "", "confirm": True})
        threading.Thread(target=work, daemon=True).start()

    def pick_model(self):
        """Выбор модели: поиск + прокручиваемый список (модели профиля сверху), «Настройки…» — полная страница."""
        try:
            info = K.api("/api/models", timeout=8)
        except Exception:  # noqa: BLE001
            info = {}
        d = QDialog(self)
        d.setWindowTitle(self.t["model"])
        d.resize(420, 480)
        v = QVBoxLayout(d)
        cur = K.elide_label(info.get("label") or "", "Muted")
        v.addWidget(cur)
        q = QLineEdit()
        q.setPlaceholderText("🔍 " + ("Поиск модели" if self.lang == "ru" else "Search models"))
        v.addWidget(q)
        lst = QListWidget()
        for m in info.get("models") or []:
            it = QListWidgetItem(("● " if m == info.get("active") else "   ") + m)
            it.setData(Qt.UserRole, m)
            lst.addItem(it)
        v.addWidget(lst, 1)
        q.textChanged.connect(lambda txt: [lst.item(i).setHidden(txt.lower() not in lst.item(i).data(Qt.UserRole).lower())
                                           for i in range(lst.count())])
        row = QHBoxLayout()
        more = QPushButton("Настройки модели…" if self.lang == "ru" else "Model settings…")
        more.clicked.connect(lambda: (__import__("subprocess").Popen(["aios-settings", "--page", "model"]), d.reject()))
        row.addWidget(more)
        row.addStretch(1)
        v.addLayout(row)

        def choose(it):
            m = it.data(Qt.UserRole)
            r = K.api("/api/model", {"choice": "select", "model": m}, timeout=20)
            self.h_status.setText(r.get("message") or m)
            d.accept()

        lst.itemActivated.connect(choose)
        lst.itemClicked.connect(choose)
        if info.get("backend") != "openai":
            lst.setEnabled(False)
        d.exec()

    def new_chat(self):
        self.chat_action("create", "")

    def toggle_lang(self):
        self.lang = "en" if self.lang == "ru" else "ru"
        threading.Thread(target=lambda: K.api("/api/lang", {"lang": self.lang}, timeout=10), daemon=True).start()
        self.retranslate()

    def closeEvent(self, e):  # окно скрывается, ассистент остаётся в памяти для мгновенного Super+Space
        if "--quit-on-close" in sys.argv:
            return super().closeEvent(e)
        e.ignore()
        self.hide()

    def command(self, msg):
        if msg == "toggle" and self.isVisible() and self.isActiveWindow():
            self.hide()
            return
        if msg.startswith("send:"):
            self.show_raise()
            self.send(msg[5:])
            return
        self.show_raise()

    def show_raise(self):
        self.show()
        self.raise_()
        self.activateWindow()
        self.inp.setFocus()


PANEL = "--panel" in sys.argv


def panel_size(app) -> tuple[int, int]:
    """Размер панели по ширина 400 (не больше 40 % экрана), высота — экран минус панель задач (50)."""
    scr = app.primaryScreen()
    g = scr.geometry() if scr else None
    w, h = (g.width(), g.height()) if g and g.width() > 0 else (1280, 800)
    geo = PL.panel_geometry(w, h, panel_h=50, panel_pos="bottom")
    return geo["w"], geo["h"]


def main():
    app = QApplication(sys.argv)
    name = "aios-panel" if PANEL else "aios-chat"
    app.setApplicationName(name)
    app.setDesktopFileName(name)
    app.setQuitOnLastWindowClosed(False)
    inst = K.SingleInstance(name)
    msg = "toggle" if "--toggle" in sys.argv else "show"
    for a in sys.argv:
        if a.startswith("--send="):
            msg = "send:" + a[7:]
    if inst.send_existing(msg if "--background" not in sys.argv else "noop"):
        return 0
    K.apply_style(app)
    win = Chat(K.lang(), compact=PANEL)
    if PANEL:
        win.setWindowFlag(Qt.FramelessWindowHint, True)
        win.setFixedSize(*panel_size(app))
    inst.message.connect(lambda m: None if m == "noop" else win.command(m))
    inst.listen()
    if "--background" not in sys.argv:
        win.command(msg)
    if PANEL:
        QTimer.singleShot(0, lambda: K.mark_session("panel"))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
