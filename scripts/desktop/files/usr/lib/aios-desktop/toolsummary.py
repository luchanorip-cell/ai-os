"""Одна строка статуса для вызова инструмента в чате: «✓ Установлен Калькулятор».

Чистый Python (без Qt): используется окном чата и панелью ассистента, покрыт тестами.
"""
from __future__ import annotations

import configparser
import glob
import os

APP_DIRS = ("/usr/share/applications", "/aios/sysroot/usr/share/applications")
KNOWN = {"ru": {"gnome-calculator": "Калькулятор", "galculator": "Калькулятор", "mousepad": "Блокнот",
                "featherpad": "Блокнот", "firefox": "Firefox", "chromium": "Chromium", "vlc": "VLC",
                "gimp": "GIMP", "libreoffice": "LibreOffice", "htop": "htop"},
         "en": {"gnome-calculator": "Calculator", "galculator": "Calculator", "mousepad": "Text editor"}}

_T = {
    "ru": dict(pkg_install=("Установлен", "Установлены"), pkg_remove=("Удалён", "Удалены"),
               snapshot_create="Снапшот создан", snapshot_list="Список снапшотов", snapshot_rollback="Система откачена",
               files_write="Сохранён файл", files_read="Прочитан файл", files_list="Просмотрена папка",
               files_delete="Удалено", shell="Выполнено", hw_info="Сведения о системе", process_list="Список процессов",
               process_kill="Процесс завершён", net_info="Сведения о сети", service_status="Состояние службы",
               service_restart="Служба перезапущена", logs_tail="Журнал прочитан", settings_get="Настройки прочитаны",
               settings_set="Настройка изменена", pkg_search="Поиск пакетов", system_whoami="Сведения о себе",
               gui_input="Ввод в окно", net_configure="Сеть настроена", gui_windows="Список окон",
               gui_window_action="Окно", gui_screenshot="Снимок экрана", memory_search="Поиск в памяти",
               memory_save="Запомнено", app_launch="Открыто", app_list="Список программ",
               fail="Не удалось", wait="Нужно разрешение", allowed="Разрешено", denied="Отменено", snap="снапшот",
               v_pkg_install="установить", v_pkg_remove="удалить", v_files_delete="удалить", v_shell="выполнить",
               v_files_write="записать", v_default="выполнить"),
    "en": dict(pkg_install=("Installed", "Installed"), pkg_remove=("Removed", "Removed"),
               snapshot_create="Snapshot created", snapshot_list="Snapshot list", snapshot_rollback="System rolled back",
               files_write="Saved file", files_read="Read file", files_list="Listed folder", files_delete="Deleted",
               shell="Ran", hw_info="System info", process_list="Process list", process_kill="Process stopped",
               net_info="Network info", service_status="Service status", service_restart="Service restarted",
               logs_tail="Log read", settings_get="Settings read", settings_set="Setting changed",
               pkg_search="Package search", system_whoami="About me", gui_input="Window input",
               net_configure="Network configured", gui_windows="Window list", gui_window_action="Window",
               gui_screenshot="Screenshot", memory_search="Memory search", memory_save="Remembered", app_launch="Opened", app_list="App list", fail="Failed", wait="Permission needed", allowed="Allowed", denied="Cancelled",
               snap="snapshot", v_pkg_install="install", v_pkg_remove="remove", v_files_delete="delete",
               v_shell="run", v_files_write="write", v_default="run"),
}


def app_name(pkg: str, lang: str = "ru", app_dirs=APP_DIRS) -> str:
    """Человеческое имя пакета: известное, Name[ru] из .desktop (Exec=<pkg>), иначе имя пакета."""
    if pkg in KNOWN.get(lang, {}):
        return KNOWN[lang][pkg]
    for d in app_dirs:
        for f in sorted(glob.glob(os.path.join(d, "*.desktop"))):
            cp = configparser.RawConfigParser(strict=False, interpolation=None)
            cp.optionxform = str
            try:
                cp.read(f, encoding="utf-8")
                de = cp["Desktop Entry"]
            except (configparser.Error, KeyError, UnicodeDecodeError, OSError):
                continue
            exe = os.path.basename((de.get("Exec") or "").split(" ")[0])
            if exe == pkg or os.path.basename(f)[:-8].lower() == pkg.lower():
                return de.get(f"Name[{lang}]") or de.get("Name") or pkg
    return pkg


