"""Список приложений для меню «Пуск» и строки ввода: .desktop из каталогов XDG, без Qt."""
import glob
import os

import start_menu_model as SM

DIRS = ("~/.local/share/applications", "/usr/local/share/applications", "/usr/share/applications")


def load_apps(lang: str = "ru", dirs=DIRS) -> dict:
    """id → запись parse_desktop; каталог выше в списке важнее (переименованные копии ИИ-ОС в /usr/local)."""
    apps: dict = {}
    for d in dirs:
        for path in sorted(glob.glob(os.path.join(os.path.expanduser(d), "*.desktop"))):
            app_id = os.path.basename(path)[:-8]
            if app_id in apps:
                continue
            try:
                text = open(path, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            entry = SM.parse_desktop(text, "ru_RU" if lang == "ru" else "en_US")
            if entry:
                # поиск на обоих языках: «term» находит «Терминал», «терм» — Terminal
                other = SM.parse_desktop(text, "en_US" if lang == "ru" else "ru_RU") or {}
                entry["name_other"] = other.get("name", "")
                extra = [x for x in (other.get("name", ""), other.get("generic", "")) if x and x != entry["name"]]
                entry["keywords"] = list(entry.get("keywords", [])) + extra + list(other.get("keywords", []))
            apps[app_id] = entry  # None — скрытое приложение, но перекрывает пакетное с тем же id
    return {k: v for k, v in apps.items() if v}


def for_askbar(apps: dict) -> list[dict]:
    """Формат match_apps: name — английское/основное, name_ru — локализованное."""
    out = []
    for app_id, a in apps.items():
        out.append({"id": app_id, "name": a.get("name_other") or a["name"], "name_ru": a["name"],
                    "keywords": a.get("keywords", []) + ([a["generic"]] if a.get("generic") else []), "exec": a["exec"]})
    return out


def argv(entry: dict) -> list[str]:
    cmd = SM.clean_exec(entry["exec"])
    return (["qterminal", "-e"] + cmd) if entry.get("terminal") else cmd
