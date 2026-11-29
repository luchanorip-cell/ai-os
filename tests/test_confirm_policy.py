"""политика подтверждений по уровням риска, строка статуса инструментов, кнопки «Разрешить»/«Отмена»."""
import sys
from pathlib import Path

from aios import confirm_policy as cp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/desktop/files/usr/lib/aios-desktop"))
import toolsummary as TS  # noqa: E402

DAEMON = (ROOT / "scripts/build-image/rootfs/usr/lib/aios/aiosd.py").read_text()
CHAT = (ROOT / "scripts/desktop/files/usr/lib/aios-desktop/chat.py").read_text()
SETTINGS = (ROOT / "scripts/desktop/files/usr/lib/aios-desktop/settings.py").read_text()


def c(name, args, level="normal", **kw):
    return cp.decide(name, args, level, **kw)["confirm"]


def test_regular_app_install_no_confirm_with_snapshot():
    d = cp.decide("pkg_install", {"packages": ["gnome-calculator"]}, "normal")
    assert d["confirm"] is False and d["snapshot"] is True


def test_system_and_heavy_packages_confirm():
    for p in ("linux-lts", "grub-efi", "linux-firmware", "mesa-dri-gallium", "docker", "openssh-server", "nginx-openrc"):
        assert c("pkg_install", {"packages": [p]}), p
    assert c("pkg_install", {"packages": ["libreoffice"]}, pkg_estimate_mb=900)
    assert not c("pkg_install", {"packages": ["libreoffice"]}, pkg_estimate_mb=150)


def test_global_actions_confirm_on_normal_and_minimal():
    for lvl in ("normal", "minimal"):
        assert c("pkg_remove", {"packages": ["vlc"]}, lvl)
        assert c("snapshot_rollback", {"name": "x"}, lvl)
        assert c("net_configure", {}, lvl)
        assert c("service_restart", {"name": "sshd"}, lvl)
        assert c("files_write", {"path": "/etc/hosts"}, lvl)
        assert c("shell", {"cmd": "reboot"}, lvl)
        assert c("shell", {"cmd": "apk upgrade"}, lvl)


def test_home_and_readonly_no_confirm():
    assert not c("files_write", {"path": "/home/aios/notes.txt"})
    assert not c("files_write", {"path": "/home/aios/../aios/x"})
    assert c("files_write", {"path": "/home/../etc/passwd"})
    assert not c("shell", {"cmd": "free -m"})
    assert not c("shell", {"cmd": "df -h /"})
    assert c("shell", {"cmd": "cat /etc/passwd; rm -rf /"})
    assert c("shell", {"cmd": "ls $(rm -rf /)"})
    assert not c("settings_set", {"key": "keyboard.layouts", "value": ["us", "ru"]})
    assert not c("hw_info", {}, risk="safe")


def test_delete_levels():
    assert c("files_delete", {"path": "/home/aios/a.txt"}, "normal")
    assert not c("files_delete", {"path": "/home/aios/a.txt"}, "minimal")
    assert c("files_delete", {"path": "/etc/a"}, "minimal")


def test_careful_confirms_every_change():
    assert c("pkg_install", {"packages": ["gnome-calculator"]}, "careful")
    assert c("files_write", {"path": "/home/aios/a"}, "careful")
    assert not c("files_read", {"path": "/etc/hosts"}, "careful", risk="safe")


def test_levels_and_description():
    assert cp.normalize("bogus") == "normal" and cp.LEVELS == ("careful", "normal", "minimal")
    assert "Обычный" in cp.describe("normal") and "200" in cp.describe("normal")
    assert "Careful" in cp.describe("careful", "en")


def test_daemon_wires_policy():
    assert "confirm_policy.decide(" in DAEMON and '"/api/confirm"' in DAEMON and '"/api/confirm_level"' in DAEMON
    assert "def deny(" in DAEMON and "confirm_policy.describe(self.confirm_level()" in DAEMON
    assert "Для выполнения отправьте" not in DAEMON  # вместо ввода /confirm — кнопки


def test_tool_summary_lines():
    ok = {"tool": "pkg_install", "args": {"packages": ["gnome-calculator"]}, "exit_code": 0,
          "result": '{"ok": true}', "snapshot": "@s"}
    assert TS.summarize(ok, app_dirs=()) == "✓ Установлен Калькулятор  · снапшот"
    assert TS.summarize({"tool": "snapshot_create", "args": {}, "exit_code": 0, "result": "{}"}) == "✓ Снапшот создан"
    err = {"tool": "files_write", "args": {"path": "/x/a.txt"}, "exit_code": 1, "result": "ошибка"}
    assert TS.summarize(err).startswith("✗ Не удалось")
    pend = {"tool": "pkg_remove", "args": {"packages": ["vlc"]}, "pending": "ab"}
    assert TS.summarize(pend).startswith("⏸ Нужно разрешение: удалить VLC")
    assert TS.summarize(pend, resolved={"ab": "denied"}).startswith("⨯ Отменено")
    assert TS.resolutions([{"resolved": "ab", "tool_calls": [{"tool": "pkg_remove"}]}]) == {"ab": "allowed"}
    assert TS.resolutions([{"resolved": "ab", "tool_calls": []}]) == {"ab": "denied"}
    assert '"installed"' not in TS.summarize(ok) and "\n" in TS.details(ok)


def test_app_name_from_desktop(tmp_path):
    (tmp_path / "org.x.Foo.desktop").write_text("[Desktop Entry]\nName=Foo\nName[ru]=Фу\nExec=foo-app %U\n")
    assert TS.app_name("foo-app", "ru", (str(tmp_path),)) == "Фу"
    assert TS.app_name("nope", "ru", (str(tmp_path),)) == "nope"


def test_chat_has_buttons_and_collapsed_lines():
    assert "class ToolLine" in CHAT and '"/api/confirm"' in CHAT and 'allow="Разрешить"' in CHAT
    assert "Bubble(\"tool\"" not in CHAT
    assert '"/api/confirm_level"' in SETTINGS and "conf_minimal" in SETTINGS
