#!/usr/bin/python3
"""Настройка рабочего стола ИИ-ОС (LXQt 2 на labwc) для пользователя сессии.

Запускается от root перед стартом композитора (session.sh). Пишет конфиги в ~/.config пользователя:
labwc (окна, горячие клавиши, автозапуск, раскладки), LXQt (тема, панель, меню «Пуск»), pcmanfm-qt (рабочий стол с
иконками), qterminal, ярлыки на рабочем столе. Управляемые файлы перезаписываются только при смене версии
DESKTOP_VERSION (пользовательские правки сохраняются); раскладки и окружение — при каждом входе.
"""
import argparse
import json
import os
import pwd
import sys

sys.path.insert(0, "/usr/lib/aios-host/modules")
try:
    from aios import keyboard  # модуль раскладок из образа
except Exception:  # noqa: BLE001
    keyboard = None
try:
    import yaml
except Exception:  # noqa: BLE001
    yaml = None
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import i18n  # noqa: E402

DESKTOP_VERSION = "9"  # 9: панель ассистента, строка ввода, меню «Пуск», тема иконок AIOS (пачка A)
CFG = "/aios-etc/aios.yaml"
WALL = "/usr/share/aios/wallpapers/aios-aurora.jpg"
APPS = "/usr/share/applications"

T = {l: i18n.table(l) for l in i18n.LANGS}  # строки — в общем словаре i18n.py


class Writer:
    def __init__(self, home: str, uid: int, gid: int, managed: bool):
        self.home, self.uid, self.gid, self.managed = home, uid, gid, managed

    def _mk(self, path: str) -> None:
        d = os.path.dirname(path)
        parts = []
        while d and d != self.home and not os.path.isdir(d):
            parts.append(d)
            d = os.path.dirname(d)
        for p in reversed(parts):
            os.makedirs(p, exist_ok=True)
            if p.startswith(self.home):
                os.chown(p, self.uid, self.gid)

    def put(self, rel: str, text: str, *, always: bool = False, mode: int = 0o644) -> None:
        path = os.path.join(self.home, rel)
        if not always and not self.managed and os.path.exists(path):
            return
        self._mk(path)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(path, mode)
        os.chown(path, self.uid, self.gid)

    def positions(self, items: list[str], top: int = 18, left: int = 18, step: int = 136) -> None:
        """Порядок иконок рабочего стола (pcmanfm-qt desktop-items-0.conf), только при первой настройке."""
        text = "".join(f"[{n}]\npos=@Point({left} {top + i * step})\n\n" for i, n in enumerate(items))
        # под Wayland pcmanfm-qt хранит позиции по имени выхода (Hyper-V: Virtual-1, QEMU virtio: Virtual-1/HDMI-A-1)
        for out in ("0", "Virtual-1", "HEADLESS-1", "HDMI-A-1", "VGA-1", "Unknown-1", "eDP-1", "DP-1"):
            self.put(f".config/pcmanfm-qt/lxqt/desktop-items-{out}.conf", text)


def stamp_version(stamp: str) -> str:
    """'8ru' → '8' (в метке версия и язык)."""
    return stamp[:-2] if stamp.endswith(i18n.LANGS) else stamp


def set_ini_key(text: str, section: str, key: str, value: str) -> str:
    """Заменить или добавить key=value в секции INI, не трогая остальное."""
    lines = text.splitlines()
    cur, sec_at, done = None, None, False
    for i, ln in enumerate(lines):
        st = ln.strip()
        if st.startswith("[") and st.endswith("]"):
            if cur == section and not done:
                lines.insert(i, f"{key}={value}")
                done = True
                break
            cur = st[1:-1]
            if cur == section:
                sec_at = i
        elif cur == section and st.split("=", 1)[0].strip() == key:
            lines[i] = f"{key}={value}"
            done = True
            break
    if not done:
        if sec_at is None:
            lines += ([""] if lines else []) + [f"[{section}]"]
        lines.append(f"{key}={value}")
    return "\n".join(lines) + "\n"


HIDE_PLACES = ("computer:///", "network:///")  # места боковой панели pcmanfm-qt, требующие gvfs


