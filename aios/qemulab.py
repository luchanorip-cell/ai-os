"""Построение argv изолированной вложенной QEMU-лаборатории."""

from __future__ import annotations

from typing import Any


LAB_ONLY_TOOLS: frozenset[str] = frozenset({"kmod", "ebpf", "kbuild"})


class LabError(Exception):
    """Некорректные параметры лаборатории или нарушение изоляции."""


def _required_string(lab: dict, key: str) -> str:
    value = lab.get(key)
    if not isinstance(value, str) or not value.strip():
        raise LabError(f"{key} должен быть непустой строкой")
    return value


def _integer(value: Any, key: str, minimum: int, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise LabError(f"{key} должен быть целым числом")
    if value < minimum or (maximum is not None and value > maximum):
        if maximum is None:
            raise LabError(f"{key} должен быть не меньше {minimum}")
        raise LabError(f"{key} должен быть в диапазоне {minimum}…{maximum}")
    return value


def build_qemu_lab_cmd(lab: dict) -> list[str]:
    """Собрать argv QEMU в предусмотренном заданием порядке."""
    if not isinstance(lab, dict):
        raise LabError("Параметры лаборатории должны быть словарём")
    binary = _required_string(lab, "qemu_binary")
    disk_image = _required_string(lab, "disk_image")
    memory_mib = _integer(lab.get("memory_mib"), "memory_mib", 128)
    cpus = _integer(lab.get("cpus"), "cpus", 1)

    enable_kvm = lab.get("enable_kvm", True)
    if not isinstance(enable_kvm, bool):
        raise LabError("enable_kvm должен быть bool")
    extra_args = lab.get("extra_args", [])
    if not isinstance(extra_args, list) or any(not isinstance(arg, str) for arg in extra_args):
        raise LabError("extra_args должен быть списком строк")

    cmd = [binary]
    if enable_kvm:
        cmd.append("-enable-kvm")
    cmd.extend(["-cpu", "host", "-smp", str(cpus), "-m", str(memory_mib)])
    cmd.extend(["-drive", f"file={disk_image},if=virtio,format=qcow2"])

    if "ssh_host_port" in lab:
        port = _integer(lab["ssh_host_port"], "ssh_host_port", 1, 65535)
        netdev = f"user,id=net0,hostfwd=tcp::{port}-:22"
    else:
        netdev = "user,id=net0"
    cmd.extend(["-netdev", netdev, "-device", "virtio-net-pci,netdev=net0", "-nographic"])
    cmd.extend(extra_args)
    return cmd


def assert_lab_isolation(tool: str, run_in: str | None) -> None:
    """Запретить лабораторные инструменты вне вложенной лаборатории."""
    if tool not in LAB_ONLY_TOOLS:
        return None
    if run_in == "lab":
        return None
    raise LabError(f"Инструмент {tool} разрешён только во вложенной QEMU-лаборатории")
