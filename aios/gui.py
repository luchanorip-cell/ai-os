"""Модуль графической оболочки Wayland (cage/weston + Mesa llvmpipe) для образа ИИ-ОС."""
from __future__ import annotations

import shlex

COMPOSITORS = frozenset({"cage", "weston"})
REQUIRED_DRM = frozenset(
    {
        "CONFIG_DRM",
        "CONFIG_DRM_SIMPLEDRM",
        "CONFIG_DRM_HYPERV",
        "CONFIG_FB_EFI",
        "CONFIG_FRAMEBUFFER_CONSOLE",
    }
)


class GuiWaylandError(Exception):
    """Ошибка валидации или планирования графического стека Wayland."""


def _require_non_empty(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GuiWaylandError(f"Параметр {name} не должен быть пустым")
    return value.strip()


def _require_compositor(compositor: str) -> str:
    if not isinstance(compositor, str) or compositor not in COMPOSITORS:
        raise GuiWaylandError(f"Неподдерживаемый композитор: {compositor!r}")
    return compositor


def validate_kernel_fragment(text: str) -> list[str]:
    lines = {line.strip() for line in text.splitlines()} if isinstance(text, str) else set()
    errors: list[str] = []
    for symbol in sorted(REQUIRED_DRM):
        expected = f"{symbol}=y"
        if expected not in lines:
            errors.append(f"В kernel.fragment отсутствует обязательная опция {expected}")
    return errors


def plan_build_compositor(
    *,
    compositor: str,
    src: str,
    prefix: str,
    jobs: int = 4,
) -> list[list[str]]:
    comp = _require_compositor(compositor)
    src_clean = _require_non_empty(src, "src").rstrip("/") or "/"
    prefix_clean = _require_non_empty(prefix, "prefix").rstrip("/") or "/"
    if isinstance(jobs, bool) or not isinstance(jobs, int) or jobs < 1:
        raise GuiWaylandError("Параметр jobs должен быть целым числом >= 1")

    mesa_build = f"{src_clean}/mesa-build"
    comp_build = f"{src_clean}/{comp}-build"
    return [
        [
            "meson",
            "setup",
            mesa_build,
            f"{src_clean}/mesa",
            f"--prefix={prefix_clean}",
            "-Dgallium-drivers=llvmpipe",
            "-Dplatforms=wayland",
            "-Dgles2=enabled",
        ],
        ["ninja", "-C", mesa_build, "-j", str(jobs), "install"],
        [
            "meson",
            "setup",
            comp_build,
            src_clean,
            f"--prefix={prefix_clean}",
            "-Drenderer=gles",
        ],
        ["ninja", "-C", comp_build, "-j", str(jobs), "install"],
    ]


def plan_initramfs_gui(*, compositor: str, staging_dir: str) -> list[list[str]]:
    comp = _require_compositor(compositor)
    staging = _require_non_empty(staging_dir, "staging_dir").rstrip("/") or "/"

    cmds: list[list[str]] = [
        ["mkdir", "-p", f"{staging}/usr/bin", f"{staging}/usr/lib"],
        ["cp", "-f", f"/usr/bin/{comp}", f"{staging}/usr/bin/{comp}"],
    ]
    if comp == "weston":
        cmds.append(
            ["cp", "-f", "/usr/lib/libweston-13.so.0", f"{staging}/usr/lib/libweston-13.so.0"]
        )
    else:
        cmds.append(
            ["cp", "-f", "/usr/lib/libwlroots.so", f"{staging}/usr/lib/libwlroots.so"]
        )
    return cmds


def kiosk_command(*, compositor: str, app: str) -> list[str]:
    comp = _require_compositor(compositor)
    app_clean = _require_non_empty(app, "app")
    if comp == "cage":
        return ["cage", "-s", "--", app_clean]
    return ["weston", "--shell=kiosk-shell.so", "--", app_clean]


def render_session_script(*, compositor: str, app: str, fallback_tty: bool = True) -> str:
    cmd = kiosk_command(compositor=compositor, app=app)
    cmd_str = " ".join(shlex.quote(part) for part in cmd)
    lines = [
        "#!/bin/sh",
        "set -u",
        'export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/aios}"',
        'mkdir -p "$XDG_RUNTIME_DIR"',
    ]
    if fallback_tty:
        lines.extend(
            [
                f"if ! {cmd_str}; then",
                "    exec /usr/bin/python3 /usr/lib/aios/aios-chat.py",
                "fi",
            ]
        )
    else:
        lines.append(f"exec {cmd_str}")
    return "\n".join(lines) + "\n"


def render_status_panel(
    *,
    kernel: str,
    model: str,
    model_ok: bool,
    memory: str,
    snapshots: list[str],
) -> str:
    model_state = "подключена (ок)" if model_ok else "не подключена"
    snap_lines = (
        [f"  - {snap}" for snap in snapshots]
        if snapshots
        else ["  (снимков нет)"]
    )
    parts = [
        "=== Статус ИИ-ОС ===",
        f"Ядро: {kernel}",
        f"Модель: {model} — {model_state}",
        f"Память: {memory}",
        "Снапшоты btrfs:",
        *snap_lines,
    ]
    return "\n".join(parts) + "\n"
