"""План и CLI сборки UEFI ISO. Внешние команды запускаются только в режиме run."""

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ISO_LABEL = "AIOS_INSTALL"
GIB = 1024 ** 3
FAT32_FILE_LIMIT = 4 * GIB - 1
MODEL_FILES = {
    "next": "Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf",
    "small": "Qwen3-8B-Q4_K_M.gguf",
}
_MODEL_BYTES = {"next": 48410988384, "small": 5027783488}
_VARIANTS = {"full": ("small", "next"), "lite": ("small",)}
_INPUT_FILES = {
    "grub_efi": ("EFI/BOOT/BOOTX64.EFI", "bootloader"),
    "kernel": ("boot/vmlinuz-aios", "kernel"),
    "initramfs": ("boot/initramfs-aios", "initramfs"),
    "payload_tar": ("aios/payload/system.tar.zst", "payload"),
    "payload_efi": ("aios/payload/BOOTX64.EFI", "payload-efi"),
}
_GRUB_CFG = "boot/grub/grub.cfg"
_ESP_IMAGE = "boot/efiboot.img"
_MANIFEST = "aios/manifest.json"
_CHECKSUMS = "aios/SHA256SUMS"
_METADATA = frozenset({_MANIFEST, _CHECKSUMS})
_VERSION = re.compile(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_SUM_LINE = re.compile(r"([0-9a-f]{64})  (.+)")


class IsoError(Exception):
    """Недопустимые параметры сборки или содержимое дерева ISO."""


def _model_keys(variant: str) -> tuple[str, ...]:
    if not isinstance(variant, str) or variant not in _VARIANTS:
        raise IsoError("Вариант ISO должен быть full или lite.")
    return _VARIANTS[variant]


def _check_version(version: str) -> None:
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise IsoError("Версия должна иметь формат X.Y.Z или X.Y.Z-суффикс.")


def _int_at_least(value: object, minimum: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _relative_path(path: object) -> bool:
    return (isinstance(path, str)
            and not any(c in path for c in "\\\x00\r\n")
            and all(part not in ("", ".", "..") for part in path.split("/")))


def iso_filename(version: str, variant: str) -> str:
    _check_version(version)
    _model_keys(variant)
    return f"aios-{version}-{variant}-x86_64.iso"


def iso_layout(variant: str) -> dict[str, str]:
    layout = dict(_INPUT_FILES.values())
    layout.update({_GRUB_CFG: "grub-config", _ESP_IMAGE: "esp-image",
                   _MANIFEST: "manifest", _CHECKSUMS: "checksums"})
    layout.update({f"models/{MODEL_FILES[key]}": "model" for key in _model_keys(variant)})
    return layout


def boot_entries() -> list[dict]:
    return [dict(id=mode, title=title, mode=mode, cmdline=f"quiet aios.mode={mode}")
            for mode, title in (("install", "Установить ИИ-ОС (Install AI-OS)"),
                                ("install-text", "Установить в текстовом режиме (text install)"),
                                ("live", "Запустить без установки (live)"))]


def render_grub_cfg(entries: list[dict], *, default_id: str, timeout: int) -> str:
    if not entries or not _int_at_least(timeout, 0):
        raise IsoError("Нужны пункты меню и неотрицательный целый таймаут.")
    default = next((i for i, entry in enumerate(entries) if entry.get("id") == default_id), None)
    if default is None:
        raise IsoError("Пункт по умолчанию не найден в меню GRUB.")
    lines = [f"set timeout={timeout}", f"set default={default}", ""]
    for entry in entries:
        title, cmdline = entry.get("title"), entry.get("cmdline")
        if not isinstance(title, str) or any(c in title for c in '"\\\r\n\x00'):
            raise IsoError("Недопустимый заголовок пункта меню GRUB.")
        if not isinstance(cmdline, str) or any(c in cmdline for c in "\r\n\x00;{}\\"):
            raise IsoError("Недопустимая строка параметров ядра.")
        lines.extend([f'menuentry "{title}" {{',
                      f"    linux /boot/vmlinuz-aios {cmdline}",
                      "    initrd /boot/initramfs-aios", "}", ""])
    return "\n".join(lines)


def build_manifest(*, variant: str, version: str, files: list[dict]) -> dict:
    _check_version(version)
    models = [MODEL_FILES[key] for key in _model_keys(variant)]
    if not isinstance(files, list) or any(not isinstance(record, dict)
                                         or not isinstance(record.get("path"), str) for record in files):
        raise IsoError("Для манифеста нужен список записей со строковыми путями.")
    return dict(schema=1, version=version, variant=variant, models=models,
                files=sorted((dict(record) for record in files), key=lambda record: record["path"]))


def validate_manifest(manifest: dict) -> list[str]:
    if not isinstance(manifest, dict):
        return ["Манифест должен быть объектом JSON."]

    errors = []
    if type(manifest.get("schema")) is not int or manifest["schema"] != 1:
        errors.append("Версия схемы манифеста должна быть 1.")
    variant = manifest.get("variant")
    try:
        models = [MODEL_FILES[key] for key in _model_keys(variant)]
        required_paths = iso_layout(variant).keys() - _METADATA
    except IsoError as exc:
        errors.append(str(exc))
        required_paths = set()
    else:
        if manifest.get("models") != models:
            errors.append("Список моделей не соответствует варианту ISO.")
    try:
        _check_version(manifest.get("version"))
    except IsoError as exc:
        errors.append(str(exc))

    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        errors.append("Список файлов манифеста должен быть непустым.")
        files = []
    seen = set()
    for index, record in enumerate(files, 1):
        if not isinstance(record, dict):
            errors.append(f"Запись файла №{index} не является объектом.")
            continue
        path = record.get("path")
        if not _relative_path(path):
            errors.append(f"В записи №{index} нужен безопасный относительный путь.")
        elif path in seen:
            errors.append(f"Путь указан дважды: {path!r}.")
        else:
            seen.add(path)
        if not _int_at_least(record.get("size"), 0):
            errors.append(f"В записи №{index} размер должен быть целым неотрицательным числом.")
        digest = record.get("sha256")
        if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
            errors.append(f"В записи №{index} неверная контрольная сумма SHA-256.")
    errors.extend(f"Не указан обязательный файл: {path}." for path in sorted(required_paths - seen))
    return errors


def render_sha256sums(files: list[dict]) -> str:
    return "".join(f"{record['sha256']}  {record['path']}\n"
                   for record in sorted(files, key=lambda record: record["path"]))


def parse_sha256sums(text: str) -> dict[str, str]:
    if not isinstance(text, str):
        raise IsoError("Список контрольных сумм должен быть текстом.")
    checksums = {}
    for number, line in enumerate(text.split("\n"), 1):
        line = line.removesuffix("\r")
        if not line:
            continue
        match = _SUM_LINE.fullmatch(line)
        if not match or not _relative_path(match[2]):
            raise IsoError(f"Неверный формат SHA256SUMS в строке {number}.")
        digest, path = match.groups()
        if path in checksums:
            raise IsoError(f"В SHA256SUMS дважды указан путь {path!r}.")
        checksums[path] = digest
    return checksums


def plan_split_for_fat32(name: str, size_bytes: int, limit: int = FAT32_FILE_LIMIT) -> list[dict]:
    if not isinstance(name, str) or not name or not _int_at_least(size_bytes, 0) or not _int_at_least(limit, 1):
        raise IsoError("Нужны имя файла, неотрицательный размер и положительный лимит FAT32.")
    if size_bytes <= limit:
        return [dict(name=name, size=size_bytes, offset=0)]
    return [dict(name=f"{name}.part{index:03d}", size=min(limit, size_bytes - offset), offset=offset)
            for index, offset in enumerate(range(0, size_bytes, limit), 1)]


def _path_arg(value: str) -> str:
    if not isinstance(value, str) or not value or "\x00" in value:
        raise IsoError("Пути должны быть непустыми строками.")
    if "/dev/" in value or Path(os.path.abspath(value)).is_relative_to("/dev"):
        raise IsoError("Использование путей устройств запрещено.")
    return f"./{value}" if value.startswith("-") else value


def plan_xorriso(*, tree: str, output: str, label: str = ISO_LABEL) -> list[str]:
    if not isinstance(label, str) or not re.fullmatch(r"[A-Z0-9_]{1,32}", label):
        raise IsoError("Недопустимая метка ISO.")
    return ["xorriso", "-as", "mkisofs", "-iso-level", "3", "-R", "-V", label,
            "-o", _path_arg(output), "-e", _ESP_IMAGE, "-no-emul-boot", "-isohybrid-gpt-basdat",
            _path_arg(tree)]


def estimate_disk_need(total_bytes: int) -> int:
    if not _int_at_least(total_bytes, 1):
        raise IsoError("Размер ISO должен быть положительным целым числом байт.")
    return 2 * total_bytes + GIB


def plan_build(*, variant: str, version: str, workdir: str, output_dir: str, inputs: dict) -> list[list[str]]:
    layout = iso_layout(variant)
    tree = _path_arg(os.path.join(_path_arg(workdir), "tree"))
    output_dir = _path_arg(output_dir)
    output = _path_arg(os.path.join(output_dir, iso_filename(version, variant)))
    required_inputs = (*_INPUT_FILES, "models_dir")
    if not isinstance(inputs, dict) or any(key not in inputs for key in required_inputs):
        raise IsoError(f"Нужны входные пути: {', '.join(required_inputs)}.")
    sources = {key: _path_arg(inputs[key]) for key in required_inputs}
    tree_dirs = sorted({os.path.dirname(os.path.join(tree, path)) for path in layout})
    steps = [["mkdir", "-p", "--", tree, *tree_dirs, output_dir]]
    for key, (target, _) in _INPUT_FILES.items():
        steps.append(["install", "-m", "0644", "--", sources[key], os.path.join(tree, target)])
    for key in _model_keys(variant):
        filename = MODEL_FILES[key]
        steps.append(["install", "-m", "0644", "--", os.path.join(sources["models_dir"], filename),
                      os.path.join(tree, "models", filename)])
    if inputs.get("sysroot_sqfs"):  # рабочий стол для live-режима (squashfs sysroot) → /sysroot.sqfs
        steps.append(["install", "-m", "0644", "--", _path_arg(inputs["sysroot_sqfs"]),
                      os.path.join(tree, "sysroot.sqfs")])
    if inputs.get("embed_model"):  # необязательная модель памяти e5-small → models/embed/
        embed = _path_arg(inputs["embed_model"])
        steps.append(["mkdir", "-p", "--", os.path.join(tree, "models", "embed")])
        steps.append(["install", "-m", "0644", "--", embed,
                      os.path.join(tree, "models", "embed", os.path.basename(embed))])

    esp = os.path.join(tree, _ESP_IMAGE)
    bootloader = os.path.join(tree, _INPUT_FILES["grub_efi"][0])
    steps.extend([
        ["python3", "-m", "iso_build", "write-grub-cfg", "--tree", tree],
        ["truncate", "-s", "32M", "--", esp],
        ["mkfs.vfat", "-F", "16", esp],
        ["mmd", "-i", esp, "::/EFI", "::/EFI/BOOT"],
        ["mcopy", "-i", esp, bootloader, "::/EFI/BOOT/BOOTX64.EFI"],
        ["python3", "-m", "iso_build", "write-manifest", "--tree", tree,
         "--variant", variant, "--version", version],
        plan_xorriso(tree=tree, output=output),
        ["sha256sum", "--", output],
    ])
    return steps


def _checked_path(path: Path) -> Path:
    resolved = path.resolve()
    _path_arg(str(resolved))
    return resolved


def _write_text(tree: Path, relative_path: str, text: str) -> None:
    dest = tree / relative_path
    if not _checked_path(dest).is_relative_to(tree):
        raise IsoError(f"Путь {relative_path} ведёт за пределы дерева ISO.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Замена вместо записи по существующему пути: не изменяем цель ссылки.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                     dir=dest.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(text)
            stream.close()
            tmp.chmod(0o644)
            tmp.replace(dest)
        finally:
            tmp.unlink(missing_ok=True)


def _write_manifest(tree: Path, variant: str, version: str) -> int:
    tree = _checked_path(tree)
    _model_keys(variant)
    _check_version(version)
    files = []
    for path in tree.rglob("*"):
        relative_path = path.relative_to(tree).as_posix()
        info = path.stat(follow_symlinks=False)
        if relative_path not in _METADATA and stat.S_ISREG(info.st_mode):
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            files.append(dict(path=relative_path, size=info.st_size, sha256=digest))
    manifest = build_manifest(variant=variant, version=version, files=files)
    errors = validate_manifest(manifest)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 2
    _write_text(tree, _MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    _write_text(tree, _CHECKSUMS, render_sha256sums(files))
    return 0


def _existing_directory(path: Path) -> Path:
    while not path.exists():
        path = path.parent
    if not path.is_dir():
        raise IsoError(f"Ожидался каталог: {path}.")
    return path


def _check_build_space(tree: Path, iso: Path, total: int) -> None:
    target_tree, target_iso = _checked_path(tree), _checked_path(iso)
    if tree.is_symlink() or (tree.exists() and (not tree.is_dir() or any(tree.iterdir()))):
        raise IsoError(f"Для сборки нужно новое или пустое дерево: {tree}.")
    if iso.is_symlink() or iso.exists() or target_iso.is_relative_to(target_tree):
        raise IsoError("Выходной ISO должен быть новым файлом вне дерева сборки.")

    work_fs = _existing_directory(target_tree)
    output_fs = _existing_directory(target_iso.parent)
    need = estimate_disk_need(total)
    if work_fs.stat().st_dev == output_fs.stat().st_dev:
        volumes = [(work_fs, need)]
    else:
        volumes = [(work_fs, need - total), (output_fs, total)]
    for directory, required in volumes:
        if shutil.disk_usage(directory).free < required:
            raise IsoError(f"Недостаточно места в {directory}: требуется {required} байт.")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Сборка установочного ISO ИИ-ОС")
    commands = parser.add_subparsers(dest="command", required=True)
    manifest = commands.add_parser("write-manifest")
    manifest.add_argument("--tree", type=Path, required=True)
    manifest.add_argument("--variant", choices=_VARIANTS, required=True)
    manifest.add_argument("--version", required=True)
    grub = commands.add_parser("write-grub-cfg")
    grub.add_argument("--tree", type=Path, required=True)
    grub.add_argument("--default", default="install")
    grub.add_argument("--timeout", type=int, default=5)
    for name in ("plan", "run"):
        command = commands.add_parser(name)
        command.add_argument("--variant", choices=_VARIANTS, required=True)
        command.add_argument("--version", required=True)
        command.add_argument("--workdir", required=True)
        command.add_argument("--output-dir", required=True)
        command.add_argument("--inputs-json", type=Path, required=True)
        command.add_argument("--base-bytes", type=int, default=GIB)
        if name == "run":
            command.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        return exc.code

    try:
        if args.command == "write-manifest":
            return _write_manifest(args.tree, args.variant, args.version)
        if args.command == "write-grub-cfg":
            cfg = render_grub_cfg(boot_entries(), default_id=args.default, timeout=args.timeout)
            _write_text(_checked_path(args.tree), _GRUB_CFG, cfg)
            return 0

        if not _int_at_least(args.base_bytes, 1):
            raise IsoError("--base-bytes должен быть положительным числом байт.")
        inputs = json.loads(args.inputs_json.read_text(encoding="utf-8"))
        steps = plan_build(variant=args.variant, version=args.version, workdir=args.workdir,
                           output_dir=args.output_dir, inputs=inputs)
        if args.command == "plan" or args.dry_run:
            for step in steps:
                print(shlex.join(step))
            return 0

        total = args.base_bytes + sum(_MODEL_BYTES[key] for key in _model_keys(args.variant))
        _check_build_space(Path(args.workdir) / "tree",
                           Path(args.output_dir) / iso_filename(args.version, args.variant), total)
        module_dir = str(Path(__file__).resolve().parent)
        pythonpath = os.environ.get("PYTHONPATH")
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [module_dir, pythonpath])))
        for step in steps:
            if step[:3] == ["python3", "-m", "iso_build"]:
                subprocess.run(step, check=True, env=env)
            else:
                subprocess.run(step, check=True)
    except (IsoError, OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Ошибка сборки ISO: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
