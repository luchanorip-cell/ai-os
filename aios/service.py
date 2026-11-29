"""Генерация и проверка systemd unit-файла для aiosd и хука initramfs."""

from __future__ import annotations


class ServiceError(Exception):
    """Ошибка генерации или разбора конфигурации сервиса ИИ-ОС."""


DEFAULT_AFTER = ("local-fs.target", "network-online.target")


def render_systemd_unit(*, exec_start: str, after: list[str] | None = None) -> str:
    """Сгенерировать текст systemd unit-файла для демона aiosd."""
    if not isinstance(exec_start, str) or not exec_start.strip():
        raise ServiceError("Параметр exec_start должен быть непустой строкой")
    if "\n" in exec_start or "\r" in exec_start:
        raise ServiceError("Параметр exec_start не должен содержать переводы строк")

    if after is None:
        after_items = list(DEFAULT_AFTER)
    else:
        if not isinstance(after, list) or any(not isinstance(item, str) for item in after):
            raise ServiceError("Параметр after должен быть списком строк или None")
        cleaned = [item.strip() for item in after if item.strip()]
        if any("\n" in item or "\r" in item for item in cleaned):
            raise ServiceError("Элементы after не должны содержать переводы строк")
        after_items = cleaned if cleaned else list(DEFAULT_AFTER)

    after_str = " ".join(after_items)

    lines = [
        "[Unit]",
        "Description=Системный демон ИИ-ОС (aiosd)",
        f"After={after_str}",
        "Wants=network-online.target",
        "",
        "[Service]",
        "Type=simple",
        "User=root",
        "Restart=on-failure",
        f"ExecStart={exec_start}",
        "",
        "[Install]",
        "WantedBy=multi-user.target",
        "",
    ]
    return "\n".join(lines)


def parse_unit(text: str) -> dict[str, dict[str, str]]:
    """Простой разбор unit: секции и ключ=значение (последнее значение ключа побеждает)."""
    if not isinstance(text, str):
        raise ServiceError("Текст unit-файла должен быть строкой")

    sections: dict[str, dict[str, str]] = {}
    current_section: str | None = None

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith(";"):
            continue

        if stripped.startswith("[") and stripped.endswith("]"):
            section_name = stripped[1:-1].strip()
            if not section_name or "[" in section_name or "]" in section_name:
                raise ServiceError(f"Некорректный заголовок секции: {raw_line!r}")
            current_section = section_name
            sections.setdefault(current_section, {})
            continue

        if current_section is None:
            raise ServiceError(f"Строка вне секции: {raw_line!r}")

        if "=" not in raw_line:
            raise ServiceError(f"Нет знака '=' в строке данных: {raw_line!r}")

        key_part, value_part = raw_line.split("=", 1)
        key = key_part.strip()
        if not key:
            raise ServiceError(f"Пустой ключ в строке данных: {raw_line!r}")

        sections[current_section][key] = value_part

    return sections


def validate_unit(text: str) -> list[str]:
    """Список человекочитаемых ошибок; пустой список — unit годен."""
    try:
        parsed = parse_unit(text)
    except ServiceError as exc:
        return [f"Ошибка разбора unit-файла: {exc}"]

    errors: list[str] = []

    for required_section in ("Unit", "Service", "Install"):
        if required_section not in parsed:
            errors.append(f"Отсутствует секция [{required_section}]")

    service = parsed.get("Service", {})
    if service.get("Type") != "simple":
        errors.append("Service.Type должен быть равен 'simple'")
    if service.get("User") != "root":
        errors.append("Service.User должен быть равен 'root'")
    if not service.get("ExecStart", "").strip():
        errors.append("Service.ExecStart должен быть непустым")

    install = parsed.get("Install", {})
    if install.get("WantedBy") != "multi-user.target":
        errors.append("Install.WantedBy должен быть равен 'multi-user.target'")

    return errors


def render_initramfs_hook(*, engine_cmd: str, daemon_cmd: str) -> str:
    """Сгенерировать POSIX sh-скрипт раннего запуска движка и демона из initramfs."""
    if not isinstance(engine_cmd, str) or not engine_cmd.strip():
        raise ServiceError("Параметр engine_cmd должен быть непустой строкой")
    if not isinstance(daemon_cmd, str) or not daemon_cmd.strip():
        raise ServiceError("Параметр daemon_cmd должен быть непустой строкой")
    if "\n" in engine_cmd or "\r" in engine_cmd:
        raise ServiceError("Параметр engine_cmd не должен содержать переводы строк")
    if "\n" in daemon_cmd or "\r" in daemon_cmd:
        raise ServiceError("Параметр daemon_cmd не должен содержать переводы строк")
    for label, cmd in (("engine_cmd", engine_cmd), ("daemon_cmd", daemon_cmd)):
        if "rm -rf /" in cmd:
            raise ServiceError(f"Опасная команда в {label}")

    lines = [
        "#!/bin/sh",
        "# ИИ-ОС: инференс выполняется в пространстве пользователя, а не в ядре (не в кольце 0 / ring 0).",
        "# Хук запускается после монтирования корневой ФС btrfs в initramfs.",
        "set -eu",
        "",
        engine_cmd,
        daemon_cmd,
        "",
    ]
    return "\n".join(lines)