def _pkgs(args) -> list[str]:
    a = args if isinstance(args, dict) else {}
    p = a.get("packages") or a.get("names") or []
    return [str(x) for x in p] if isinstance(p, list) else [str(p)]


def _obj(args) -> str:
    a = args if isinstance(args, dict) else {}
    for k in ("path", "name", "service", "cmd", "key", "pid", "label", "interface", "window", "query", "app", "target"):
        if a.get(k) not in (None, ""):
            v = str(a[k])
            return os.path.basename(v.rstrip("/")) or v if k == "path" else v
    return ""


def is_error(call: dict) -> bool:
    if call.get("exit_code") not in (None, 0):
        return True
    r = str(call.get("result", "")).lstrip()
    return r.startswith(("ошибка", "Отклонено", "error", "Ошибка"))


def state(call: dict, resolved: dict | None = None) -> str:
    """pending | allowed | denied | done | error. resolved: {pid: "allowed"|"denied"} из ленты."""
    if call.get("pending"):
        return (resolved or {}).get(call["pending"], "pending")
    return "error" if is_error(call) else "done"


def summarize(call: dict, lang: str = "ru", resolved: dict | None = None, app_dirs=APP_DIRS) -> str:
    t = _T.get(lang, _T["ru"])
    tool = str(call.get("tool") or "?")
    args = call.get("args")
    st = state(call, resolved)
    pkgs = _pkgs(args)
    names = ", ".join(app_name(p, lang, app_dirs) for p in pkgs[:4]) + (" …" if len(pkgs) > 4 else "")
    obj = names if tool.startswith("pkg_") else _obj(args)
    if len(obj) > 48:
        obj = obj[:47] + "…"
    if st in ("pending", "allowed", "denied"):
        verb = t.get("v_" + tool, t["v_default"])
        icon, head = {"pending": ("⏸", t["wait"]), "allowed": ("✔", t["allowed"]), "denied": ("⨯", t["denied"])}[st]
        return f"{icon} {head}: {verb} {obj or tool}".rstrip()
    if st == "error":
        verb = t.get("v_" + tool, t["v_default"])
        return f"✗ {t['fail']}: {verb} {obj or tool}".rstrip()
    label = t.get(tool, tool)
    if isinstance(label, tuple):
        label = label[1 if len(pkgs) > 1 else 0]
    line = f"✓ {label}" + (f" {obj}" if obj and tool not in ("snapshot_create", "hw_info", "snapshot_list") else "")
    if call.get("snapshot") and tool != "snapshot_create":
        line += f"  · {t['snap']}"
    return line


def details(call: dict) -> str:
    import json
    args = json.dumps(call.get("args"), ensure_ascii=False)
    res = str(call.get("result", ""))
    try:  # JSON-результат — с отступами
        res = json.dumps(json.loads(res), ensure_ascii=False, indent=1)
    except (ValueError, TypeError):
        pass
    res = res[:1500] + ("…" if len(res) > 1500 else "")
    extra = f"\nполитика: {call['policy']}" if call.get("policy") else ""
    return f"{call.get('tool', '?')} {args}{extra}\n→ {res}"


def resolutions(entries: list[dict]) -> dict:
    """{pid: "allowed"|"denied"} по записям ленты: ответ /api/confirm несёт resolved=pid."""
    out = {}
    for e in entries:
        pid = e.get("resolved")
        if pid:
            out[pid] = "allowed" if any(c.get("resolved") == pid or c.get("tool") for c in e.get("tool_calls") or []) \
                else "denied"
    return out
