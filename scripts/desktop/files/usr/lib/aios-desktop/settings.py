#!/usr/bin/python3
"""Центр настроек ИИ-ОС: Модель, Память, Язык, Клавиатура, Оформление, Экран, Система.

Настройки ИИ и языка применяются через локальный API aiosd (снапшот перед изменением делает aiosd).
    aios-settings [--page model|memory|lang|keyboard|look|display|system]
"""
import glob
import json
import time
import os
import subprocess
import sys
import threading

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog,
                               QFormLayout, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QRadioButton,
                               QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

sys.path.insert(0, "/usr/lib/aios-desktop")
import aioskit as K  # noqa: E402
import settings_model as SM  # noqa: E402
import i18n  # noqa: E402

TX = {
    "ru": dict(title="Настройки — ИИ-ОС", model="Модель ИИ", lang="Язык и регион", kb="Клавиатура", look="Оформление",
               display="Экран", system="О системе",
               model_sub="Какая модель управляет системой. Встроенные работают локально, без интернета.",
               small="Qwen3-8B · встроенная", small_d="≈5 ГБ, быстрая, работает от 6 ГБ ОЗУ. Уже на диске.",
               next="Qwen3-Next-80B-A3B · встроенная", next_d="≈48 ГБ, намного умнее (MoE, эксперты читаются с диска). "
               "Нужно ≥ 24 ГБ ОЗУ; скачивается из интернета.",
               conf="Подтверждения действий", conf_sub="Когда ассистент спрашивает разрешение перед действием.",
               conf_careful="Осторожно", conf_careful_d="Спрашивать перед любым изменением системы, включая установку программ.",
               conf_normal="Обычный (рекомендуется)", conf_normal_d="Без вопросов: чтение, открытие, раскладка, язык, модель, файлы в домашней папке, установка обычных приложений (со снапшотом). Спрашивать: удаление, изменения вне /home, удаление пакетов, обновление системы/ядра/драйверов, службы, сеть, диски, перезагрузка.",
               conf_minimal="Минимум", conf_minimal_d="Как «Обычный», но удаление в домашней папке и завершение процессов — без вопросов.",
               r9="9router — удалённая (для тестов)", r9_d="OpenAI-совместимый 9router: модели free и free_strong (инструменты). Ключ — файл /etc/aios/9router.key; локальная модель выгружается и освобождает ОЗУ.",
               custom="Своя модель по адресу", custom_d="Любой OpenAI-совместимый API: адрес, токен и имя модели.",
               url="Адрес API", token="Токен", mname="Имя модели", apply="Применить", download="Скачать",
               rec="Рекомендация для этого компьютера", now="Сейчас", ok="подключена", down="не отвечает",
               lang_sub="Язык интерфейса и ответов ИИ. Переключается сразу.",
               kb_sub="Раскладки клавиатуры и сочетание для переключения.", layouts="Раскладки", hotkey="Переключение",
               add="Добавить", remove="Убрать", nextl="Переключить сейчас",
               look_sub="Обои рабочего стола и тема.", wall="Обои", lxqt="Расширенные настройки оформления…",
               disp_sub="Разрешение экрана (Wayland, wlr-randr).", res="Разрешение", sys_sub="Сведения о системе и снапшоты.",
               snap="Создать снапшот", snaps="Последние снапшоты", saved="Сохранено"),
    "en": dict(title="Settings — AI-OS", model="AI model", lang="Language & region", kb="Keyboard", look="Appearance",
               display="Display", system="About",
               model_sub="Which model controls the system. Built-in models run locally, offline.",
               small="Qwen3-8B · built-in", small_d="≈5 GB, fast, works from 6 GB RAM. Already on disk.",
               next="Qwen3-Next-80B-A3B · built-in", next_d="≈48 GB, much smarter (MoE, experts streamed from disk). "
               "Needs ≥ 24 GB RAM; downloaded from the internet.",
               conf="Action confirmations", conf_sub="When the assistant asks before acting.",
               conf_careful="Careful", conf_careful_d="Ask before any system change, including installing apps.",
               conf_normal="Normal (recommended)", conf_normal_d="No questions: reading, opening, layout, language, model, files in home, installing regular apps (with a snapshot). Ask: deleting, changes outside /home, removing packages, system/kernel/driver updates, services, network, disks, reboot.",
               conf_minimal="Minimal", conf_minimal_d="Like Normal, but deleting in home and stopping processes do not ask.",
               r9="9router — remote (for testing)", r9_d="OpenAI-compatible 9router: models free and free_strong (tools). Key file /etc/aios/9router.key; the local model is unloaded to free RAM.",
               custom="Custom model by URL", custom_d="Any OpenAI-compatible API: URL, token and model name.",
               url="API URL", token="Token", mname="Model name", apply="Apply", download="Download",
               rec="Recommendation for this computer", now="Now", ok="connected", down="not responding",
               lang_sub="Language of the interface and AI replies. Switches instantly.",
               kb_sub="Keyboard layouts and the switch shortcut.", layouts="Layouts", hotkey="Switch with",
               add="Add", remove="Remove", nextl="Switch now",
               look_sub="Desktop wallpaper and theme.", wall="Wallpaper", lxqt="Advanced appearance settings…",
               disp_sub="Screen resolution (Wayland, wlr-randr).", res="Resolution", sys_sub="System info and snapshots.",
               snap="Create snapshot", snaps="Recent snapshots", saved="Saved"),
}
for _l in TX:  # строки из общего словаря ru/en
    TX[_l]["mem"] = i18n.tr("mem", _l)
