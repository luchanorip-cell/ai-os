"""Проверка бюджета загрузки и построение планов без обращения к ядру."""

import argparse
import json
import math
import re
import shlex
import sys
from pathlib import Path

BOOT_BUDGET_S = 5.0
PHASES = [("kernel", "init", 1.0), ("init", "aiosd-start", 1.0), ("aiosd-start", "chat-ready", 3.0)]
REQUIRED_SERVICES = ["aiosd", "udevd", "llama-server"]
OPTIONAL_SERVICES = ["webchat", "labwc", "aios-shell", "dhcpcd", "chronyd", "seatd", "pipewire"]
_GIB = 1024 ** 3
_SECONDS = r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)"
_INIT = re.compile(rf"^\s*(?:<[0-9]+>)?\s*\[\s*({_SECONDS})\s*\].*Run /init as init process")
_MARK = re.compile(rf"AIOS-MARK[ \t]+([a-z][a-z0-9-]*)[ \t]+({_SECONDS})[ \t]*$")
_UNSAFE_FLAGS = frozenset({"mitigations=off", "spectre_v2=off", "spec_store_bypass_disable=off"})
_SYSCTL_KEY = re.compile(r"[a-z0-9_.]+")


class PerfError(Exception):
    """Некорректные параметры измерения или плана загрузки."""


def parse_boot_timeline(text: str) -> dict[str, float]:
    stages = {"kernel": 0.0}
    for line in text.splitlines():
        match = _INIT.search(line)
        if match:
            seconds = float(match[1])
            if math.isfinite(seconds):
                stages.setdefault("init", seconds)
        match = _MARK.search(line)
        if match:
            seconds = float(match[2])
            if math.isfinite(seconds):
                stages.setdefault(match[1], seconds)
    return stages


