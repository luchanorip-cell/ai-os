"""Запуск программ по просьбе «открой X» (app_launch): поиск по .desktop, план запуска, ожидание окна.

Чистые функции: разбор .desktop, нечёткий поиск (ru/en, транслит, «либр офис» → LibreOffice), argv из Exec
с файлом/ссылкой, окружение сеанса из /proc/<pid>/environ композитора, сопоставление нового окна.
Запуск процессов и опрос окон — в aiosd_tools (do_app_launch).
"""
from __future__ import annotations

import difflib
import os
import re
import shlex

DIRS = ("/usr/local/share/applications", "/usr/share/applications", "/var/lib/flatpak/exports/share/applications")
VERBS = re.compile(r"^(пожалуйста\s+)?(открой(те)?|запусти(те)?|включи|покажи|открыть|запустить|open|launch|start|run)"
                   r"\s+(мне\s+)?(программу\s+|приложение\s+|the\s+|app\s+)?", re.I)
# синонимы, которых нет в .desktop: «ворд» → Writer, «эксель» → Calc, «браузер» → категория WebBrowser
ALIASES = {
    "ворд": "libreoffice-writer", "word": "libreoffice-writer", "writer": "libreoffice-writer",
    "текстовый процессор": "libreoffice-writer", "документ": "libreoffice-writer",
    "эксель": "libreoffice-calc", "excel": "libreoffice-calc", "таблицы": "libreoffice-calc",
    "таблица": "libreoffice-calc", "calc": "libreoffice-calc",
    "презентация": "libreoffice-impress", "powerpoint": "libreoffice-impress", "павер поинт": "libreoffice-impress",
    "офис": "libreoffice-startcenter", "office": "libreoffice-startcenter",
    "терминал": "qterminal", "консоль": "qterminal", "проводник": "pcmanfm-qt", "файлы": "pcmanfm-qt",
    "файловый менеджер": "pcmanfm-qt", "блокнот": "aios-editor", "редактор": "aios-editor",
    "настройки": "aios-settings", "калькулятор": "@Calculator", "браузер": "@WebBrowser", "интернет": "@WebBrowser",
}
_TR = dict(zip("абвгдезийклмнопрстуфхцы", "abvgdeziyklmnoprstufhcy"))
_TR.update({"ё": "e", "ж": "zh", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ь": "", "э": "e", "ю": "yu", "я": "ya"})
_FIELD = re.compile(r"%[fFuUdDnNickvm%]")


class LaunchError(Exception):
    pass


def norm(text: str) -> str:
    t = (text or "").lower().replace("ё", "е")
    return re.sub(r"[^\w]+", " ", t).strip()


def translit(text: str) -> str:
    return "".join(_TR.get(ch, ch) for ch in norm(text))


def compact(text: str) -> str:
    return norm(text).replace(" ", "")


def strip_request(query: str) -> str:
    """«Открой, пожалуйста, либр офис» → «либр офис»."""
    q = norm(query).replace(" пожалуйста", "")
    return VERBS.sub("", q).strip()


def parse_desktop(text: str) -> dict | None:
    """Группа [Desktop Entry]: имена ru/en, ключевые слова, Exec. Скрытые/не приложения → None."""
    e, group = {}, None
    for raw in text.splitlines():
        ln = raw.strip()
        if ln.startswith("["):
            group = ln
            continue
        if group != "[Desktop Entry]" or "=" not in ln or ln.startswith("#"):
            continue
        k, _, v = ln.partition("=")
        e.setdefault(k.strip(), v.strip())
    if e.get("Type", "Application") != "Application" or not e.get("Exec"):
        return None
    if e.get("NoDisplay", "").lower() == "true" or e.get("Hidden", "").lower() == "true":
        return None
    kw = lambda k: [x for x in e.get(k, "").split(";") if x]  # noqa: E731
    return {"name": e.get("Name", ""), "name_ru": e.get("Name[ru]", ""), "generic": e.get("GenericName", ""),
            "generic_ru": e.get("GenericName[ru]", ""), "keywords": kw("Keywords") + kw("Keywords[ru]"),
            "categories": kw("Categories"), "mime": kw("MimeType"), "exec": e["Exec"],
            "terminal": e.get("Terminal", "").lower() == "true", "wmclass": e.get("StartupWMClass", ""),
            "comment": e.get("Comment[ru]") or e.get("Comment", "")}


def resolve_in_root(root: str, path: str, depth: int = 8) -> str:
    """Путь на хосте к файлу path внутри root с учётом симлинков (абсолютные цели — относительно root).

    LibreOffice ставит /usr/share/applications/libreoffice-writer.desktop -> /usr/lib/libreoffice/share/xdg/writer.desktop:
    из aiosd (вне chroot) такой симлинк указывал бы мимо sysroot.
    """
    for _ in range(depth):
        host = os.path.join(root, path.lstrip("/"))
        if not os.path.islink(host):
            return host
        target = os.readlink(host)
        path = target if target.startswith("/") else os.path.normpath(os.path.join(os.path.dirname(path), target))
    raise OSError(f"слишком много симлинков: {path}")


def scan(sysroot: str = "/", dirs=DIRS) -> dict:
    """id → запись; верхний каталог важнее (переименованные копии ИИ-ОС в /usr/local)."""
    apps: dict = {}
    for d in dirs:
        base = os.path.join(sysroot, d.lstrip("/"))
        try:
            names = sorted(os.listdir(base))
        except OSError:
            continue
        for fn in names:
            if not fn.endswith(".desktop"):
                continue
            app_id = fn[:-8]
            if app_id in apps:
                continue
            try:
                with open(resolve_in_root(sysroot, os.path.join(d, fn)), encoding="utf-8", errors="replace") as f:
                    apps[app_id] = parse_desktop(f.read())
            except OSError:
                continue
    return {k: v for k, v in apps.items() if v}


def _score(q: str, app_id: str, a: dict) -> float:
    if not q:
        return 0.0
    qn, qc, qt = norm(q), compact(q), compact(translit(q))
    names = [a["name"], a["name_ru"], app_id, a["wmclass"]]
    extra = [a["generic"], a["generic_ru"], *a["keywords"]]
    best = 0.0
    for i, s in enumerate(names + extra):
        if not s:
            continue
        w = 1.0 if i < len(names) else 0.8
        sn, sc = norm(s), compact(s)
        if qc == sc or qt == compact(translit(s)):
            sc_ = 100
        elif sc.startswith(qc) or compact(translit(s)).startswith(qt):
            sc_ = 90 - min(len(sc) - len(qc), 20) * 0.5
        elif qc in sc or (len(qt) >= 3 and qt in compact(translit(s))):
            sc_ = 75
        elif qn and all(any(tok == p or p.startswith(tok) for p in sn.split()) for tok in qn.split()):
            sc_ = 70
        else:
            r = max(difflib.SequenceMatcher(None, qc, sc).ratio(),
                    difflib.SequenceMatcher(None, qt, compact(translit(s))).ratio())
            sc_ = r * 80 if r >= 0.6 else 0
        best = max(best, sc_ * w)
    return best


def find(query: str, apps: dict, limit: int = 5) -> list[tuple[str, float]]:
    """Лучшие совпадения (id, оценка 0–100) по убыванию; синонимы ALIASES — первыми."""
    q = strip_request(query)
    out: dict = {}
    alias = ALIASES.get(norm(q))
    if alias:
        if alias.startswith("@"):
            for app_id, a in apps.items():
                if alias[1:] in a["categories"]:
                    out[app_id] = 99.0
        elif alias in apps:
            out[alias] = 100.0
    for app_id, a in apps.items():
        s = _score(q, app_id, a)
        if s >= 50 and s > out.get(app_id, 0):
            out[app_id] = s
    ranked = sorted(out.items(), key=lambda kv: (-kv[1], len(apps[kv[0]]["name"]), kv[0]))
    return ranked[:limit]


def exec_argv(entry: dict, target: str = "") -> list[str]:
    """Exec без кодов полей; файл/ссылка — вместо %f/%F/%u/%U или в конец."""
    try:
        parts = shlex.split(entry["exec"])
    except ValueError as exc:
        raise LaunchError(f"неразборчивый Exec: {exc}") from exc
    out, used = [], False
    for p in parts:
        if p in ("%f", "%F", "%u", "%U"):
            if target and not used:
                out.append(target)
                used = True
            continue
        p = _FIELD.sub(lambda m: "%" if m.group(0) == "%%" else "", p)
        if p:
            out.append(p)
    if target and not used:
        out.append(target)
    if not out:
        raise LaunchError("пустой Exec")
    if out[0] == "env":  # Exec=env VAR=1 prog — оставляем как есть
        pass
    return (["qterminal", "-e", *out]) if entry.get("terminal") else out


def parse_environ(raw: bytes) -> dict:
    env = {}
    for item in raw.split(b"\0"):
        if b"=" in item:
            k, _, v = item.partition(b"=")
            env[k.decode(errors="replace")] = v.decode(errors="replace")
    return env


SESSION_KEYS = ("HOME", "USER", "LOGNAME", "SHELL", "PATH", "XDG_RUNTIME_DIR", "WAYLAND_DISPLAY", "DISPLAY",
                "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "XDG_CONFIG_DIRS", "XDG_DATA_DIRS", "QT_QPA_PLATFORM",
                "QT_QPA_PLATFORMTHEME", "XCURSOR_THEME", "XCURSOR_SIZE", "XKB_DEFAULT_LAYOUT", "XKB_DEFAULT_OPTIONS",
                "DBUS_SESSION_BUS_ADDRESS", "LANG", "LC_ALL", "LANGUAGE", "GTK_THEME", "MOZ_ENABLE_WAYLAND",
                "SAL_USE_VCLPLUGIN", "GDK_BACKEND", "XAUTHORITY")

# labwc выставляет DISPLAY (Xwayland) и шину D-Bus себе через setenv уже после старта, поэтому в
# /proc/<labwc>/environ их нет; берём у его потомков (lxqt-panel и т.п.). Без DISPLAY LibreOffice
# (только X11-плагин VCL) падает с «Can't open display».
INHERITED_KEYS = ("DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR")


def xwayland_display(cmdline: bytes | str) -> str:
    """Номер дисплея из командной строки Xwayland («Xwayland :1 -rootless …») или ''."""
    if isinstance(cmdline, bytes):
        cmdline = cmdline.decode(errors="replace")
    for tok in cmdline.replace("\0", " ").split():
        if re.fullmatch(r":\d+", tok):
            return tok
    return ""


def x_display_from_sockets(net_unix: str, fd_links) -> str:
    """DISPLAY по слушающим X11-сокетам процесса. labwc запускает Xwayland лениво (только при первом
    X-клиенте), сам держит /tmp/.X11-unix/X<N> и выставляет DISPLAY лишь себе (setenv), поэтому до
    запуска Xwayland узнать номер можно только по сокетам labwc. net_unix — текст /proc/net/unix,
    fd_links — цели ссылок /proc/<labwc>/fd/* («socket:[12345]»)."""
    inodes = {}
    for ln in net_unix.splitlines()[1:]:
        f = ln.split()
        if len(f) >= 8:
            m = re.search(r"/tmp/\.X11-unix/X(\d+)$", f[7])
            if m:
                inodes[f[6]] = ":" + m.group(1)
    for link in fd_links:
        m = re.fullmatch(r"socket:\[(\d+)\]", link or "")
        if m and m.group(1) in inodes:
            return inodes[m.group(1)]
    return ""


def proc_x_display(pid: int, proc: str = "/proc") -> str:
    """x_display_from_sockets для живого процесса (пусто, если нет прав или сокетов)."""
    try:
        net = open(f"{proc}/{pid}/net/unix").read()
        links = []
        for fd in os.listdir(f"{proc}/{pid}/fd"):
            try:
                links.append(os.readlink(f"{proc}/{pid}/fd/{fd}"))
            except OSError:
                continue
    except OSError:
        return ""
    return x_display_from_sockets(net, links)


def merge_child_env(compositor_env: dict, child_envs) -> dict:
    """Окружение композитора, дополненное переменными, которые видны только у его потомков."""
    env = dict(compositor_env)
    for k in INHERITED_KEYS:
        if env.get(k):
            continue
        for ch in child_envs:
            if ch.get(k):
                env[k] = ch[k]
                break
    return env


def session_env(compositor_env: dict, *, lang: str = "", home: str = "", user: str = "", wayland: dict | None = None) -> dict:
    """Окружение программы: переменные сеанса композитора + язык интерфейса ИИ-ОС (выбор пользователя важнее)."""
    env = {k: v for k, v in compositor_env.items() if k in SESSION_KEYS}
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin:/usr/local/sbin:/usr/sbin:/sbin")
    env.update(wayland or {})
    if home:
        env.setdefault("HOME", home)
    if user:
        env.setdefault("USER", user)
        env.setdefault("LOGNAME", user)
    env.setdefault("XDG_SESSION_TYPE", "wayland")
    env.setdefault("QT_QPA_PLATFORM", "wayland;xcb")
    env.setdefault("MOZ_ENABLE_WAYLAND", "1")
    if lang in ("ru", "en"):
        loc = "ru_RU.UTF-8" if lang == "ru" else "en_US.UTF-8"
        env.update(LANG=loc, LC_ALL=loc, LANGUAGE="ru_RU:ru" if lang == "ru" else "en_US:en")
    return env


def window_matches(win: dict, app_id: str, entry: dict) -> bool:
    """Окно этой программы: app_id/StartupWMClass/имя (LibreOffice: soffice, libreoffice-writer)."""
    wid, title = (win.get("app_id") or "").lower(), (win.get("title") or "").lower()
    keys = {app_id.lower(), app_id.lower().split(".")[-1], (entry.get("wmclass") or "").lower()}
    first = (shlex.split(entry["exec"])[0] if entry.get("exec") else "")
    keys.add(os.path.basename(first).lower())
    keys.discard("")
    if any(k == wid or (len(k) >= 4 and (k in wid or wid in k and len(wid) >= 4)) for k in keys):
        return True
    if wid.startswith("libreoffice") or wid == "soffice":
        return app_id.startswith("libreoffice")
    name = norm(entry.get("name", ""))
    return bool(name) and len(name) >= 4 and name in norm(title)


def new_windows(before: list[dict], after: list[dict]) -> list[dict]:
    seen = {(w.get("id"), w.get("app_id"), w.get("title")) for w in before}
    ids = {w.get("id") for w in before if w.get("id") is not None}
    return [w for w in after if (w.get("id") not in ids if w.get("id") is not None
                                 else (w.get("id"), w.get("app_id"), w.get("title")) not in seen)]


def render_list(apps: dict, query: str = "", limit: int = 40) -> str:
    items = [k for k, _ in find(query, apps, limit)] if query else sorted(apps, key=lambda k: apps[k]["name"].lower())
    lines = [f"- {k}: {apps[k]['name_ru'] or apps[k]['name']}" + (f" ({apps[k]['generic_ru'] or apps[k]['generic']})"
             if apps[k]["generic"] or apps[k]["generic_ru"] else "") for k in items[:limit]]
    return "\n".join(lines) or "ничего не найдено среди установленных программ"


def is_url(target: str) -> bool:
    return bool(re.match(r"^[a-z][a-z0-9+.-]*://", target or "", re.I)) or (target or "").startswith("mailto:")


PKG_HINTS = {"libreoffice": "libreoffice", "writer": "libreoffice-writer", "calc": "libreoffice-calc",
             "калькулятор": "galculator", "браузер": "firefox", "интернет": "firefox", "firefox": "firefox",
             "хром": "chromium", "chrome": "chromium", "gimp": "gimp", "vlc": "vlc", "видео": "mpv", "музыка": "audacious"}


def package_hint(query: str) -> str:
    """Что искать в репозитории, если программа не установлена («либр офис» → libreoffice)."""
    q = strip_request(query)
    alias = ALIASES.get(norm(q), "")
    if alias.startswith("libreoffice-") and alias != "libreoffice-startcenter":
        return alias  # «ворд» → libreoffice-writer, а не весь офис
    # самое конкретное слово важнее: «LibreOffice Writer» → libreoffice-writer
    for tok in sorted(norm(q).split(), key=lambda t: t in ("libreoffice", "либреофис")):
        a = ALIASES.get(tok, "")
        if a.startswith("libreoffice-") and a != "libreoffice-startcenter":
            return a
    for key in (norm(q), alias.lstrip("@").lower(), compact(translit(q))):
        if key in PKG_HINTS:
            return PKG_HINTS[key]
    t = compact(translit(q))
    best = max(PKG_HINTS, key=lambda k: difflib.SequenceMatcher(None, t, compact(translit(k))).ratio())
    if difflib.SequenceMatcher(None, t, compact(translit(best))).ratio() >= 0.7:
        return PKG_HINTS[best]
    return alias if alias and not alias.startswith("@") else (t or q)