def get_ini_key(text: str, section: str, key: str):
    """Значение key в секции INI или None."""
    cur = None
    for ln in text.splitlines():
        st = ln.strip()
        if st.startswith("[") and st.endswith("]"):
            cur = st[1:-1]
        elif cur == section and "=" in st and st.split("=", 1)[0].strip() == key:
            return st.split("=", 1)[1].strip()
    return None


def hidden_places(value) -> list[str]:
    """HiddenPlaces из settings.conf (список QSettings: «a, b» или @Invalid()) → список адресов."""
    if not value or value.startswith("@"):
        return []
    return [x.strip().strip('"') for x in value.split(",") if x.strip()]


UNSUPPORTED = ("computer:", "network:", "smb:", "mtp:", "afc:", "admin:")  # схемы gvfs — у нас gvfs нет


def fix_unsupported(home: str, desk: str, uid: int, gid: int) -> list[str]:
    """Каждый сеанс: проводник и рабочий стол не ссылаются на computer:///, network:/// и др. схемы gvfs
    («Operation not supported»). Боковая панель — без «Компьютер»/«Сеть», ярлыки — на aios-computer (/)."""
    fixed = []
    conf = os.path.join(home, ".config/pcmanfm-qt/lxqt/settings.conf")
    if os.path.exists(conf):
        text = old = open(conf, encoding="utf-8").read()
        for sec, k, v in (("Places", "PlacesComputer", "false"), ("Places", "PlacesNetwork", "false"),
                          ("Desktop", "DesktopShortcuts", "")):
            text = set_ini_key(text, sec, k, v)
        # pcmanfm-qt 2.x не знает PlacesComputer/PlacesNetwork: скрытые места — список адресов HiddenPlaces
        hidden = hidden_places(get_ini_key(text, "Places", "HiddenPlaces"))
        want = hidden + [u for u in HIDE_PLACES if u not in hidden]
        if want != hidden or get_ini_key(text, "Places", "HiddenPlaces") is None:
            text = set_ini_key(text, "Places", "HiddenPlaces", ", ".join(want))
        if text != old:
            open(conf, "w", encoding="utf-8").write(text)
            fixed.append(conf)
    ddir = os.path.join(home, desk)
    for name in sorted(os.listdir(ddir)) if os.path.isdir(ddir) else []:
        p = os.path.join(ddir, name)
        if not name.endswith(".desktop") or not os.path.isfile(p):
            continue
        try:
            text = open(p, encoding="utf-8").read()
        except (OSError, UnicodeDecodeError):
            continue
        if any(f"URL={sch}" in text or f"Exec=pcmanfm-qt {sch}" in text for sch in UNSUPPORTED):
            text = "".join(("URL=/usr/share/applications/aios-computer.desktop\n" if ln.startswith("URL=") else
                            "Exec=pcmanfm-qt /\n" if ln.startswith("Exec=pcmanfm-qt ") else ln)
                           for ln in text.splitlines(True))
            open(p, "w", encoding="utf-8").write(text)
            os.chown(p, uid, gid)
            fixed.append(p)
    for bm in (".config/gtk-3.0/bookmarks", ".gtk-bookmarks"):
        p = os.path.join(home, bm)
        if os.path.exists(p):
            lines = open(p, encoding="utf-8", errors="replace").read().splitlines(True)
            keep = [ln for ln in lines if not ln.startswith(UNSUPPORTED)]
            if keep != lines:
                open(p, "w", encoding="utf-8").writelines(keep)
                fixed.append(p)
    return fixed


def load_cfg() -> dict:
    if yaml and os.path.exists(CFG):
        try:
            return yaml.safe_load(open(CFG)) or {}
        except Exception:  # noqa: BLE001
            return {}
    return {}


def kb_env(cfg: dict, lang: str) -> tuple[str, dict]:
    kb = cfg.get("keyboard")
    if keyboard:
        kb = kb or keyboard.default_config_for_language(lang)
        try:
            return keyboard.render_labwc_environment(kb), kb
        except Exception:  # noqa: BLE001
            pass
    kb = kb or {"layouts": ["us", "ru"], "hotkey": "alt_shift"}
    opts = {"alt_shift": "grp:alt_shift_toggle", "ctrl_shift": "grp:ctrl_shift_toggle",
            "super_space": "grp:win_space_toggle"}.get(kb.get("hotkey"), "grp:alt_shift_toggle")
    return (f"XKB_DEFAULT_MODEL=pc105\nXKB_DEFAULT_LAYOUT={','.join(kb['layouts'])}\n"
            f"XKB_DEFAULT_OPTIONS={opts}\n"), kb


