#!/usr/bin/python3
"""Генерация конфигов рабочего стола ИИ-ОС (labwc) (дизайн-система, оболочка, приложения, раскладки).

Выполняется внутри chroot /aios/sysroot перед запуском labwc. Пишет ~/.config/{labwc,waybar,foot,fuzzel},
команды aios-* в /usr/local/bin и тему (CSS/QML/JSON дизайн-системы) в /usr/share/aios/theme.
"""
import json
import os
import sys

sys.path.insert(0, "/usr/lib/aios-host/modules")

import yaml  # noqa: E402

from aios import design_system as ds, desktop_apps as apps, desktop_shell as shell, keyboard  # noqa: E402

HOME = os.environ.get("HOME", "/root")
CFG = "/aios-etc/aios.yaml"


def write(path: str, text: str, mode: int = 0o644) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, mode)


def main() -> None:
    cfg = yaml.safe_load(open(CFG)) if os.path.exists(CFG) else {}
    lang = (cfg.get("ui") or {}).get("lang", "ru")
    kb = cfg.get("keyboard") or keyboard.default_config_for_language(lang)
    theme = ds.THEMES["dark"]
    # labwc: горячие клавиши и раскладки
    write(f"{HOME}/.config/labwc/rc.xml", shell.render_labwc_rc(shell.DEFAULT_SHORTCUTS, font="Inter", font_size=11))
    env = keyboard.render_labwc_environment(kb)
    env += "WLR_RENDERER=pixman\nWLR_NO_HARDWARE_CURSORS=1\nQT_QPA_PLATFORM=wayland\nQT_QUICK_BACKEND=software\n"
    env += f"LANG={'ru_RU.UTF-8' if lang == 'ru' else 'en_US.UTF-8'}\nXCURSOR_THEME=Adwaita\n"
    write(f"{HOME}/.config/labwc/environment", env)
    write(f"{HOME}/.config/labwc/autostart",
          f"swaybg -c '{theme['bg']}' >/dev/null 2>&1 &\n"
          "waybar >/tmp/waybar.log 2>&1 &\n"
          "mako >/dev/null 2>&1 &\n"
          "/usr/local/bin/aios-chat >/tmp/aios-chat-qt.log 2>&1 &\n")
    write(f"{HOME}/.config/labwc/menu.xml", """<?xml version="1.0"?>
<openbox_menu><menu id="root-menu" label="ИИ-ОС">
<item label="Чат с ИИ"><action name="Execute"><command>aios-chat</command></action></item>
<item label="Терминал"><action name="Execute"><command>foot</command></action></item>
<item label="Проводник"><action name="Execute"><command>aios-files</command></action></item>
<item label="Приложения"><action name="Execute"><command>aios-launcher</command></action></item>
<item label="Настройки модели"><action name="Execute"><command>aios-settings</command></action></item>
</menu></openbox_menu>
""")
    # панель (снизу, лаунчер, чат, раскладка, сеть, часы)
    panel = shell.DEFAULT_PANEL
    waybar = {"layer": "top", "position": panel["position"], "height": 36,
              "modules-left": ["custom/launcher", "wlr/taskbar"], "modules-center": ["custom/chat"],
              "modules-right": ["custom/layout", "network", "memory", "cpu", "clock"],
              "custom/launcher": {"format": "  ИИ-ОС", "on-click": "aios-launcher", "tooltip": False},
              "custom/chat": {"format": "💬 Чат с ИИ" if lang == "ru" else "💬 AI chat", "on-click": "aios-chat"},
              "custom/layout": {"exec": "cat /run/aios/layout 2>/dev/null || echo " + kb["layouts"][0].upper(),
                                "interval": 1, "format": "⌨ {}"},
              "wlr/taskbar": {"on-click": "activate"},
              "network": {"format-ethernet": "🖧 {ipaddr}", "format-disconnected": "нет сети"},
              "memory": {"format": "RAM {percentage}%"}, "cpu": {"format": "CPU {usage}%"},
              "clock": {"format": "{:%H:%M  %d.%m}"}}
    write(f"{HOME}/.config/waybar/config", json.dumps(waybar, ensure_ascii=False, indent=1))
    write(f"{HOME}/.config/waybar/style.css",
          f"* {{ font-family: Inter, 'DejaVu Sans'; font-size: 13px; }}\n"
          f"window#waybar {{ background: {theme['surface']}; color: {theme['text']}; }}\n"
          f"#custom-launcher, #custom-chat {{ padding: 0 12px; color: {theme['accent']}; }}\n"
          f"#custom-layout, #network, #memory, #cpu, #clock {{ padding: 0 10px; }}\n")
    # терминал и лаунчер
    ansi = ["#1b2434", "#f87171", "#4ade80", "#facc15", "#60a5fa", "#c084fc", "#22d3ee", "#e5e7eb",
            "#667894", "#fca5a5", "#86efac", "#fde68a", "#93c5fd", "#d8b4fe", "#67e8f9", "#ffffff"]
    write(f"{HOME}/.config/foot/foot.ini",
          apps.render_foot_ini(theme={"background": theme["bg"], "foreground": theme["text"], "ansi": ansi},
                               font="JetBrains Mono", size=11))
    write(f"{HOME}/.config/fuzzel/fuzzel.ini",
          f"[main]\nfont=Inter:size=12\nprompt=ИИ-ОС> \n[colors]\nbackground={theme['surface'][1:]}ee\n"
          f"text={theme['text'][1:]}ff\nselection={theme['accent'][1:]}ff\n")
    # дизайн-система
    os.makedirs("/usr/share/aios/theme", exist_ok=True)
    ds.write_all("/usr/share/aios/theme")
    # команды действий
    cmds = {"aios-chat": "exec python3 /usr/lib/aios-host/aios-chat-qt.py \"$@\"",
            "aios-settings": "exec python3 /usr/lib/aios-host/aios-chat-qt.py --settings",
            "aios-files": "exec pcmanfm-qt \"${1:-$HOME}\"",
            "aios-launcher": "exec fuzzel",
            "aios-terminal": "exec foot",
            "aios-lock": "exit 0",
            "aios-screenshot": "exec grim /tmp/screenshot-$(date +%s).png",
            "aios-notifications": "exec makoctl restore"}
    for name, body in cmds.items():
        write(f"/usr/local/bin/{name}", "#!/bin/sh\n" + body + "\n", 0o755)


if __name__ == "__main__":
    main()