PAGES = [("model", "aios-chat"), ("memory", "media-flash"), ("lang", "preferences-desktop-locale"), ("keyboard", "preferences-desktop-keyboard"),
         ("look", "preferences-desktop-wallpaper"), ("display", "preferences-desktop-display"),
         ("system", "computer")]
KEYS = {"model": "model", "memory": "mem", "lang": "lang", "keyboard": "kb", "look": "look", "display": "display", "system": "system"}
# страницы реестра → страницы этого окна (поиск по настройкам)
SM_TO_PAGE = {"appearance": "look", "display": "display", "network": "system", "sound": "system", "keyboard": "keyboard",
              "assistant": "model", "updates": "system", "users": "system", "about": "system"}
EXTRA_PAGES = [{"id": "language", "title": "Язык", "keywords": ["язык", "русский", "английский", "language", "english",
                                                                   "russian", "locale", "локаль"]},
               {"id": "memory", "title": "Память", "keywords": ["память", "воспоминания", "факты", "забыть", "memory",
                                                                 "remember", "forget", "facts", "экспорт", "export"]}]
SM_TO_PAGE["language"] = "lang"
SM_TO_PAGE["memory"] = "memory"
MEM_KINDS = ["chat", "fact", "preference", "event", "note"]
MEM_SOURCES = ["chat", "panel", "askbar", "watcher", "summary", "import", "system", "model"]


def mem_row(it: dict, lang: str) -> str:
    """Строка списка «Память»: 📌 [Факты · чат · 29.11 14:05] текст."""
    day = time.strftime("%d.%m %H:%M", time.localtime(it.get("ts", 0)))
    kind = i18n.tr("mem_k_" + it["kind"], lang) if "mem_k_" + it["kind"] in i18n.STRINGS else it["kind"]
    src = i18n.tr("mem_s_" + it.get("source", ""), lang) if "mem_s_" + it.get("source", "") in i18n.STRINGS \
        else it.get("source", "")
    text = " ".join(str(it.get("text", "")).split())
    return f"{'📌 ' if it.get('pinned') else ''}[{kind} · {src} · {day}] {text[:220]}"


def search_pages(query: str) -> list[str]:
    """Страницы этого окна для строки поиска (порядок — по релевантности, без повторов)."""
    out = []
    for pid in SM.search_settings(query, SM.page_registry(EXTRA_PAGES)):
        key = SM_TO_PAGE.get(pid)
        if key and key not in out:
            out.append(key)
    return out


def read(path: str) -> str:
    try:
        return open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return ""


class Bus(QObject):
    msg = Signal(object, str)


def card(title: str = "", sub: str = "") -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("Card")
    v = QVBoxLayout(f)
    v.setContentsMargins(18, 16, 18, 16)
    v.setSpacing(8)
    if title:
        t = QLabel(title)
        t.setObjectName("H2")
        v.addWidget(t)
    if sub:
        s = QLabel(sub)
        s.setObjectName("Muted")
        s.setWordWrap(True)
        v.addWidget(s)
    return f, v