# Окна оболочки: место задаёт композитор — клиент на Wayland не может сам встать к краю экрана.
SYSMON_RULES = "".join(
    f'''    <windowRule identifier="aios-sysmon-{c}" serverDecoration="no" skipTaskbar="yes" skipWindowSwitcher="yes">
      <action name="ToggleAlwaysOnBottom"/>
      <action name="ToggleOmnipresent"/>
      <action name="MoveToEdge" direction="{h}" snapWindows="no"/>
      <action name="MoveToEdge" direction="{v}" snapWindows="no"/>
      <action name="MoveRelative" x="{dx}" y="{dy}"/>
    </windowRule>
''' for c, h, v, dx, dy in (("top-right", "right", "up", -18, 18), ("top-left", "left", "up", 18, 18),
                              ("bottom-right", "right", "down", -18, -18), ("bottom-left", "left", "down", 18, -18)))
WINDOW_RULES = SYSMON_RULES + """    <windowRule identifier="aios-panel" serverDecoration="no" skipTaskbar="yes" skipWindowSwitcher="yes">
      <action name="MoveToEdge" direction="right" snapWindows="no"/>
      <action name="MoveToEdge" direction="up" snapWindows="no"/>
      <action name="ToggleAlwaysOnTop"/>
    </windowRule>
    <windowRule identifier="aios-askbar" serverDecoration="no" skipTaskbar="yes" skipWindowSwitcher="yes">
      <action name="ToggleAlwaysOnBottom"/>
      <action name="ToggleOmnipresent"/>
      <action name="MoveToEdge" direction="up" snapWindows="no"/>
      <action name="MoveRelative" x="0" y="72"/>
    </windowRule>
    <windowRule identifier="aios-start" serverDecoration="no" skipTaskbar="yes" skipWindowSwitcher="yes">
      <action name="MoveToEdge" direction="left" snapWindows="no"/>
      <action name="MoveToEdge" direction="down" snapWindows="no"/>
      <action name="ToggleAlwaysOnTop"/>
    </windowRule>"""

ICON_THEME = "AIOS" if os.path.exists("/usr/share/icons/AIOS/index.theme") else "Papirus-Dark"


def labwc_rc(chat_key: str) -> str:
    binds = [
        (chat_key, "aios-chat --panel --toggle"), ("W-c", "aios-chat --toggle"), ("W-e", "pcmanfm-qt"),
        ("W-s", "aios-start"), ("W-slash", "aios-askbar"),
        ("W-t", "qterminal"), ("C-A-t", "qterminal"), ("W-Return", "qterminal"), ("W-i", "aios-settings"),
        ("W-comma", "aios-settings"), ("W-r", "lxqt-runner"), ("Print", "aios-screenshot"),
        ("W-x", "aios-power"), ("C-A-Delete", "aios-power"),
    ]
    # через aios-run: программа получает текущий язык (locale.env), а не язык, с которым стартовал labwc
    kb = "\n".join(f'    <keybind key="{k}"><action name="Execute" command="aios-run {c}"/></keybind>' for k, c in binds)
    # одиночное нажатие Super открывает «Пуск» (onRelease: не срабатывает, если Super был частью сочетания)
    kb += '\n    <keybind key="Super_L" onRelease="yes"><action name="Execute" command="aios-run aios-start"/></keybind>'
    return f"""<?xml version="1.0"?>
<labwc_config>
  <core><decoration>server</decoration><gap>0</gap><adaptiveSync>no</adaptiveSync><reuseOutputMode>yes</reuseOutputMode></core>
  <placement><policy>center</policy></placement>
  <theme>
    <name>AIOS</name><cornerRadius>10</cornerRadius><dropShadows>yes</dropShadows>
    <titlebar><layout>icon:iconify,max,close</layout><showTitle>yes</showTitle></titlebar>
    <font place="ActiveWindow"><name>Inter</name><size>10</size><weight>bold</weight></font>
    <font place="InactiveWindow"><name>Inter</name><size>10</size><weight>normal</weight></font>
    <font place="MenuItem"><name>Inter</name><size>10</size></font>
    <font place="OnScreenDisplay"><name>Inter</name><size>11</size></font>
  </theme>
  <windowSwitcher preview="yes" outlines="yes">
    <osd show="yes" style="classic"/>
    <fields><field content="icon" width="5%"/><field content="title" width="95%"/></fields>
  </windowSwitcher>
  <snapping><range inner="12" outer="12"/><overlay enabled="yes"/><topMaximize>yes</topMaximize></snapping>
  <focus><followMouse>no</followMouse><raiseOnFocus>no</raiseOnFocus></focus>
  <keyboard>
    <repeatRate>30</repeatRate><repeatDelay>400</repeatDelay><numlock>on</numlock>
{kb}
    <keybind key="A-Tab"><action name="NextWindow"/></keybind>
    <keybind key="A-S-Tab"><action name="PreviousWindow"/></keybind>
    <keybind key="A-F4"><action name="Close"/></keybind>
    <keybind key="W-Up"><action name="ToggleMaximize"/></keybind>
    <keybind key="W-F11"><action name="ToggleFullscreen"/></keybind>
    <keybind key="W-Down"><action name="Iconify"/></keybind>
    <keybind key="W-Left"><action name="SnapToEdge" direction="left"/></keybind>
    <keybind key="W-Right"><action name="SnapToEdge" direction="right"/></keybind>
    <keybind key="W-d"><action name="ToggleShowDesktop"/></keybind>
  </keyboard>
  <mouse>
    <doubleClickTime>400</doubleClickTime>
    <default/>
    <context name="Root">
      <mousebind button="Left" action="Press"/>
      <mousebind button="Right" action="Press"/>
      <mousebind button="Middle" action="Press"/>
    </context>
  </mouse>
  <libinput><device category="default"><naturalScroll>no</naturalScroll><tap>yes</tap></device></libinput>
  <windowRules>
    <windowRule identifier="aios-power" skipTaskbar="yes" skipWindowSwitcher="yes"/>
{WINDOW_RULES}
  </windowRules>
</labwc_config>
"""


