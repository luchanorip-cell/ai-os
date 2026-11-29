#!/usr/bin/python3
"""Установщик ИИ-ОС (текстовый фронтенд aios.installer_flow).

Логика шагов — aios.installer_flow, проверка ответов — aios.install_config, диск — aios.install_disk,
выбор модели — aios.model_catalog, раскладки — aios.keyboard.
Запуск: aios-installer.py [--auto answers.json] [--iso /run/aios/iso] [--after reboot|poweroff|none]
Маркеры AIOS-MARK для 027 пишутся в /dev/ttyS0.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, "/usr/lib/aios/modules")

import yaml  # noqa: E402

from aios import install_config as ic, install_disk as idisk, installer_flow as flow, keyboard, model_catalog  # noqa: E402
from aios import embed_install, embed_provision  # noqa: E402

TARGET = "/mnt/target"
LOG = "/run/aios/installer.log"
TZ_CHOICES = ["Europe/Moscow", "Europe/Kaliningrad", "Europe/Samara", "Asia/Yekaterinburg", "Asia/Novosibirsk",
              "Asia/Vladivostok", "Europe/Kiev", "Europe/Minsk", "Europe/Berlin", "Europe/London", "America/New_York",
              "UTC"]


def uptime() -> str:
    return open("/proc/uptime").read().split()[0]


def mark(stage: str, extra: str = "") -> None:
    line = f"AIOS-MARK {stage} {extra + ' ' if extra else ''}{uptime()}"
    try:
        with open("/dev/ttyS0", "w") as s:
            s.write(line + "\r\n")
    except OSError:
        pass
    logf(line)


def logf(msg: str) -> None:
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(time.strftime("%H:%M:%S ") + msg + "\n")


def run(argv, stdin=None, check=True, quiet=False):
    argv = list(argv)
    # busybox mount без -t перебирает все ФС и сыплет ошибками в консоль: subvol= бывает только у btrfs
    if argv and argv[0] == "mount" and "-t" not in argv and any("subvol=" in x for x in argv):
        argv[1:1] = ["-t", "btrfs"]
    logf("$ " + " ".join(argv))
    p = subprocess.run(argv, input=stdin, capture_output=True, text=True)
    if p.stdout or p.stderr:
        logf((p.stdout + p.stderr)[-3000:])
    if check and p.returncode != 0:
        raise RuntimeError(f"команда {' '.join(argv[:3])}… завершилась с кодом {p.returncode}: {(p.stderr or p.stdout)[-400:]}")
    return p


class Installer:
    def __init__(self, iso: str, lang: str = "ru") -> None:
        self.iso = iso
        self.lang = lang
        self.weights = None
        self.t0 = time.time()

    def t(self, key: str, **kw) -> str:
        try:
            return flow.t(self.lang, key, **kw)
        except Exception:  # noqa: BLE001
            return key

    # --- железо и диски ------------------------------------------------------------
    def disks(self) -> list[dict]:
        p = run(["lsblk", "-J", "-b", "-o", "NAME,PATH,SIZE,TYPE,RM,RO,ROTA,MODEL,TRAN,MOUNTPOINTS"], check=False)
        try:
            data = json.loads(p.stdout)
            return [d for d in idisk.parse_lsblk(data)
                    if not d["is_installer_media"] and not d["in_use"] and d["size_bytes"] >= 8 * 2**30]
        except Exception as exc:  # noqa: BLE001
            logf(f"lsblk: {exc}")
            return []

    def profile(self, disk_bytes: int) -> dict:
        cpu = open("/proc/cpuinfo").read()
        mem = int(next(ln.split()[1] for ln in open("/proc/meminfo") if ln.startswith("MemTotal"))) * 1024
        return {"ram_bytes": mem, "vram_bytes": 0, "cpu_threads": os.cpu_count() or 1,
                "disk_free_bytes": max(disk_bytes - 20 * 2**30, 0), "avx2": " avx2" in cpu, "avx512": " avx512f" in cpu}

    # --- интерактивные шаги ---------------------------------------------------------------
    def menu(self, title: str, options: list[dict], default: str | None = None) -> str:
        while True:
            print("\n" + flow.render_text_menu(title, options, default=default))
            raw = input("> ")
            try:
                return flow.parse_menu_choice(raw, options, default)
            except Exception as exc:  # noqa: BLE001
                print(f"  {exc}")

    def ask(self) -> dict:
        print("\n\033[1;36m" + ("ИИ-ОС — установка" if self.lang == "ru" else "AI-OS setup") + "\033[0m")
        a: dict = {}
        lang = self.menu("Язык / Language", [{"id": "ru_RU.UTF-8", "label": "Русский"},
                                             {"id": "en_US.UTF-8", "label": "English"}], "ru_RU.UTF-8")
        a["language"] = lang
        self.lang = "ru" if lang.startswith("ru") else "en"
        ru = self.lang == "ru"
        kb = self.menu("Раскладки клавиатуры" if ru else "Keyboard layouts",
                       [{"id": "us,ru:alt_shift", "label": "US + Русская, Alt+Shift"},
                        {"id": "us,ru:ctrl_shift", "label": "US + Русская, Ctrl+Shift"},
                        {"id": "us,ru:super_space", "label": "US + Русская, Super+Space"},
                        {"id": "us:alt_shift", "label": "Только US" if ru else "US only"}], "us,ru:alt_shift")
        layouts, switch = kb.split(":")
        a["keyboard"] = {"layouts": layouts.split(","), "switch": switch}
        tz = self.menu("Часовой пояс" if ru else "Time zone", [{"id": z, "label": z} for z in TZ_CHOICES] +
                       [{"id": "other", "label": "Другой…" if ru else "Other…"}], "Europe/Moscow")
        if tz == "other":
            tz = input("Region/City: ").strip()
        a["timezone"] = tz
        net = self.menu("Сеть" if ru else "Network", [{"id": "dhcp", "label": "DHCP (автоматически)" if ru else "DHCP"},
                                                      {"id": "offline", "label": "Без сети" if ru else "Offline"}], "dhcp")
        a["network"] = {"mode": net}
        disks = self.disks()
        if not disks:
            raise RuntimeError("Не найдено дисков для установки" if ru else "No disks found")
        opts = [{"id": d["path"], "label": f"{d['path']}  {d['size_bytes'] / 2**30:.0f} ГиБ  {d.get('model') or ''}"} for d in disks]
        a["disk"] = self.menu("Диск (будет полностью стёрт)" if ru else "Disk (will be erased)", opts, opts[0]["id"])
        size = next(d["size_bytes"] for d in disks if d["path"] == a["disk"])
        rec = model_catalog.select_default_model(self.profile(size))
        nxt = rec["model_id"] == model_catalog.NEXT_ID
        print(("Рекомендация 025: " if ru else "Recommendation: ") + "; ".join(rec.get("reasons", [])))
        a["model"] = self.menu("Модель ИИ" if ru else "AI model", [
            {"id": "qwen3-8b", "label": "Qwen3-8B (с ISO, 5 ГБ, работает сразу)" if ru else "Qwen3-8B (from ISO, works offline)"},
            {"id": "qwen3-next-80b-a3b", "label": ("Qwen3-8B сейчас + докачать Qwen3-Next-80B (48 ГБ) из интернета"
                                                   if ru else "Qwen3-8B now + download Qwen3-Next-80B (48 GB)")},
            {"id": "custom", "label": "Своя модель по URL (настроить после установки)" if ru else "Custom API (configure later)"}],
            "qwen3-next-80b-a3b" if nxt else "qwen3-8b")
        a["hostname"] = input(("Имя компьютера" if ru else "Hostname") + " [aios-pc]: ").strip() or "aios-pc"
        a["username"] = input(("Имя пользователя" if ru else "User name") + ": ").strip()
        a["fullname"] = ""
        while True:
            pw = getpass.getpass("Пароль: " if ru else "Password: ")
            chk = ic.password_check(pw, a["username"])
            if not chk["ok"]:
                print("  " + " ".join(chk["problems"]))
                continue
            if getpass.getpass("Повторите: " if ru else "Repeat: ") == pw:
                a["password"] = a["password_confirm"] = pw
                break
            print("  не совпадает" if ru else "  mismatch")
        try:
            print("\n" + flow.render_summary({"language": a["language"], "keyboard": a["keyboard"], "timezone": a["timezone"],
                                              "network": a["network"], "disk": {"device": a["disk"]}, "model": a["model"],
                                              "user": {"username": a["username"], "hostname": a["hostname"]}}, self.lang))
        except Exception:  # noqa: BLE001
            pass
        phrase = idisk.erase_phrase(a["disk"])
        typed = input(f"\nДля подтверждения введите: {phrase}\n> " if ru else f"\nType to confirm: {phrase}\n> ")
        if not idisk.check_erase_confirmation(a["disk"], typed):
            raise SystemExit("Отменено" if ru else "Cancelled")
        return a

    # --- выполнение ---------------------------------------------------------------------------
    PHASES = {"partition": ("Разметка диска", "Partitioning"), "format": ("Файловые системы btrfs", "Filesystems"),
              "system": ("Копирование системы", "Copying system"), "models": ("Копирование модели ИИ", "Copying AI model"),
              "bootloader": ("Загрузчик UEFI", "UEFI boot loader"), "configure": ("Настройка системы", "Configuring"),
              "finalize": ("Завершение", "Finishing")}

    def progress(self, phase: str, frac: float) -> None:
        pct = int(round(flow.install_progress(self.weights, phase, frac)))
        if (phase, pct) == getattr(self, "_last", None):
            return
        self._done = getattr(self, "_done", set())
        if getattr(self, "_last", None) and self._last[0] != phase:
            self._done.add(self._last[0])
        self._last = (phase, pct)
        mark("install-progress", str(pct))
        ru = self.lang == "ru"
        name = self.PHASES.get(phase, (phase, phase))[0 if ru else 1]
        bar = "#" * (pct * 40 // 100) + "-" * (40 - pct * 40 // 100)
        el = int(time.time() - self.t0)
        if sys.stdout.isatty():
            title = "ИИ-ОС — установка" if ru else "AI-OS — installation"
            done = [self.PHASES[p][0 if ru else 1] for p in self.PHASES if p in self._done and p != phase]
            sys.stdout.write("\033[2J\033[H\n  " + title + "\n  " + "=" * len(title) + "\n\n")
            for d in done:
                sys.stdout.write(f"   [ok] {d}\n")
            sys.stdout.write(f"   [..] {name}\n\n   [{bar}] {pct:3d}%   {el // 60:02d}:{el % 60:02d}\n\n")
            sys.stdout.write(("   Журнал: " if ru else "   Log: ") + LOG + "\n")
            sys.stdout.flush()
        else:
            print(f"  [{pct:3d}%] {name}")


    def build_cfg(self, a: dict) -> dict:
        ans = dict(a)
        given_hash = ans.pop("password_hash", None)
        if given_hash and not ans.get("password"):
            ans["password"] = ans["password_confirm"] = "Tmp-" + os.urandom(8).hex() + "!"
        cfg = ic.build_config(ans)
        if given_hash:
            if not ic._PASSWORD_HASH.fullmatch(given_hash):
                raise RuntimeError("password_hash должен быть SHA-512 crypt ($6$…)")
            cfg["password_hash"] = given_hash
        return cfg

    def install(self, a: dict) -> None:
        cfg = self.build_cfg(a)
        logf("конфигурация: " + json.dumps(ic.redacted_config(cfg), ensure_ascii=False))
        dev = idisk.validate_device(a["disk"])
        model_action = "download" if cfg["model"] == model_catalog.NEXT_ID else "copy"
        self.weights = flow.phase_weights(model_action)
        small = model_catalog.MODELS[model_catalog.SMALL_ID]
        src_model = os.path.join(self.iso, "models", small["filename"])
        disk = next((d for d in self.disks() if d["path"] == dev), None)
        if not disk:
            raise RuntimeError(f"диск {dev} не найден")
        layout = idisk.plan_layout(disk["size_bytes"], model_bytes=small["bytes"])
        rot = bool(disk.get("rotational"))
        # 1. разметка
        self.progress("partition", 0.0)
        for c in idisk.plan_partition_commands(dev, layout):
            if c[0] == "partprobe" and not shutil.which("partprobe"):
                c = ["partx", "-u", dev]
            if c[0] == "udevadm" and not shutil.which("udevadm"):
                time.sleep(1)
                continue
            run(c, check=c[0] not in ("partprobe", "partx", "udevadm", "wipefs"))
        time.sleep(1)
        run(["mdev", "-s"], check=False)
        self.progress("partition", 1.0)
        # 2. файловые системы и подтома @, @snapshots, @models
        self.progress("format", 0.0)
        os.makedirs(TARGET, exist_ok=True)
        for c in idisk.plan_format_and_mount(dev, target=TARGET, rotational=rot):
            run(c, check=c[:3] != ["btrfs", "property", "set"])
        self.progress("format", 1.0)
        # 3. система: ядро+initramfs (EFI) и sysroot с оболочкой (payload)
        self.progress("system", 0.0)
        os.makedirs(f"{TARGET}/aios/payload", exist_ok=True)
        shutil.copy2(os.path.join(self.iso, "aios/payload/BOOTX64.EFI"), f"{TARGET}/aios/payload/BOOTX64.EFI")
        os.makedirs(f"{TARGET}/sysroot", exist_ok=True)
        tar = os.path.join(self.iso, "aios/payload/system.tar.zst")
        total = os.path.getsize(tar)
        p = subprocess.Popen(f"zstd -dc '{tar}' | tar -x -C '{TARGET}/sysroot' -f -", shell=True)
        while p.poll() is None:
            time.sleep(2)
            self.progress("system", 0.5)
        if p.returncode != 0:
            raise RuntimeError("распаковка system.tar.zst не удалась")
        self.progress("system", 1.0)
        # 4. модели: Qwen3-8B с ISO в @models (Qwen3-Next — докачка после установки)
        self.progress("models", 0.0)
        dst = f"{TARGET}/models/{small['filename']}"
        size = os.path.getsize(src_model)
        with open(src_model, "rb") as fi, open(dst + ".part", "wb") as fo:
            done = 0
            last = 0.0
            while True:
                buf = fi.read(16 << 20)
                if not buf:
                    break
                fo.write(buf)
                done += len(buf)
                if time.time() - last > 3:
                    last = time.time()
                    self.progress("models", done / size * (0.5 if model_action == "download" else 1.0))
        os.replace(dst + ".part", dst)
        # модель памяти e5-small с ISO (если есть), иначе aiosd докачает по /memory install
        try:
            self.embed = embed_install.install_from_iso(self.iso, f"{TARGET}/models")
        except Exception as exc:  # noqa: BLE001
            self.embed = {"action": "skip", "reason": str(exc)[:120]}
        logf(f"модель памяти: {self.embed.get('action')} ({self.embed.get('reason')})")
        self.progress("models", 0.5 if model_action == "download" else 1.0)
        # 5. загрузчик: EFI stub в ESP + запись NVRAM (не фатально, если efivars недоступны)
        self.progress("bootloader", 0.0)
        for c in idisk.plan_bootloader(device=dev, target=TARGET):
            run(c, check=c[0] != "efibootmgr")
        self.progress("bootloader", 1.0)
        # 6. настройка: aios.yaml, файлы конфигурации и раскладки, пользователь, часовой пояс
        self.progress("configure", 0.0)
        self.configure(cfg, a)
        self.progress("configure", 1.0)
        # 7. завершение
        self.progress("finalize", 0.0)
        run(["sync"])
        for m in (f"{TARGET}/boot/efi", f"{TARGET}/models", f"{TARGET}/.snapshots", TARGET):
            run(["umount", m], check=False)
        self.progress("finalize", 1.0)

    def configure(self, cfg: dict, a: dict) -> None:
        base = yaml.safe_load(open("/etc/aios/aios.yaml"))
        lang = "ru" if cfg["language"].startswith("ru") else "en"
        base.setdefault("ui", {})["lang"] = lang
        base["engine"]["backend"] = "builtin"
        base["engine"]["builtin"]["model_file"] = model_catalog.MODELS[model_catalog.SMALL_ID]["filename"]
        base["engine"]["builtin"]["models_dir"] = "/models"
        base["engine"]["builtin"]["auto_install"] = "none"
        kb = {"layouts": list(cfg["keyboard"]["layouts"]), "hotkey": cfg["keyboard"]["switch"]}
        if keyboard.validate_config(kb):
            kb = keyboard.default_config_for_language(lang)
        base["keyboard"] = kb
        if getattr(self, "embed", {}).get("path"):  # память с эмбеддингами сразу после установки
            base = embed_provision.config_patch(base, "/models/embed/" + embed_provision.EMBED_FILE)
        base["install"] = {"date": time.strftime("%Y-%m-%dT%H:%M:%S"), "model_choice": cfg["model"],
                           "download_next": cfg["model"] == model_catalog.NEXT_ID,
                           "timezone": cfg["timezone"], "hostname": cfg["hostname"], "username": cfg["username"]}
        if cfg["network"].get("mode") == "offline":
            base["install"]["network"] = "offline"
        os.makedirs(f"{TARGET}/etc", exist_ok=True)
        with open(f"{TARGET}/etc/aios.yaml", "w", encoding="utf-8") as f:
            f.write("# Конфигурация ИИ-ОС, создана установщиком\n")
            yaml.safe_dump(base, f, allow_unicode=True, sort_keys=False)
        sysroot = f"{TARGET}/sysroot"
        for rel, text in {**ic.render_target_files(cfg), **keyboard.render_target_files(kb)}.items():
            path = os.path.join(sysroot, rel.lstrip("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w").write(text)
        for st in ic.plan_account_steps(cfg, target=sysroot):
            run(st["argv"], stdin=st["stdin"], check=st["argv"][0] != "ln")
        for d in ("var/log/aios", "etc/ssh", "home", "etc/secrets"):
            os.makedirs(f"{TARGET}/{d}", exist_ok=True)
        os.chmod(f"{TARGET}/etc/secrets", 0o700)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--auto")
    ap.add_argument("--iso", default="/run/aios/iso")
    ap.add_argument("--after", default="reboot", choices=["reboot", "poweroff", "none"])
    args = ap.parse_args()
    mark("installer-started")
    try:  # сообщения ядра не должны ломать экран установщика
        with open("/proc/sys/kernel/printk", "w") as f:
            f.write("1")
    except OSError:
        pass
    inst = Installer(args.iso)
    try:
        if args.auto:
            answers = json.load(open(args.auto))
            args.after = answers.pop("after", args.after)
            inst.lang = "ru" if answers.get("language", "ru").startswith("ru") else "en"
            print("Автоматическая установка по файлу ответов" if inst.lang == "ru" else "Unattended install")
        else:
            answers = inst.ask()
        inst.install(answers)
    except (Exception, SystemExit) as exc:  # noqa: BLE001
        mark("install-failed")
        logf(f"ОШИБКА: {exc}")
        print(f"\n\033[1;31mУстановка не удалась: {exc}\033[0m\nЖурнал: {LOG}")
        return 1
    mark("install-done")
    ru = inst.lang == "ru"
    print("\nГотово! Извлеките установочный носитель." if ru else "\nDone! Remove the installation media.")
    if args.after != "none":
        mark("reboot")
        time.sleep(2)
        subprocess.run([args.after, "-f"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
