"""Планы загрузки ВМ и проверка стадий по последовательному логу."""

import argparse
import json
import math
import re
import sys
from pathlib import Path

STAGES = ["kernel", "initramfs", "live-ready", "installer-started",
          "install-done", "reboot", "installed-boot", "chat-ready"]
SCENARIOS = {
    "live": STAGES[:4],
    "install": [*STAGES[:6], "kernel", *STAGES[6:]],
}
BOOT_BUDGET_S = 5.0
_PROGRESS = "install-progress"
_MARK = re.compile(r"AIOS-MARK[ \t]+(\S+)[ \t]+(.*)")
_SECONDS = re.compile(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")
_VM_NAME = re.compile(r"[A-Za-z0-9_-]{1,32}")
_PIPE_NAME = re.compile(r"[A-Za-z0-9_.-]{1,128}")


class VmTestError(Exception):
    """Неверные параметры ВМ или проверки лога."""


def _int_at_least(value: object, minimum: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _valid_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and not any(c in value for c in "\x00\r\n")


def qemu_argv(*, iso: str, disk: str, ovmf_code: str, ovmf_vars: str, serial_log: str,
              memory_mb: int = 4096, cpus: int = 4, accel: str = "kvm", display: str = "none") -> list[str]:
    if accel not in ("kvm", "tcg", "whpx") or display not in ("none", "gtk"):
        raise VmTestError("Неподдерживаемый ускоритель или дисплей QEMU.")
    if not _int_at_least(memory_mb, 2048) or not _int_at_least(cpus, 1):
        raise VmTestError("Для ВМ нужно не менее 2048 МиБ памяти и хотя бы один процессор.")
    if any(not _valid_text(path) or "," in path for path in (iso, disk, ovmf_code, ovmf_vars, serial_log)):
        raise VmTestError("Пути QEMU должны быть непустыми и не содержать запятых.")
    return [
        "qemu-system-x86_64", "-machine", "q35", "-m", str(memory_mb), "-smp", str(cpus), "-accel", accel,
        "-drive", f"if=pflash,format=raw,readonly=on,file={ovmf_code}",
        "-drive", f"if=pflash,format=raw,file={ovmf_vars}",
        "-drive", f"file={iso},media=cdrom,readonly=on",
        "-drive", f"file={disk},if=virtio,format=qcow2",
        "-boot", "order=dc", "-serial", f"file:{serial_log}", "-display", display,
        "-netdev", "user,id=n0", "-device", "virtio-net-pci,netdev=n0",
    ]


def qemu_img_argv(path: str, size_gb: int) -> list[str]:
    if not _valid_text(path) or path.startswith("-") or not _int_at_least(size_gb, 8) or size_gb > 4096:
        raise VmTestError("Нужен путь к файлу qcow2 и размер диска от 8 до 4096 ГиБ.")
    return ["qemu-img", "create", "-f", "qcow2", path, f"{size_gb}G"]


def parse_serial_log(text: str) -> list[dict]:
    events = []
    for line in text.splitlines():
        match = _MARK.search(line)
        if match is None:
            continue
        stage, fields = match[1], match[2].split()
        if stage == _PROGRESS and len(fields) == 2 and re.fullmatch(r"[0-9]+", fields[0]):
            try:
                percent = int(fields[0])
            except ValueError:
                continue
            if not 0 <= percent <= 100:
                continue
            seconds = fields[1]
        elif stage in STAGES and len(fields) == 1:
            seconds = fields[0]
        else:
            continue
        if not _SECONDS.fullmatch(seconds):
            continue
        elapsed = float(seconds)
        if not math.isfinite(elapsed):
            continue
        event = {"stage": stage, "t": elapsed}
        if stage == _PROGRESS:
            event["percent"] = percent
        events.append(event)
    return events


def verdict(events: list[dict], *, scenario: str, budget_s: float = BOOT_BUDGET_S) -> dict:
    if not isinstance(scenario, str) or scenario not in SCENARIOS:
        raise VmTestError("Сценарий проверки должен быть live или install.")
    if not isinstance(budget_s, (int, float)) or isinstance(budget_s, bool) or not math.isfinite(budget_s) or budget_s < 0:
        raise VmTestError("Бюджет загрузки должен быть конечным неотрицательным числом.")

    expected = SCENARIOS[scenario]
    stages = [e["stage"] for e in events if e["stage"] != _PROGRESS]
    missing = []
    cursor = 0
    for stage in expected:
        try:
            cursor = stages.index(stage, cursor) + 1
        except ValueError:
            # Для следующей стадии ищем после последней реально найденной.
            missing.append(stage)
    out_of_order = bool(missing) and set(expected).issubset(stages)

    boot_to_chat_s = None
    if scenario == "install":
        kernel = next((e["t"] for e in reversed(events) if e["stage"] == "kernel"), None)
        chat = next((e["t"] for e in reversed(events) if e["stage"] == "chat-ready"), None)
        if kernel is not None and chat is not None:
            boot_to_chat_s = round(chat - kernel, 3)
    budget_ok = scenario == "live" or (boot_to_chat_s is not None and boot_to_chat_s <= budget_s)

    percentages = [e["percent"] for e in events if e["stage"] == _PROGRESS]
    progress_monotonic = all(a <= b for a, b in zip(percentages, percentages[1:]))
    problems = [f"Не найдена стадия {stage} после предыдущей найденной стадии." for stage in missing]
    if out_of_order:
        problems.append("Нарушен порядок стадий сценария.")
    if not budget_ok and boot_to_chat_s is None:
        problems.append("Не удалось определить время от ядра до готовности чата.")
    elif not budget_ok:
        problems.append(f"Превышен бюджет загрузки: {boot_to_chat_s} с при лимите {budget_s} с.")
    if not progress_monotonic:
        problems.append("Процент установки уменьшился.")
    return dict(ok=not missing and not out_of_order and budget_ok and progress_monotonic,
                scenario=scenario, missing=missing, out_of_order=out_of_order, boot_to_chat_s=boot_to_chat_s,
                budget_ok=budget_ok, progress_monotonic=progress_monotonic, problems=problems)


def hyperv_script(*, name: str, iso: str, vhd_path: str, memory_gb: int = 4, cpus: int = 4,
                  switch: str = "Default Switch", pipe: str | None = None) -> str:
    if not isinstance(name, str) or not _VM_NAME.fullmatch(name):
        raise VmTestError("Имя ВМ должно содержать от 1 до 32 букв ASCII, цифр, дефисов или подчёркиваний.")
    if not _int_at_least(memory_gb, 2) or not _int_at_least(cpus, 1):
        raise VmTestError("Для Hyper-V нужно не менее 2 ГиБ памяти и хотя бы один процессор.")
    if any(not _valid_text(value) or any(c in value for c in '"`$;“”„‟') for value in (iso, vhd_path, switch)):
        raise VmTestError("Пути ISO, VHD и имя коммутатора должны быть безопасными строками PowerShell.")
    pipe = name if pipe is None else pipe
    if not isinstance(pipe, str) or not _PIPE_NAME.fullmatch(pipe):
        raise VmTestError("Задайте имя канала COM1 без разделителей пути и спецсимволов.")
    pipe_path = rf"\\.\pipe\{pipe}"
    return "\n".join([
        '#Requires -Modules Hyper-V',
        '$ErrorActionPreference = "Stop"',
        f'if (Get-VM -Name "{name}" -ErrorAction SilentlyContinue) {{ throw "ВМ уже существует." }}',
        f'if (Test-Path -LiteralPath "{vhd_path}") {{ throw "Файл VHD уже существует." }}',
        f'if (-not (Test-Path -LiteralPath "{iso}" -PathType Leaf)) {{ throw "Файл ISO не найден." }}',
        f'New-VHD -Path "{vhd_path}" -SizeBytes 80GB -Dynamic | Out-Null',
        f'New-VM -Name "{name}" -Generation 2 -MemoryStartupBytes {memory_gb}GB -VHDPath "{vhd_path}" | Out-Null',
        f'Set-VMProcessor -VMName "{name}" -Count {cpus}',
        f'Add-VMDvdDrive -VMName "{name}" -Path "{iso}"',
        f'$dvd = Get-VMDvdDrive -VMName "{name}" | Select-Object -First 1',
        f'Set-VMFirmware -VMName "{name}" -EnableSecureBoot Off -FirstBootDevice $dvd',
        f'Connect-VMNetworkAdapter -VMName "{name}" -SwitchName "{switch}"',
        f'Set-VMComPort -VMName "{name}" -Number 1 -Path "{pipe_path}"',
        '',
    ])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Проверка лога загрузки ИИ-ОС")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check-log")
    check.add_argument("--file", type=Path, required=True)
    check.add_argument("--scenario", choices=SCENARIOS, required=True)
    check.add_argument("--budget", type=float, default=BOOT_BUDGET_S)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code
    try:
        events = parse_serial_log(args.file.read_text(encoding="utf-8", errors="replace"))
        result = verdict(events, scenario=args.scenario, budget_s=args.budget)
    except (VmTestError, OSError) as exc:
        print(f"Не удалось проверить лог: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