def desktop_entry(name_ru, name_en, exec_, icon, comment_ru="", comment_en="", cats="", keywords="") -> str:
    out = ["[Desktop Entry]", "Type=Application", f"Name={name_en}", f"Name[ru]={name_ru}", f"Exec={exec_}",
           f"Icon={icon}", "Terminal=false"]
    if comment_en:
        out += [f"Comment={comment_en}", f"Comment[ru]={comment_ru}"]
    if cats:
        out.append(f"Categories={cats}")
    if keywords:
        out.append(f"Keywords={keywords}")
    return "\n".join(out) + "\n"


def app(name: str) -> str:
    """Путь .desktop: переименованная копия ИИ-ОС в /usr/local/share/applications важнее пакетной."""
    local = f"/usr/local/share/applications/{name}.desktop"
    return local if os.path.exists(local) else f"{APPS}/{name}.desktop"


def has_sound() -> bool:
    try:
        return "no soundcards" not in open("/proc/asound/cards").read()
    except OSError:
        return False


def panel_conf(t: dict, lang: str) -> str:
    sound = ("[volume]\ntype=volume\nalignment=Right\ndevice=0\nshowKeyboardNotifications=false\n" if has_sound() else
             "[volume]\ntype=customcommand\nalignment=Right\nicon=audio-volume-muted\ncommand=\ntext=\n"
             "runWithBash=false\nclick=notify-send -a ИИ-ОС -i audio-volume-muted ИИ-ОС \"%s\"\nrepeat=false\n" %
             i18n.tr("no_sound", lang))
    return f"""[General]
__userfile__=true
iconTheme=

[panel1]
alignment=-1
animation-duration=120
background-color=@Variant(\\0\\0\\0\\x43\\x1\\xff\\xff\\f\\f\\x11\\x11\\x1f\\x1f\\0\\0)
background-image=
desktop=0
font-color=@Variant(\\0\\0\\0\\x43\\x1\\xff\\xff\\xe8\\xe8\\xec\\xec\\xf8\\xf8\\0\\0)
hidable=false
iconSize=26
lineCount=1
lockPanel=true
opacity=100
panelSize=50
position=Bottom
reserve-space=true
show-delay=0
visible-margin=true
width=100
width-percent=true
plugins=startmenu, quicklaunch, taskbar, statusnotifier, layout, networkmonitor, volume, worldclock, power

[startmenu]
type=customcommand
alignment=Left
runWithBash=false
icon=/usr/share/aios/brand/logo.svg
command=
text=
click=aios-start
repeat=false

[quicklaunch]
type=quicklaunch
alignment=Left
apps\\size=3
apps\\1\\desktop={APPS}/aios-chat.desktop
apps\\2\\desktop={app('pcmanfm-qt')}
apps\\3\\desktop={app('qterminal')}

[taskbar]
type=taskbar
alignment=Left
buttonStyle=IconText
buttonWidth=230
buttonHeight=100
closeOnMiddleClick=true
groupingEnabled=true
showGroupOnHover=true
iconByClass=true
raiseOnCurrentDesktop=true
showOnlyCurrentScreenTasks=false
autoRotate=true

[statusnotifier]
type=statusnotifier
alignment=Right

[layout]
type=customcommand
alignment=Right
command=aios-tray layout
outputFormat=2
click=aios-layout next
repeat=true
repeatTimer=1
maxWidth=60
runWithBash=false

[networkmonitor]
type=customcommand
alignment=Right
command=aios-tray net
outputFormat=2
click=aios-tray net-info
repeat=true
repeatTimer=5
runWithBash=false

{sound}
[worldclock]
type=worldclock
alignment=Right
formatType=custom
customFormat="'<b>'HH:mm'</b><br/><font size=\\"-2\\">'dd.MM.yyyy'</font>'"
timeZones\\size=1
timeZones\\1\\timeZone=local
defaultTimeZone=
showWeekNumber=true
autoRotate=true

[power]
type=customcommand
runWithBash=false
alignment=Right
icon=/usr/share/icons/hicolor/scalable/apps/aios-power.svg
command=
text=
click=aios-power
repeat=false
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", default="root")
    ap.add_argument("--home", default="/root")
    ap.add_argument("--lang", default="ru")
    a = ap.parse_args()
    lang = "en" if a.lang.startswith("en") else "ru"
    t = T[lang]
    try:
        pw = pwd.getpwnam(a.user)
        uid, gid = pw.pw_uid, pw.pw_gid
    except KeyError:
        uid = gid = 0
    stamp = os.path.join(a.home, ".config/aios/desktop-version")
    old = open(stamp).read().strip() if os.path.exists(stamp) else ""
    # смена только языка не перезаписывает настройки пользователя (панель, позиции значков): языковые ключи
    # обновляются точечно ниже; полная перезапись — только при новой версии DESKTOP_VERSION
    w = Writer(a.home, uid, gid, managed=(stamp_version(old) != DESKTOP_VERSION))
    cfg = load_cfg()
    tz = open("/etc/timezone").read().strip() if os.path.exists("/etc/timezone") else ""
    if tz and os.path.exists(f"/usr/share/zoneinfo/{tz}") and not os.path.exists("/etc/localtime"):
        os.symlink(f"/usr/share/zoneinfo/{tz}", "/etc/localtime")
    env, kb = kb_env(cfg, lang)
    chat_key = "W-a" if kb.get("hotkey") == "super_space" else "W-space"

    # --- labwc ---------------------------------------------------------------------------------------
    env += ("XCURSOR_THEME=Adwaita\nXCURSOR_SIZE=24\nQT_QPA_PLATFORMTHEME=lxqt\n"
            "XDG_CURRENT_DESKTOP=LXQt:labwc:wlroots\n")
    env += i18n.env_file_text(lang)  # язык сеанса (labwc и всё, что он запускает)
    w.put(".config/labwc/environment", env, always=True)
    w.put(i18n.ENV_FILE, i18n.env_file_text(lang), always=True)
    w.put(".config/labwc/rc.xml", labwc_rc(chat_key), always=True)
    autostart = [
        "pcmanfm-qt --desktop --profile=lxqt >/tmp/aios-desktop-$USER.log 2>&1 &",
        "lxqt-panel >/tmp/aios-panel-$USER.log 2>&1 &",
        "lxqt-notificationd >/dev/null 2>&1 &",
        "aios-run aios-chat --background >/tmp/aios-chat-$USER.log 2>&1 &",
        "aios-run aios-chat --panel --background >/tmp/aios-panel-chat-$USER.log 2>&1 &",
        "(sleep 2; aios-run aios-askbar) >/tmp/aios-askbar-$USER.log 2>&1 &",
        "(sleep 4; aios-welcome) >/dev/null 2>&1 &",
        "(sleep 3; aios-run aios-sysmon) >/tmp/aios-sysmon-$USER.log 2>&1 &",  # виджет показателей, если включён
    ]
    w.put(".config/labwc/autostart", "\n".join(autostart) + "\n", always=True)
    w.put(".config/labwc/menu.xml", i18n.labwc_menu_xml(lang), always=True)

    # --- LXQt: тема, палитра, шрифты, иконки ---------------------------------------------------------
    w.put(".config/lxqt/lxqt.conf", f"""[General]
