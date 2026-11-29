"""Загрузка и проверка конфигурации ИИ-ОС."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml


class ConfigError(Exception):
    """Ошибка разбора или проверки конфига."""


def _mapping(value: Any, where: str) -> dict:
    if not isinstance(value, dict):
        raise ConfigError(f"{where}: ожидается YAML-объект")
    return value


def _required(mapping: dict, key: str, where: str) -> Any:
    if key not in mapping:
        raise ConfigError(f"{where}: отсутствует обязательное поле {key!r}")
    return mapping[key]


def _string(value: Any, where: str, *, nonempty: bool = False) -> str:
    if not isinstance(value, str) or (nonempty and not value.strip()):
        expectation = "непустая строка" if nonempty else "строка"
        raise ConfigError(f"{where}: ожидается {expectation}")
    return value


def _bool(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{where}: ожидается bool")
    return value


def _int(value: Any, where: str, *, minimum: int, maximum: int | None = None) -> int:
    # bool является подклассом int в Python, но YAML bool не является числом конфига.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{where}: ожидается целое число")
    if value < minimum or (maximum is not None and value > maximum):
        limit = f"{minimum}…{maximum}" if maximum is not None else f">= {minimum}"
        raise ConfigError(f"{where}: значение должно быть в диапазоне {limit}")
    return value


def load_config(path: str | Path) -> dict:
    """Прочитать YAML и вернуть проверенный словарь с дефолтами."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, TypeError, ValueError) as exc:
        raise ConfigError(f"Не удалось прочитать конфигурацию: {exc}") from exc

    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"Некорректный YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError("Корнем YAML должен быть объект")

    required = {"instance_id", "engine", "snapshots", "journal", "tools", "chat"}
    # Необязательные секции живого образа.
    allowed = required | {"update", "packages", "gui", "webauth", "ui", "keyboard", "desktop", "install", "memory"}
    unknown = set(data) - allowed
    if unknown:
        raise ConfigError(f"Неизвестные ключи верхнего уровня: {', '.join(map(str, sorted(unknown, key=str)))}")
    missing = required - set(data)
    if missing:
        raise ConfigError(f"Отсутствуют обязательные ключи верхнего уровня: {', '.join(sorted(missing))}")

    _string(data["instance_id"], "instance_id", nonempty=True)

    engine = _mapping(data["engine"], "engine")
    backend = _required(engine, "backend", "engine")
    if backend not in ("local", "openai", "builtin"):
        raise ConfigError("engine.backend должен быть 'local', 'openai' или 'builtin'")
    openai = engine.get("openai")
    if openai is not None:
        openai = _mapping(openai, "engine.openai")
        if "api_key" in openai:
            raise ConfigError("engine.openai.api_key запрещён; используйте api_key_env")

    if backend == "local":
        local = _mapping(_required(engine, "local", "engine"), "engine.local")
        for key in ("binary", "models_dir", "host"):
            _string(_required(local, key, "engine.local"), f"engine.local.{key}", nonempty=True)
        model_file = _string(_required(local, "model_file", "engine.local"), "engine.local.model_file", nonempty=True)
        if "/" in model_file or "\\" in model_file or ".." in model_file:
            raise ConfigError("engine.local.model_file должен быть именем файла, а не путём")
        _int(_required(local, "port", "engine.local"), "engine.local.port", minimum=1, maximum=65535)
        _int(_required(local, "n_gpu_layers", "engine.local"), "engine.local.n_gpu_layers", minimum=0)
        n_cpu_moe = _required(local, "n_cpu_moe", "engine.local")
        if n_cpu_moe is not None:
            _int(n_cpu_moe, "engine.local.n_cpu_moe", minimum=0)
        _bool(_required(local, "cpu_moe", "engine.local"), "engine.local.cpu_moe")
        _int(_required(local, "ctx_size", "engine.local"), "engine.local.ctx_size", minimum=1)
        if "extra_args" not in local:
            local["extra_args"] = []
        elif not isinstance(local["extra_args"], list) or any(not isinstance(arg, str) for arg in local["extra_args"]):
            raise ConfigError("engine.local.extra_args должен быть списком строк")
    elif backend == "builtin":
        # Встроенный llama-server образа: веса в /models (подтом @models).
        builtin = _mapping(_required(engine, "builtin", "engine"), "engine.builtin")
        _string(_required(builtin, "models_dir", "engine.builtin"), "engine.builtin.models_dir", nonempty=True)
        model_file = builtin.get("model_file")
        if model_file is not None:
            model_file = _string(model_file, "engine.builtin.model_file", nonempty=True)
            if "/" in model_file or "\\" in model_file or ".." in model_file:
                raise ConfigError("engine.builtin.model_file должен быть именем файла, а не путём")
        if "port" in builtin:
            _int(builtin["port"], "engine.builtin.port", minimum=1, maximum=65535)
        if "ctx_size" in builtin and builtin["ctx_size"] is not None:
            _int(builtin["ctx_size"], "engine.builtin.ctx_size", minimum=256)
    if backend == "openai":
        openai = _mapping(_required(engine, "openai", "engine"), "engine.openai")
        base_url = _string(_required(openai, "base_url", "engine.openai"), "engine.openai.base_url")
        if not (base_url.startswith("http://") or base_url.startswith("https://")):
            raise ConfigError("engine.openai.base_url должен начинаться с http:// или https://")
        api_key_env = _string(_required(openai, "api_key_env", "engine.openai"), "engine.openai.api_key_env", nonempty=True)
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", api_key_env):
            raise ConfigError("engine.openai.api_key_env имеет недопустимое имя")
        _string(_required(openai, "model", "engine.openai"), "engine.openai.model", nonempty=True)

    snapshots = _mapping(data["snapshots"], "snapshots")
    enabled = _bool(_required(snapshots, "enabled", "snapshots"), "snapshots.enabled")
    if enabled:
        for key in ("subvolume", "snapshot_dir", "prefix"):
            _string(_required(snapshots, key, "snapshots"), f"snapshots.{key}", nonempty=True)
        _bool(_required(snapshots, "require_success", "snapshots"), "snapshots.require_success")

    journal = _mapping(data["journal"], "journal")
    _string(_required(journal, "path", "journal"), "journal.path", nonempty=True)

    tools = _mapping(data["tools"], "tools")
    policy = _required(tools, "kernel_experiments", "tools")
    if policy != "nested-qemu-only" or not isinstance(policy, str):
        raise ConfigError("tools.kernel_experiments должен быть 'nested-qemu-only'")

    chat = _mapping(data["chat"], "chat")
    _bool(_required(chat, "tty", "chat"), "chat.tty")
    web = _mapping(_required(chat, "web", "chat"), "chat.web")
    _bool(_required(web, "enabled", "chat.web"), "chat.web.enabled")
    _string(_required(web, "host", "chat.web"), "chat.web.host", nonempty=True)
    _int(_required(web, "port", "chat.web"), "chat.web.port", minimum=1, maximum=65535)
    return data