def _is_number(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def check_budget(stages: dict[str, float], budget_s: float = BOOT_BUDGET_S) -> dict:
    if not _is_number(budget_s) or budget_s <= 0:
        raise PerfError("Бюджет загрузки должен быть положительным конечным числом.")
    if not isinstance(stages, dict) or any(not _is_number(t) or t < 0 for t in stages.values()):
        raise PerfError("Временная шкала должна содержать конечные неотрицательные отметки времени.")

    phases, missing, problems = [], [], []
    slowest = None
    for first, last, nominal in PHASES:
        name = f"{first}->{last}"
        start, end = stages.get(first), stages.get(last)
        limit = nominal * (budget_s / BOOT_BUDGET_S)
        duration = None
        if start is None or end is None:
            for stage in (first, last):
                if stage not in stages and stage not in missing:
                    missing.append(stage)
                    problems.append(f"Нет метки стадии {stage}.")
        elif end < start:
            problems.append(f"Нарушен порядок меток фазы {name}.")
        else:
            duration = round(end - start, 3)
            if duration > limit:
                problems.append(f"Фаза {name} заняла {duration:g} с, бюджет — {limit:g} с.")
        phase = dict(name=name, start=start, end=end, duration=duration, budget=limit,
                     ok=duration is not None and duration <= limit)
        phases.append(phase)
        if duration is not None and (slowest is None or duration > slowest["duration"]):
            slowest = phase

    kernel, chat, engine = (stages.get(key) for key in ("kernel", "chat-ready", "engine-ready"))
    total = round(chat - kernel, 3) if chat is not None and kernel is not None else None
    if total is not None and total > budget_s:
        problems.append(f"Превышен общий бюджет загрузки: {total:g} с при лимите {budget_s:g} с.")
    independent = engine is None or (chat is not None and chat <= engine)
    if not independent and chat is not None:
        problems.append("Чат стал доступен позже готовности движка.")
    return dict(ok=not missing and all(phase["ok"] for phase in phases)
                and total is not None and total <= budget_s and independent,
                total=total, phases=phases, slowest=slowest["name"] if slowest else None,
                missing=missing, chat_independent_of_engine=independent, problems=problems)


def build_cmdline(profile: str, *, serial: bool = False, unsafe_mitigations_off: bool = False) -> dict:
    if profile not in ("vm", "baremetal"):
        raise PerfError("Профиль загрузки должен быть vm или baremetal.")
    params = ["quiet", "loglevel=3", "nowatchdog", "transparent_hugepage=madvise", "aios.mode=normal"]
    warnings = []
    if profile == "vm":
        params.append("tsc=reliable")
    if serial:
        params.extend(["console=tty0", "console=ttyS0,115200"])
    if unsafe_mitigations_off:
        params.append("mitigations=off")
        warnings.append("Отключена защита от уязвимостей процессора; не используйте этот режим в рабочей системе.")
    return dict(cmdline=" ".join(params), warnings=warnings)


def validate_cmdline(cmdline: str, *, allow_unsafe: bool = False) -> list[str]:
    if not isinstance(cmdline, str) or not cmdline.strip():
        return ["Командная строка ядра пуста."]
    if len(cmdline) > 2048:
        return ["Командная строка ядра длиннее 2048 символов."]
    if any(char in cmdline for char in "\x00\r\n"):
        return ["Недопустимый управляющий символ в строке ядра."]
    try:
        params = shlex.split(cmdline)
    except ValueError:
        return ["В параметрах ядра не закрыты кавычки или неверно задано экранирование."]
    seen, errors = set(), []
    for param in params:
        key, sep, _ = param.partition("=")
        if (sep and key == "init") or key in ("single", "emergency", "debug") or key.startswith("rd.break"):
            errors.append(f"Недопустимый параметр загрузки {key!r}.")
        if not allow_unsafe and (param in _UNSAFE_FLAGS or key in ("nospectre_v2", "nopti")):
            errors.append(f"Параметр {param!r} отключает защиту процессора.")
        if key in seen and key != "console":
            errors.append(f"Параметр {key!r} задан повторно.")
        seen.add(key)
    return errors


def audit_services(running: list[str]) -> dict:
    active, required, optional = set(running), set(REQUIRED_SERVICES), set(OPTIONAL_SERVICES)
    missing, extra = sorted(required - active), sorted(active - required - optional)
    return dict(ok=not extra and not missing, count=len(active), extra=extra, missing=missing)


def plan_zram(ram_bytes: int, *, algo: str = "zstd") -> dict:
    if type(ram_bytes) is not int or ram_bytes < _GIB:
        raise PerfError("Для плана zram нужен объём RAM не менее 1 ГиБ.")
    if algo not in ("zstd", "lz4"):
        raise PerfError("Алгоритм сжатия zram должен быть zstd или lz4.")
    size = min(ram_bytes // 2, 8 * _GIB)
    return dict(size_bytes=size, algo=algo, priority=100, commands=[
        ["modprobe", "zram"], ["zramctl", "--find", "--size", str(size), "--algorithm", algo],
        ["mkswap", "/dev/zram0"], ["swapon", "--priority", "100", "/dev/zram0"],
    ], sysctl={"vm.swappiness": 100, "vm.page-cluster": 0})


def render_sysctl(values: dict) -> str:
    if not isinstance(values, dict):
        raise PerfError("Настройки sysctl должны быть словарём.")
    for key, value in values.items():
        # vm.page-cluster входит в штатный план zram, хотя в общем шаблоне дефиса нет.
        if not isinstance(key, str) or (key != "vm.page-cluster" and not _SYSCTL_KEY.fullmatch(key)):
            raise PerfError("Некорректный ключ sysctl.")
        if type(value) is not int and (not isinstance(value, str) or any(c in value for c in "\x00\r\n")):
            raise PerfError("Для sysctl требуется целое число или однострочный текст.")
    return "".join(f"{key} = {values[key]}\n" for key in sorted(values))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Проверка временной шкалы загрузки ИИ-ОС")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check")
    check.add_argument("--file", type=Path, required=True)
    check.add_argument("--budget", type=float, default=BOOT_BUDGET_S)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code
    try:
        text = args.file.read_text(encoding="utf-8", errors="replace")
        result = check_budget(parse_boot_timeline(text), args.budget)
    except (OSError, PerfError) as exc:
        print(f"Не удалось проверить бюджет: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