class Settings(QMainWindow):
    def __init__(self, lang: str, page: str):
        super().__init__()
        self.lang = lang
        self.t = TX[lang]
        self.bus = Bus()
        self.bus.msg.connect(lambda lbl, text: lbl.setText(text))
        self.setWindowTitle(self.t["title"])
        self.setWindowIcon(QIcon("/usr/share/icons/hicolor/scalable/apps/aios-settings.svg"))
        root = QWidget()
        root.setObjectName("Root")
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(250)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(12, 18, 12, 12)
        brand = QHBoxLayout()
        lg = QLabel()
        lg.setPixmap(QIcon("/usr/share/aios/brand/logo.svg").pixmap(QSize(30, 30)))
        brand.addWidget(lg)
        bt = QLabel("ИИ-ОС" if lang == "ru" else "AI-OS")
        bt.setObjectName("H2")
        brand.addWidget(bt, 1)
        sv.addLayout(brand)
        sv.addSpacing(12)
        self.search = QLineEdit()
        self.search.setPlaceholderText("🔍 " + ("Поиск настроек" if lang == "ru" else "Search settings"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_pages)
        sv.addWidget(self.search)
        sv.addSpacing(6)
        self.nav = QListWidget()
        self.nav.setIconSize(QSize(22, 22))
        sv.addWidget(self.nav, 1)
        h.addWidget(side)
        self.stack = QStackedWidget()
        h.addWidget(self.stack, 1)
        builders = {"model": self.p_model, "memory": self.p_memory, "lang": self.p_lang, "keyboard": self.p_kb, "look": self.p_look,
                    "display": self.p_display, "system": self.p_system}
        for key, icon in PAGES:
            it = QListWidgetItem(QIcon.fromTheme(icon, QIcon(f"/usr/share/icons/hicolor/scalable/apps/{icon}.svg")),
                                 self.t[KEYS[key]])
            self.nav.addItem(it)
            self.stack.addWidget(self.wrap(key, builders[key]()))
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow([k for k, _ in PAGES].index(page) if page in KEYS else 0)
        self.setCentralWidget(root)
        self.resize(1080, 720)

    def filter_pages(self, text: str):
        keys = [k for k, _ in PAGES]
        hits = search_pages(text) if text.strip() else keys
        for i, k in enumerate(keys):
            self.nav.item(i).setHidden(k not in hits)
        if hits:
            self.nav.setCurrentRow(keys.index(hits[0]))

    def wrap(self, key: str, body: QWidget) -> QWidget:
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(32, 26, 32, 26)
        v.setSpacing(16)
        t = QLabel(self.t[KEYS[key]])
        t.setObjectName("H1")
        v.addWidget(t)
        v.addWidget(body)
        v.addStretch(1)
        sc.setWidget(w)
        return sc

    def bg(self, fn, label: QLabel):
        def run():
            try:
                self.bus.msg.emit(label, str(fn()))
            except Exception as exc:  # noqa: BLE001
                self.bus.msg.emit(label, f"⚠ {exc}")
        threading.Thread(target=run, daemon=True).start()

    # --- Память ------------------------------------------------------------------------------
    def p_memory(self) -> QWidget:
        L = self.lang
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        sub = QLabel(i18n.tr("mem_sub", L))
        sub.setObjectName("Muted")
        sub.setWordWrap(True)
        v.addWidget(sub)
        row = QHBoxLayout()
        self.mem_q = QLineEdit()
        self.mem_q.setPlaceholderText("🔍 " + i18n.tr("mem_search", L))
        self.mem_q.setClearButtonEnabled(True)
        self.mem_kind = QComboBox()
        self.mem_kind.addItem(i18n.tr("mem_all", L), "")
        for k in MEM_KINDS:
            self.mem_kind.addItem(i18n.tr("mem_k_" + k, L), k)
        self.mem_src = QComboBox()
        self.mem_src.addItem(i18n.tr("mem_all_src", L), "")
        for k in MEM_SOURCES:
            self.mem_src.addItem(i18n.tr("mem_s_" + k, L), k)
        rb = QPushButton(QIcon.fromTheme("view-refresh"), i18n.tr("mem_refresh", L))
        row.addWidget(self.mem_q, 1)
        row.addWidget(self.mem_kind)
        row.addWidget(self.mem_src)
        row.addWidget(rb)
        v.addLayout(row)
        self.mem_stats = QLabel("")
        self.mem_stats.setObjectName("Muted")
        v.addWidget(self.mem_stats)
        self.mem_list = QListWidget()
        self.mem_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.mem_list.setWordWrap(True)
        self.mem_list.setMinimumHeight(380)
        v.addWidget(self.mem_list, 1)
        acts = QHBoxLayout()
        b_pin = QPushButton(QIcon.fromTheme("pin"), i18n.tr("mem_pin", L) + " / " + i18n.tr("mem_unpin", L))
        b_edit = QPushButton(QIcon.fromTheme("document-edit"), i18n.tr("mem_edit", L))
        b_del = QPushButton(QIcon.fromTheme("edit-delete"), i18n.tr("mem_delete", L))
        for b in (b_pin, b_edit, b_del):
            acts.addWidget(b)
        acts.addStretch(1)
        acts.addWidget(QLabel(i18n.tr("mem_older", L)))
        self.mem_days = QSpinBox()
        self.mem_days.setRange(1, 3650)
        self.mem_days.setValue(90)
        acts.addWidget(self.mem_days)
        b_old = QPushButton(i18n.tr("mem_older_go", L))
        acts.addWidget(b_old)
        v.addLayout(acts)
        io = QHBoxLayout()
        b_exp = QPushButton(QIcon.fromTheme("document-export"), i18n.tr("mem_export", L))
        b_imp = QPushButton(QIcon.fromTheme("document-import"), i18n.tr("mem_import", L))
        self.mem_msg = QLabel("")
        self.mem_msg.setObjectName("Muted")
        io.addWidget(b_exp)
        io.addWidget(b_imp)
        io.addWidget(self.mem_msg, 1)
        v.addLayout(io)
        self.mem_bus = Bus()
        self.mem_bus.msg.connect(lambda data, _t: self.mem_fill(data))
        rb.clicked.connect(self.mem_load)
        self.mem_q.returnPressed.connect(self.mem_load)
        self.mem_q.textChanged.connect(lambda _t: self.mem_load() if not _t else None)
        self.mem_kind.currentIndexChanged.connect(lambda _i: self.mem_load())
        self.mem_src.currentIndexChanged.connect(lambda _i: self.mem_load())
        b_pin.clicked.connect(self.mem_pin)
        b_edit.clicked.connect(self.mem_edit)
        b_del.clicked.connect(self.mem_delete)
        b_old.clicked.connect(self.mem_forget_old)
        b_exp.clicked.connect(self.mem_export)
        b_imp.clicked.connect(self.mem_import)
        self.mem_items: list = []
        self.mem_load()
        return w

    def mem_load(self):
        import urllib.parse
        q = {"q": self.mem_q.text().strip(), "kinds": self.mem_kind.currentData() or "",
             "source": self.mem_src.currentData() or "", "limit": "400"}
        path = "/api/memory?" + urllib.parse.urlencode({k: v for k, v in q.items() if v})

        def run():
            try:
                self.mem_bus.msg.emit(K.api(path, timeout=10), "")
            except Exception as exc:  # noqa: BLE001
                self.mem_bus.msg.emit({"error": str(exc)}, "")
        threading.Thread(target=run, daemon=True).start()

    def mem_fill(self, data: dict):
        self.mem_list.clear()
        self.mem_items = data.get("items") or []
        for it in self.mem_items:
            li = QListWidgetItem(mem_row(it, self.lang))
            li.setData(Qt.UserRole, it["id"])
            self.mem_list.addItem(li)
        st = data.get("stats") or {}
        if data.get("error"):
            self.mem_stats.setText("⚠ " + str(data["error"]))
        elif st:
            self.mem_stats.setText(i18n.tr("mem_stats", self.lang, total=st.get("total", 0), pinned=st.get("pinned", 0),
                                           last_7d=st.get("last_7d", 0), backend=st.get("backend", "?")))

    def mem_selected(self) -> list:
        ids = [li.data(Qt.UserRole) for li in self.mem_list.selectedItems()]
        return [it for it in self.mem_items if it["id"] in ids]

    def mem_act(self, body: dict):
        def run():
            r = K.api("/api/memory", body, timeout=20)
            self.bus.msg.emit(self.mem_msg, ("⚠ " + r["error"]) if r.get("error") else
                              i18n.tr("mem_done", self.lang, n=r.get("changed", 0)))
            self.mem_load()
        threading.Thread(target=run, daemon=True).start()

    def mem_pin(self):
        for it in self.mem_selected():
            self.mem_act({"action": "unpin" if it.get("pinned") else "pin", "id": it["id"]})

    def mem_edit(self):
        sel = self.mem_selected()
        if len(sel) != 1:
            return
        text, ok = QInputDialog.getMultiLineText(self, i18n.tr("mem", self.lang), i18n.tr("mem_edit", self.lang),
                                                 sel[0]["text"])
        if ok and text.strip() and text.strip() != sel[0]["text"]:
            self.mem_act({"action": "edit", "id": sel[0]["id"], "text": text.strip()})

    def mem_delete(self):
        sel = self.mem_selected()
        if sel and QMessageBox.question(self, i18n.tr("mem", self.lang),
                                        i18n.tr("mem_confirm", self.lang, n=len(sel))) == QMessageBox.Yes:
            self.mem_act({"action": "delete", "ids": [it["id"] for it in sel]})

    def mem_forget_old(self):
        d = self.mem_days.value()
        if QMessageBox.question(self, i18n.tr("mem", self.lang), i18n.tr("mem_confirm_old", self.lang, d=d)) == \
                QMessageBox.Yes:
            self.mem_act({"action": "forget_older", "days": d})

    def mem_export(self):
        path, _ = QFileDialog.getSaveFileName(self, i18n.tr("mem_export", self.lang),
                                              os.path.expanduser("~/aios-memory.json"), "JSON (*.json)")
        if not path:
            return
        data = K.api("/api/memory/export", timeout=30)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        self.mem_msg.setText(path)

    def mem_import(self):
        path, _ = QFileDialog.getOpenFileName(self, i18n.tr("mem_import", self.lang), os.path.expanduser("~"),
                                              "JSON (*.json)")
        if not path:
            return
        import urllib.request
        body = open(path, "rb").read()
        req = urllib.request.Request(K.API + "/api/memory/import", body, {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                rep = json.loads(r.read().decode())
            self.mem_msg.setText(i18n.tr("mem_imported", self.lang, **{k: rep.get(k, 0) for k in
                                                                       ("added", "skipped", "invalid")}))
        except Exception as exc:  # noqa: BLE001
            self.mem_msg.setText(f"⚠ {exc}")
        self.mem_load()

    # --- Модель ----------------------------------------------------------------------------------
    def p_model(self) -> QWidget:
        t = self.t
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        sub = QLabel(t["model_sub"])
        sub.setObjectName("Muted")
        v.addWidget(sub)
        try:
            st = K.api("/api/status", timeout=4)
            cat = K.api("/api/catalog", timeout=4)
        except Exception:  # noqa: BLE001
            st, cat = {}, {}
        cur = st.get("model_choice", "small")
        now, nv = card()
        dot = K.C["ok"] if st.get("model_connected") else K.C["warn"]
        models = ", ".join(st.get("models") or []) or st.get("engine_backend", "?")
        lbl = QLabel(f"<b>{t['now']}:</b> <span style='color:{dot}'>●</span> {models} — "
                     f"{t['ok'] if st.get('model_connected') else t['down']}"
                     f" · {st.get('engine_url', '')}")
        lbl.setWordWrap(True)
        nv.addWidget(lbl)
        rec = cat.get("recommendation") or {}
        if rec.get("model_id"):
            r = QLabel(f"{t['rec']}: <b>{rec.get('model_id')}</b> — " + "; ".join(rec.get("reasons") or [])[:240])
            r.setObjectName("Muted")
            r.setWordWrap(True)
            nv.addWidget(r)
        v.addWidget(now)
        self.grp = QButtonGroup(self)
        installed = {m.get("name") or m.get("file") for m in st.get("installed_models") or [] if isinstance(m, dict)}
        for key in ("small", "next", "9router", "custom"):
            c, cv = card()
            tk = "r9" if key == "9router" else key
            rb = QRadioButton(t[tk])
            rb.setStyleSheet("font-size: 12pt; font-weight: 650;")
            rb.setChecked(key == cur)
            self.grp.addButton(rb)
            rb.setProperty("choice", key)
            cv.addWidget(rb)
            d = QLabel(t[tk + "_d"])
            d.setObjectName("Muted")
            d.setWordWrap(True)
            cv.addWidget(d)
            if key == "next":
                row = QHBoxLayout()
                self.next_lbl = QLabel("")
                self.next_lbl.setObjectName("Muted")
                b = QPushButton(QIcon.fromTheme("download"), t["download"])
                b.clicked.connect(lambda: self.bg(lambda: K.api("/chat", {"message": "/model install next"},
                                                                 timeout=60).get("reply"), self.next_lbl))
                row.addWidget(b)
                row.addWidget(self.next_lbl, 1)
                cv.addLayout(row)
            if key == "custom":
                f = QFormLayout()
                f.setLabelAlignment(Qt.AlignRight)
                self.url, self.tok, self.mname = QLineEdit(), QLineEdit(), QLineEdit()
                self.url.setPlaceholderText("https://api.example.com/v1")
                self.tok.setEchoMode(QLineEdit.Password)
                self.tok.setPlaceholderText("sk-…")
                self.mname.setPlaceholderText("gpt-4o-mini / qwen3 / …")
                o = st.get("engine_url") if cur == "custom" else ""
                self.url.setText(o or "")
                f.addRow(t["url"], self.url)
                f.addRow(t["token"], self.tok)
                f.addRow(t["mname"], self.mname)
                cv.addLayout(f)
            v.addWidget(c)
        row = QHBoxLayout()
        self.model_msg = QLabel("")
        self.model_msg.setObjectName("Muted")
        self.model_msg.setWordWrap(True)
        ap = QPushButton(t["apply"])
        ap.setObjectName("Primary")
        ap.clicked.connect(self.apply_model)
        row.addWidget(self.model_msg, 1)
        row.addWidget(ap)
        v.addLayout(row)
        # уровень подтверждений действий ИИ: «Осторожно» / «Обычный» / «Минимум»
        c, cv = card(t["conf"], t["conf_sub"])
        self.conf_grp = QButtonGroup(self)
        lvl = st.get("confirm_level") or "normal"
        for key in ("careful", "normal", "minimal"):
            rb = QRadioButton(t["conf_" + key])
            rb.setProperty("level", key)
            rb.setChecked(key == lvl)
            self.conf_grp.addButton(rb)
            cv.addWidget(rb)
            d = QLabel(t["conf_" + key + "_d"])
            d.setObjectName("Muted")
            d.setWordWrap(True)
            d.setContentsMargins(26, 0, 0, 6)
            cv.addWidget(d)
        self.conf_msg = QLabel("")
        self.conf_msg.setObjectName("Muted")
        self.conf_msg.setWordWrap(True)
        cv.addWidget(self.conf_msg)
        self.conf_grp.buttonClicked.connect(lambda b: self.bg(
            lambda: K.api("/api/confirm_level", {"level": b.property("level")}, timeout=10).get("message"), self.conf_msg))
        v.addWidget(c)
        # чат: показывать размышления модели (общий словарь i18n)
        c, cv = card(i18n.tr("chat_view", self.lang))
        self.think_cb = QCheckBox(i18n.tr("show_thinking", self.lang))
        self.think_cb.setChecked(st.get("show_thinking", True) is not False)
        cv.addWidget(self.think_cb)
        d = QLabel(i18n.tr("show_thinking_d", self.lang))
        d.setObjectName("Muted")
        d.setWordWrap(True)
        cv.addWidget(d)
        self.think_msg = QLabel("")
        self.think_msg.setObjectName("Muted")
        cv.addWidget(self.think_msg)
        self.think_cb.toggled.connect(lambda on: self.bg(
            lambda: K.api("/api/ui", {"show_thinking": bool(on)}, timeout=10).get("message"), self.think_msg))
        v.addWidget(c)
        return w

    def apply_model(self):
        b = self.grp.checkedButton()
        choice = b.property("choice") if b else "small"
        form = {"choice": choice}
        if choice == "custom":
            form |= {"url": self.url.text().strip(), "token": self.tok.text() or None,
                     "model": self.mname.text().strip() or None}
        self.tok.clear()
        self.bg(lambda: (lambda r: r.get("message") or str(r.get("errors") or r))(K.api("/api/model", form, timeout=120)),
                self.model_msg)

    # --- Язык -------------------------------------------------------------------------------------
    def p_lang(self) -> QWidget:
        c, v = card("", self.t["lang_sub"])
        self.lg = QButtonGroup(self)
        for code, name in (("ru", "Русский"), ("en", "English")):
            rb = QRadioButton(name)
            rb.setStyleSheet("font-size: 12pt;")
            rb.setChecked(code == self.lang)
            rb.toggled.connect(lambda on, code=code: on and self.set_lang(code))
            self.lg.addButton(rb)
            v.addWidget(rb)
        self.lang_msg = QLabel("")
        self.lang_msg.setObjectName("Muted")
        v.addWidget(self.lang_msg)
        return c

    def set_lang(self, code):
        self.bg(lambda: K.api("/api/lang", {"lang": code}, timeout=10).get("message"), self.lang_msg)

    # --- Клавиатура -------------------------------------------------------------------------------
    def p_kb(self) -> QWidget:
        t = self.t
        c, v = card("", t["kb_sub"])
        self.kb_info = QLabel("…")
        self.kb_info.setWordWrap(True)
        v.addWidget(self.kb_info)
        row = QHBoxLayout()
        self.kb_add = QComboBox()
        for code, name in (("de", "Deutsch"), ("fr", "Français"), ("ua", "Українська"), ("by", "Беларуская"),
                           ("kz", "Қазақша"), ("es", "Español"), ("it", "Italiano"), ("tr", "Türkçe")):
            self.kb_add.addItem(f"{name} ({code})", code)
        b1 = QPushButton(t["add"])
        b1.clicked.connect(lambda: self.kb_cmd(f"/layout add {self.kb_add.currentData()}"))
        b2 = QPushButton(t["remove"])
        b2.clicked.connect(lambda: self.kb_cmd(f"/layout remove {self.kb_add.currentData()}"))
        b3 = QPushButton(t["nextl"])
        b3.setObjectName("Primary")
        b3.clicked.connect(lambda: self.kb_cmd("/layout next"))
        for x in (self.kb_add, b1, b2):
            row.addWidget(x)
        row.addStretch(1)
        row.addWidget(b3)
        v.addLayout(row)
        self.kb_cmd("/layout list")
        return c

    def kb_cmd(self, cmd):
        # /api/layout, а не /chat: служебные команды не должны попадать в ленту чата
        args = cmd.split()[1:]
        self.bg(lambda: K.api("/api/layout", {"args": args}, timeout=20).get("reply"), self.kb_info)

    # --- Оформление --------------------------------------------------------------------------------
    def p_look(self) -> QWidget:
        c, v = card("", self.t["look_sub"])
        grid = QGridLayout()
        grid.setSpacing(12)
        walls = ["/usr/share/aios/wallpapers/aios-aurora.jpg"] + sorted(
            glob.glob("/usr/share/aios/wallpapers/*.jpg") + glob.glob("/usr/share/lxqt/wallpapers/*"))
        seen = []
        for p in walls:
            if p in seen or not os.path.isfile(p):
                continue
            seen.append(p)
        for i, p in enumerate(seen[:9]):
            b = QPushButton()
            b.setFixedSize(QSize(208, 122))
            b.setIcon(QIcon(QPixmap(p).scaled(200, 114, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)))
            b.setIconSize(QSize(200, 114))
            b.setToolTip(os.path.basename(p))
            b.clicked.connect(lambda _=False, p=p: subprocess.Popen(["pcmanfm-qt", f"--set-wallpaper={p}",
                                                                     "--wallpaper-mode=zoom"]))
            grid.addWidget(b, i // 3, i % 3)
        v.addLayout(grid)
        adv = QPushButton(self.t["lxqt"])
        adv.clicked.connect(lambda: subprocess.Popen(["/usr/bin/lxqt-config-appearance"]))
        v.addWidget(adv, 0, Qt.AlignLeft)
        return c

    # --- Экран ----------------------------------------------------------------------------------------
    def p_display(self) -> QWidget:
        c, v = card("", self.t["disp_sub"])
        out = subprocess.run(["wlr-randr"], capture_output=True, text=True).stdout
        name, modes, cur = None, [], ""
        for ln in out.splitlines():
            if ln and not ln.startswith(" "):
                name = name or ln.split()[0]
            s = ln.strip()
            if s and s[0].isdigit() and "x" in s.split()[0] and " px" in s:
                m = s.split()[0]
                if m not in modes:
                    modes.append(m)
                if "current" in s:
                    cur = m
        row = QHBoxLayout()
        row.addWidget(QLabel(f"{self.t['res']} ({name or '?'}):"))
        self.modes = QComboBox()
        for m in modes or ["1920x1080", "1600x900", "1280x720"]:
            self.modes.addItem(m)
        if cur:
            self.modes.setCurrentText(cur)
        row.addWidget(self.modes)
        ap = QPushButton(self.t["apply"])
        ap.setObjectName("Primary")
        ap.clicked.connect(lambda: subprocess.Popen(["wlr-randr", "--output", name or "Virtual-1", "--mode",
                                                     self.modes.currentText()]))
        row.addWidget(ap)
        row.addStretch(1)
        v.addLayout(row)
        return c

    # --- О системе ------------------------------------------------------------------------------------
    def p_system(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        try:
            st = K.api("/api/status", timeout=4)
        except Exception:  # noqa: BLE001
            st = {}
        c, cv = card()
        top = QHBoxLayout()
        lg = QLabel()
        lg.setPixmap(QIcon("/usr/share/aios/brand/logo.svg").pixmap(QSize(72, 72)))
        top.addWidget(lg)
        info = QLabel()
        up = read("/proc/uptime").split()
        ab = SM.about_info(read("/etc/os-release"), read("/proc/meminfo"), read("/proc/cpuinfo"),
                           st.get("kernel") or os.uname().release, st.get("build_commit") or "",
                           float(up[0]) if up else 0.0, self.lang)
        ru = self.lang == "ru"
        rows = [("Версия" if ru else "Version", f"aiosd {st.get('aiosd', '?')} · {ab['build'] or '—'}"),
                ("Основа" if ru else "Base", f"{ab['name']} {ab['version']}".strip()),
                ("Ядро" if ru else "Kernel", f"Linux {ab['kernel']}"),
                ("Процессор" if ru else "CPU", ab["cpu"] or f"{st.get('cpus', '?')} CPU"),
                ("Память" if ru else "Memory", ab["memory"] or "—"),
                ("Модель ИИ" if ru else "AI model", st.get("model_label") or st.get("active_model") or "—"),
                ("Работает" if ru else "Uptime", ab["uptime"]),
                ("Сеть" if ru else "Network", f"{', '.join(st.get('ip') or [])} · {st.get('hostname', '')}"),
                ("Оболочка" if ru else "Desktop", "LXQt 2 · labwc · Wayland")]
        info.setText(f"<span style='font-size:18pt;font-weight:700'>{'ИИ-ОС' if ru else 'AI-OS'}</span><table>"
                     + "".join(f"<tr><td style='color:#8a93b0;padding-right:14px'>{k}</td><td>{v}</td></tr>"
                               for k, v in rows) + "</table>")
        top.addSpacing(12)
        top.addWidget(info, 1)
        cv.addLayout(top)
        v.addWidget(c)
        c2, cv2 = card(self.t["snaps"])
        self.snap_lbl = QLabel("\n".join((st.get("snapshots") or [])[-8:]) or "—")
        self.snap_lbl.setFont(K.mono_font(9))
        cv2.addWidget(self.snap_lbl)
        b = QPushButton(QIcon.fromTheme("document-save"), self.t["snap"])
        b.clicked.connect(lambda: self.bg(lambda: K.api("/api/snapshot", {"reason": "manual-gui"}).get("name"),
                                          self.snap_lbl))
        cv2.addWidget(b, 0, Qt.AlignLeft)
        v.addWidget(c2)
        return w


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("aios-settings")
    app.setDesktopFileName("aios-settings")
    K.apply_style(app)
    page = "model"
    if "--page" in sys.argv:
        page = sys.argv[sys.argv.index("--page") + 1]
    win = Settings(K.lang(), page)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
