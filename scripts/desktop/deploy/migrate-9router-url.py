#!/usr/bin/env python3
"""Переход установленной системы со сборки до 0.4.0: у профиля 9router больше нет адреса по умолчанию.

Если сейчас выбран 9router (engine.openai.profile) и адрес в engine.providers.9router.base_url не задан,
переносит текущий engine.openai.base_url туда, чтобы повторный выбор профиля в «Настройки → Модель» работал.
Адрес берётся только из конфига этой машины.
"""
import os
import sys

import yaml

path = sys.argv[1] if len(sys.argv) > 1 else "/aios/etc/aios.yaml"
cfg = yaml.safe_load(open(path)) or {}
eng = cfg.get("engine") or {}
cur = eng.get("openai") or {}
prov = (eng.get("providers") or {}).get("9router") or {}
if cur.get("profile") == "9router" and cur.get("base_url") and not prov.get("base_url"):
    eng.setdefault("providers", {}).setdefault("9router", {})["base_url"] = cur["base_url"]
    cfg["engine"] = eng
    st = os.stat(path)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
    os.chmod(tmp, st.st_mode & 0o7777)  # права и владелец как у прежнего конфига
    if os.geteuid() == 0:
        os.chown(tmp, st.st_uid, st.st_gid)
    os.replace(tmp, path)
    print("конфиг: engine.providers.9router.base_url задан из engine.openai")
else:
    print("конфиг: перенос адреса 9router не нужен")
