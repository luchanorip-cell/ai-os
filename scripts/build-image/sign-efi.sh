#!/usr/bin/env bash
# Подпись BOOTX64.EFI своим ключом (aios.secureboot) и раскладка shim для Hyper-V Secure Boot.
#   sign-efi.sh --keys DIR --efi BOOTX64.EFI --out BOOTX64.signed.EFI [--shim-dir OUTDIR]
# Ключи (DB.key/DB.crt/DB.cer) создаются в DIR, если их нет. DIR обязан быть ВНЕ репозитория.
# --shim-dir: кладёт shimx64.efi (подписан Microsoft UEFI CA, из Debian shim-signed) как BOOTX64.EFI,
#   mmx64.efi (MokManager), наш подписанный ядро-EFI как grubx64.efi и DB.cer для «Enroll key from disk».
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/../.." && pwd)"
KEYS=""; EFI=""; OUT=""; SHIMDIR=""
while [[ $# -gt 0 ]]; do
  case "$1" in --keys) KEYS="$(readlink -m "$2")"; shift 2;; --efi) EFI="$2"; shift 2;; --out) OUT="$2"; shift 2;;
    --shim-dir) SHIMDIR="$(readlink -m "$2")"; shift 2;; *) echo "Неизвестный аргумент: $1" >&2; exit 2;; esac
done
plan() { PYTHONPATH="$REPO" python3 -c "import json,sys; from aios import secureboot as s; print(json.dumps($1))"; }
run_plan() { python3 -c 'import json,subprocess,sys
for c in json.loads(sys.stdin.read()): subprocess.run(c, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)'; }
PYTHONPATH="$REPO" python3 -c "from aios import secureboot as s; s.assert_keys_outside_repo(keys_dir='$KEYS', repo_root='$REPO')"
if [[ ! -f "$KEYS/DB.key" ]]; then
  plan "s.plan_create_keys(keys_dir='$KEYS', cn='AIOS Secure Boot (aios-boot)')" | run_plan
  chmod 600 "$KEYS/DB.key"
  PYTHONPATH="$REPO" python3 -c "from aios import secureboot as s; print(s.render_keys_readme(keys_dir='$KEYS'))" > "$KEYS/README.txt"
  echo "Созданы ключи в $KEYS (в git не класть)"
fi
plan "s.plan_sbsign(efi='$EFI', key='$KEYS/DB.key', cert='$KEYS/DB.crt', output='$OUT')" | run_plan
sbverify --cert "$KEYS/DB.crt" "$OUT"
if [[ -n "$SHIMDIR" ]]; then
  tmp=$(mktemp -d); (cd "$tmp" && apt-get download -q shim-signed shim-helpers-amd64-signed >/dev/null 2>&1 || true)
  for d in "$tmp"/*.deb; do dpkg-deb -x "$d" "$tmp/x"; done
  SHIM=$(find "$tmp/x" -name 'shimx64.efi.signed' | head -1); MM=$(find "$tmp/x" -name 'mmx64.efi.signed' | head -1)
  [[ -f "$SHIM" && -f "$MM" ]] || { echo "Не нашёл shimx64/mmx64 (apt-get download shim-signed)" >&2; exit 1; }
  mkdir -p "$SHIMDIR/EFI/BOOT"
  plan "s.plan_shim_files(staging_dir='$SHIMDIR', signed_efi='$OUT', shim='$SHIM')" | run_plan
  cp "$MM" "$SHIMDIR/EFI/BOOT/mmx64.efi"; cp "$KEYS/DB.cer" "$SHIMDIR/AIOS-DB.cer"
  ls -la "$SHIMDIR/EFI/BOOT"; rm -rf "$tmp"
fi
