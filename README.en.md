# AI-OS (ИИ-ОС)

[Русский](README.md)

An experimental Linux distribution where a language model is a system service rather than an app in the tray.
The model starts from the initramfs right after the kernel and gets tools to manage the system (packages,
files, network, settings, windows). Every change it makes is preceded by a btrfs snapshot, so anything it does
can be rolled back.

This is early work. Don't use it as your main OS; trying it in a VM is fine.

![Desktop](docs/screenshots/desktop.png)

## What's inside

- Linux 6.18 LTS with EFI stub and an Alpine (musl) initramfs. No bootloader: the kernel with the embedded
  initramfs sits on the ESP as `BOOTX64.EFI`.
- `aiosd`, a Python daemon: chat, tool calls, action journal, confirmations, snapshots. Chat is available on the
  desktop, on tty1 and in a browser (`:9080`, token login).
- llama.cpp (`llama-server`) built for musl. Default model is Qwen3-8B Q4_K_M, shipped inside the ISO.
- LXQt 2 desktop on the labwc Wayland compositor, with our own start menu, assistant panel, ask bar,
  settings center, editor and dark theme. UI in Russian and English.
- Persistent memory: all chats and system events in SQLite, FTS5 plus multilingual-e5-small vectors.
- btrfs with `@`, `@snapshots`, `@models` subvolumes; roll back from the chat or via `/aios/etc/rollback-to`.

The model does not run inside the kernel. Inference runs in user space as root, so a model crash or OOM
shouldn't take the machine down.

## Requirements

| | Minimum | Comfortable |
|---|---|---|
| CPU | x86-64 with AVX2 (Haswell or newer) | 8+ threads |
| RAM | 6 GB (Qwen3-8B) | 16 GB; 16+ for Qwen3-Next-80B-A3B, 32–48 better |
| Disk | 30 GB | 100 GB if you want Qwen3-Next (~48 GB of weights) |
| Firmware | UEFI, Secure Boot off | |
| GPU | not needed, llvmpipe renders everything | |

No GPU inference yet: llama.cpp is built CPU-only. Tested in QEMU/KVM, QEMU TCG (slow) and Hyper-V Gen 2;
barely on real hardware.

## Install

1. Download the ISO from [Releases](../../releases) and check the sha256.
2. Boot it (UEFI, Secure Boot off). GRUB offers: install, text-mode install, and run without installing (live).
3. The installer asks for language, keyboard layouts, time zone, network, disk and user.
   **The chosen disk is wiped**; you have to type a confirmation phrase.
4. After reboot you land on the desktop.

Unattended install: a FAT disk labelled `AIOSAUTO` with `answers.json` (see `scripts/iso/vm-test.py`).

## Models

- **Qwen3-8B Q4_K_M** — in the ISO, works out of the box.
- **Qwen3-Next-80B-A3B** — downloaded if RAM and disk allow (installer offers it, or Settings → Model,
  or `/model install next`). Slow on CPU: roughly 1–3 tokens/s on 4 cores.
- **Your own model** — any OpenAI-compatible API (`/model custom <url> --token-file F` or `engine.providers`
  in the config). No default endpoints or keys are shipped.
- **multilingual-e5-small** — embeddings for memory, installed with the system.

## Build

Linux x86-64 with sudo, ~40 GB free, a few hours for the first kernel build.

```sh
pip install -r requirements.txt && pytest
scripts/build-image/alpine-env.sh --dir /var/aios-build/alpine
scripts/download-kernel.sh --series 6.18 --dest /var/aios-build/src
tar -xf /var/aios-build/src/linux-6.18.65.tar.xz -C /var/aios-build/src
mkdir -p /var/aios-iso/models && curl -fL -o /var/aios-iso/models/Qwen3-8B-Q4_K_M.gguf \
    https://huggingface.co/Qwen/Qwen3-8B-GGUF/resolve/main/Qwen3-8B-Q4_K_M.gguf
scripts/iso/make-iso.sh --work /var/aios-iso --alpine /var/aios-build/alpine \
    --kernel-src /var/aios-build/src/linux-6.18.65 --version 0.4.0
scripts/iso/vm-test.py install --iso /var/aios-iso/out/aios-0.4.0-lite-x86_64.iso --work /tmp/vmtest --accel kvm
```

Docs are in Russian: [docs/iso.md](docs/iso.md), [docs/desktop.md](docs/desktop.md),
[docs/architecture.md](docs/architecture.md), [docs/memory.md](docs/memory.md).

## Known limitations

- CPU only (no CUDA/Vulkan/ROCm).
- The model makes mistakes. Risky actions need confirmation, but read what it's about to do.
- Secure Boot is off by default; the shim chain exists but needs manual MOK enrollment.
- No sound, Wi-Fi or USB automount yet.
- The ISO is large (~5–6 GB) because the model is inside.

## License

Code and docs: [GNU GPL 2.0](LICENSE). Models have their own licenses: Qwen3 — Apache-2.0,
multilingual-e5-small — MIT, llama.cpp — MIT.