__userfile__=true
icon_theme={ICON_THEME}
icon_follow_color_scheme=true
theme=aios
single_click_activate=false
tool_button_style=ToolButtonTextBesideIcon
palette_override=true
language={'ru_RU' if lang == 'ru' else 'en_US'}

[Palette]
base_color=#0f1629
highlight_color=#5b5bf0
highlighted_text_color=#ffffff
link_color=#8fb2ff
link_visited_color=#c4a8ff
text_color=#e8ecf8
window_color=#141b31
window_text_color=#e8ecf8
tooltip_base_color=#1a2440
tooltip_text_color=#e8ecf8

[Qt]
font="Inter,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1"
fixedFont="JetBrains Mono,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1"
doubleClickInterval=400
style=Fusion
wheelScrollLines=3
cursorFlashTime=1000

[Environment]
TERM=qterminal
BROWSER=
GTK_CSD=0
""")
    lxqt_conf = os.path.join(a.home, ".config/lxqt/lxqt.conf")
    w.put(".config/lxqt/lxqt.conf", set_ini_key(open(lxqt_conf, encoding="utf-8").read(), "General", "language",
                                                 "ru_RU" if lang == "ru" else "en_US"), always=True)
    w.put(".config/lxqt/panel.conf", panel_conf(t, lang))
    w.put(".config/lxqt/notifications.conf", "[General]\nplacement=top-right\nserver_decides=5\nspacing=8\nwidth=360\n"
          "__userfile__=true\n")
    w.put(".config/lxqt/session.conf", "[General]\n__userfile__=true\nwindow_manager=labwc\n")
    w.put(".config/lxqt/lxqt-runner.conf", "[General]\n__userfile__=true\nshowOnTop=true\n")
    w.put(".config/gtk-3.0/settings.ini", "[Settings]\ngtk-application-prefer-dark-theme=1\ngtk-icon-theme-name=" + ICON_THEME + "\n"
          "gtk-font-name=Inter 10\ngtk-cursor-theme-name=Adwaita\n")

    # --- pcmanfm-qt: рабочий стол и проводник ---------------------------------------------------------
    w.put(".config/pcmanfm-qt/lxqt/settings.conf", f"""[Behavior]
