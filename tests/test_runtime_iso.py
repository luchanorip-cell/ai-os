"""Smoke-тесты runtime-файлов ISO: синтаксис, ключевые точки интеграции."""
import py_compile
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "scripts/build-image/rootfs/usr/lib/aios"


def test_python_runtime_compiles(tmp_path):
    for name in ["aiosd.py", "aiosd_tools.py", "aios-installer.py",
                 "aios-desktop-setup.py", "aios-chat-qt.py"]:
        py_compile.compile(str(LIB / name), cfile=str(tmp_path / (name + "c")), doraise=True)
    py_compile.compile(str(ROOT / "scripts/iso/vm-test.py"),
                       cfile=str(tmp_path / "vm.pyc"), doraise=True)


def test_shell_scripts_syntax():
    for p in [ROOT / "scripts/build-image/rootfs/init", LIB / "gui-session.sh",
              ROOT / "scripts/iso/make-iso.sh", ROOT / "scripts/iso/build-iso.sh"]:
        subprocess.run(["sh", "-n", str(p)], check=True)


def test_registry_has_all_toolkit_tools():
    import sys
    sys.path.insert(0, str(LIB))
    try:
        import aiosd_tools
        reg = aiosd_tools.build_registry()
        names = set(reg.names())
        assert "shell" in names and "hw_info" in names
        h = aiosd_tools.Handlers
        for n in names:
            assert hasattr(h, "do_" + n), n
    finally:
        sys.path.remove(str(LIB))


def test_markers_and_modes_in_init():
    text = (ROOT / "scripts/build-image/rootfs/init").read_text()
    for s in ["AIOS-MARK", "aios.mode", "AIOS_INSTALL", "installed-boot", "live-ready"]:
        assert s in text


def test_daemon_commands_present():
    text = (LIB / "aiosd.py").read_text()
    for s in ["/who", "/can", "/lang", "/layout", "/model", "chat-ready", "/api/facts"]:
        assert s in text
