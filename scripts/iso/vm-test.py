#!/usr/bin/env python3
"""Проверка ISO ИИ-ОС в QEMU по маркерам AIOS-MARK (aios.vmtest).

  vm-test.py install --iso X.iso --work DIR [--accel kvm] [--mem 6144] # ISO + пустой диск + файл ответов
  vm-test.py boot --work DIR # загрузка установленной системы
Секреты (пароль тестового пользователя, токен веб-чата) пишутся только в файлы WORK/*.txt (0600), не в вывод.
"""
import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from aios import install_config, vmtest  # noqa: E402

OVMF_CODE = "/usr/share/OVMF/OVMF_CODE_4M.fd"
OVMF_VARS = "/usr/share/OVMF/OVMF_VARS_4M.fd"


def answers_disk(work: str, disk_dev: str) -> str:
    pw_file = os.path.join(work, "test-user-password.txt")
    if not os.path.exists(pw_file):
        pw = "Aios-" + secrets.token_urlsafe(12)
        fd = os.open(pw_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.write(fd, pw.encode())
        os.close(fd)
    pw = open(pw_file).read().strip()
    ans = {"language": "ru_RU.UTF-8", "keyboard": {"layouts": ["us", "ru"], "switch": "alt_shift"},
           "timezone": "Europe/Moscow", "network": {"mode": "dhcp"}, "disk": disk_dev, "model": "qwen3-8b",
           "hostname": "aios-test", "username": "aios", "fullname": "Тестовый пользователь",
           "password_hash": install_config.sha512_crypt(pw, install_config.generate_salt()), "after": "poweroff"}
    d = os.path.join(work, "answers")
    os.makedirs(d, exist_ok=True)
    js = os.path.join(d, "answers.json")
    with open(js, "w") as f:
        json.dump(ans, f, ensure_ascii=False, indent=1)
    img = os.path.join(work, "answers.img")
    if os.path.exists(img):
        os.remove(img)
    subprocess.run(["/sbin/mkfs.vfat", "-C", "-n", "AIOSAUTO", img, "4096"], check=True, capture_output=True)
    subprocess.run(["mcopy", "-i", img, js, "::/answers.json"], check=True)
    return img


def qemu(args, iso=None, extra=()):
    disk = os.path.join(args.work, "disk.qcow2")
    vars_ = os.path.join(args.work, "OVMF_VARS.fd")
    if not os.path.exists(vars_):
        shutil.copy(OVMF_VARS, vars_)
    serial = os.path.join(args.work, f"serial-{args.cmd}.log")
    if os.path.exists(serial):
        os.remove(serial)
    argv = vmtest.qemu_argv(iso=iso or os.path.join(args.work, "none.iso"), disk=disk, ovmf_code=OVMF_CODE,
                            ovmf_vars=vars_, serial_log=serial, memory_mb=args.mem, cpus=args.cpus, accel=args.accel)
    if not iso:  # установленная система: без CD
        i = argv.index(f"file={os.path.join(args.work, 'none.iso')},media=cdrom,readonly=on")
        del argv[i - 1:i + 1]
        argv[argv.index("order=dc")] = "order=c"
    argv[argv.index("user,id=n0")] = f"user,id=n0,hostfwd=tcp:127.0.0.1:{args.port}-:9080"
    argv += ["-monitor", f"unix:{args.work}/qmon-{args.cmd},server,nowait", "-vga", "std", *extra]
    if args.accel == "tcg":  # без KVM: эмулируем современный CPU (AVX2 для llama.cpp)
        argv[argv.index("-accel") + 1] = "tcg,thread=multi,tb-size=1024"
        argv += ["-cpu", "max"]
    if args.accel == "kvm":
        argv = ["sudo", "-n", *argv]
    print(" ".join(argv))
    return subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=open(os.path.join(args.work, f"qemu-{args.cmd}.err"), "w")), serial


def screendump(work, cmd, tag):
    """Скриншот экрана ВМ через монитор QEMU (ppm -> png)."""
    import socket
    ppm = os.path.join(work, f"shot-{cmd}-{tag}.ppm")
    try:
        s = socket.socket(socket.AF_UNIX)
        s.connect(os.path.join(work, f"qmon-{cmd}"))
        s.settimeout(3)
        s.recv(4096)  # приветствие монитора
        s.sendall(f"screendump {ppm}\n".encode())
        buf = b""
        while not buf.rstrip().endswith(b"(qemu)") or buf.count(b"(qemu)") < 2:
            d = s.recv(65536)
            if not d:
                break
            buf += d
        s.close()
        from PIL import Image
        Image.open(ppm).save(ppm[:-4] + ".png")
        os.remove(ppm)
    except Exception as exc:  # noqa: BLE001
        print(f"  screendump: {exc}", file=sys.stderr, flush=True)


def wait_marks(serial, scenario_stages, timeout, shots=None):
    t0 = time.time()
    seen = []
    last_shot = 0
    while time.time() - t0 < timeout:
        if shots and time.time() - last_shot >= shots[2]:
            last_shot = time.time()
            screendump(shots[0], shots[1], f"{int(last_shot - t0):04d}s")
        txt = open(serial, errors="replace").read() if os.path.exists(serial) else ""
        ev = vmtest.parse_serial_log(txt)
        stages = [e["stage"] for e in ev]
        for s in stages[len(seen):]:
            print(f"  [{time.time() - t0:6.0f}s] AIOS-MARK {s}", flush=True)
        seen = stages
        if all(s in stages or f"AIOS-MARK {s} " in txt for s in scenario_stages) or "install-failed" in txt:
            return ev, txt
        time.sleep(3)
    return vmtest.parse_serial_log(open(serial, errors="replace").read()), ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["install", "boot"])
    ap.add_argument("--iso")
    ap.add_argument("--work", required=True)
    ap.add_argument("--accel", default="kvm")
    ap.add_argument("--mem", type=int, default=6144)
    ap.add_argument("--cpus", type=int, default=4)
    ap.add_argument("--disk-gb", type=int, default=80)
    ap.add_argument("--port", type=int, default=19081)
    ap.add_argument("--timeout", type=int, default=3600)
    args = ap.parse_args()
    os.makedirs(args.work, exist_ok=True)
    if args.cmd == "install":
        disk = os.path.join(args.work, "disk.qcow2")
        if os.path.exists(disk):
            os.remove(disk)
        for f in ("OVMF_VARS.fd",):
            if os.path.exists(os.path.join(args.work, f)):
                os.remove(os.path.join(args.work, f))
        subprocess.run(vmtest.qemu_img_argv(disk, args.disk_gb), check=True, capture_output=True)
        img = answers_disk(args.work, "/dev/vda")
        p, serial = qemu(args, iso=args.iso, extra=["-drive", f"file={img},if=virtio,format=raw,readonly=on"])
        ev, _ = wait_marks(serial, ["install-done", "reboot"], args.timeout, shots=(args.work, "install", 30))
        try:
            p.wait(timeout=120)
        except subprocess.TimeoutExpired:
            pass
        v = vmtest.verdict(ev, scenario="live")
    else:
        p, serial = qemu(args)
        ev, _ = wait_marks(serial, ["installed-boot", "chat-ready", "model-ready"], args.timeout, shots=(args.work, "boot", 60))
        v = {"events": ev[-10:]}
    print(json.dumps(v, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