SingleClick=false
QuickExec=true
ConfirmDelete=true
NoUsbTrash=false
UseTrash=true
BookmarkOpenMethod=current_tab

[Desktop]
Wallpaper={WALL}
WallpaperMode=zoom
LastSlide=
BgColor=#0b1020
FgColor=#f1f5ff
ShadowColor=#000000
Font="Inter,10,-1,5,500,0,0,0,0,0,0,0,0,0,0,1"
DesktopIconSize=56
DesktopShortcuts=
ShowHidden=false
SortOrder=ascending
SortColumn=name
SortFolderFirst=true
DesktopCellMargins=@Size(14 10)
WorkAreaMargins=18, 18, 18, 18
OpenWithDefaultFileManager=false
AllSticky=false

[FolderView]
Mode=icon
ShowHidden=false
SortOrder=ascending
SortColumn=name
SortFolderFirst=true
BigIconSize=64
SmallIconSize=24
SidePaneIconSize=22
ThumbnailIconSize=128
ShowFilter=false

[Places]
PlacesHome=true
PlacesDesktop=true
PlacesApplications=true
PlacesTrash=true
PlacesRoot=true
HiddenPlaces=computer:///, network:///
PlacesComputer=false
PlacesNetwork=false

[System]
Terminal=qterminal
Archiver=lxqt-archiver
FallbackIconThemeName=Papirus-Dark
SIUnit=false

[Window]
AlwaysShowTabs=false
FixedWidth=1180
FixedHeight=720
LastWindowWidth=1180
LastWindowHeight=720
RememberWindowSize=true
ShowMenuBar=false
SplitView=false
SidePaneMode=places
SidePaneVisible=true
ShowTabClose=true
PathBarButtons=true
""")
    # --- qterminal -------------------------------------------------------------------------------------
    w.put(".config/qterminal.org/qterminal.ini", """[General]
AskOnExit=false
BoldIntense=true
colorScheme=AIOS
showTerminalSizeHint=false
fontFamily=JetBrains Mono
fontSize=11
HideTabBarWithOneTab=true
MenuVisible=false
TerminalTransparency=0
ApplicationTransparency=0
TerminalMargin=10
highlightCurrentTerminal=false
ScrollbarPosition=2
TabsPosition=0
KeyboardCursorShape=1
TerminalBackgroundMode=0
emulation=default
guiStyle=
LastWindowMaximized=false
SavePosOnExit=false
SaveSizeOnExit=false
SaveStateOnExit=false
ChangeWindowTitle=true

[MainWindow]
size=@Size(1000 620)
fixedSize=@Size(1000 620)
UseFontBoxDrawingChars=false
""")
    # --- пользовательские каталоги и ярлыки на рабочем столе -------------------------------------------
    # каталоги пользователя на языке системы (как в Ubuntu); имя сохраняется при смене языка
    dirs_file = os.path.join(a.home, ".config/user-dirs.dirs")
    dirs = {"DESKTOP": t["desktop"], "DOCUMENTS": t["docs"], "DOWNLOAD": t["down"], "PICTURES": t["pics"],
            "MUSIC": t["music"], "VIDEOS": t["videos"]}
    if os.path.exists(dirs_file):
        for ln in open(dirs_file, encoding="utf-8"):
            if ln.startswith("XDG_") and "=" in ln:
                k, v = ln.strip().split("=", 1)
                dirs[k[4:-4]] = v.strip('"').replace("$HOME/", "")
    w.put(".config/user-dirs.dirs", "".join(f'XDG_{k}_DIR="$HOME/{v}"\n' for k, v in dirs.items()), always=True)
    desk = dirs["DESKTOP"]
    for v in dirs.values():
        p = os.path.join(a.home, v)
        if not os.path.isdir(p):
            os.makedirs(p, exist_ok=True)
            os.chown(p, uid, gid)
    # ярлыки — Type=Link на системные .desktop (/usr/share/applications считаются доверенными, без значка «!»)
    shortcuts = [("aios-chat", "Чат с ИИ", "AI chat", "aios-chat"), ("pcmanfm-qt", "Проводник", "Files", "system-file-manager"),
                 ("qterminal", "Терминал", "Terminal", "utilities-terminal"),
                 ("aios-editor", "Текстовый редактор", "Text editor", "aios-editor"),
                 ("aios-settings", "Настройки", "Settings", "aios-settings"),
                 ("aios-home", "Домашняя папка", "Home", "user-home"), ("aios-computer", "Компьютер", "Computer", "computer")]
    for name, ru, en, icon in shortcuts:
        # папки — ссылка прямо на место (libfm открывает их в проводнике); приложения — на системный .desktop
        url = f"{APPS}/{name}.desktop"  # путь, не file:// — иначе libfm-qt: «Неверный файл .desktop»
        if os.path.exists(f"{APPS}/{name}.desktop"):
            w.put(f"{desk}/{name}.desktop", f"[Desktop Entry]\nType=Link\nName={en}\nName[ru]={ru}\nIcon={icon}\n"
                  f"URL={url}\n")
    w.positions([f"{n}.desktop" for n, *_ in shortcuts])
    for p in fix_unsupported(a.home, desk, uid, gid):
        print(f"aios setup: убрана ссылка на схему gvfs в {p}", file=sys.stderr)
    readme = f"{dirs['DOCUMENTS']}/" + t["readme"]
    if not os.path.exists(os.path.join(a.home, readme)):
        w.put(readme,
              f"{t['welcome']}!\n\n{t['hint']}\n")
    w.put(".config/aios/desktop-version", DESKTOP_VERSION + lang, always=True)
    json.dump({"user": a.user, "home": a.home, "lang": lang, "chat_key": chat_key},
              open("/run/aios/desktop-session.json", "w"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
