"""
052: установка модели памяти e5-small — в установщике (копия с ISO) и в aiosd (докачка из сети
с продолжением по Range). Логика выбора и проверки — aios.embed_provision.
"""
from __future__ import annotations

import os
import shutil
import urllib.request

from aios import embed_provision as ep

# на Hugging Face файл называется в нижнем регистре; локально сохраняется как ep.EMBED_FILE
URLS = ["https://huggingface.co/TwinSunsLLC/multilingual-e5-small-gguf/resolve/main/multilingual-e5-small-q8_0.gguf"]


def iso_files(iso_root: str) -> dict[str, int]:
    p = os.path.join(iso_root, ep.ISO_PATH)
    return {ep.ISO_PATH: os.path.getsize(p)} if os.path.isfile(p) else {}


def install_from_iso(iso_root: str, models_dir: str, *, free_bytes: int | None = None,
                     progress=None, expected: str = ep.EMBED_SHA256) -> dict:
    """Скопировать e5 с ISO в models_dir/embed/; вернуть {"action", "reason", "path"?}."""
    dst_dir = os.path.join(models_dir, "embed")
    dst = os.path.join(dst_dir, ep.EMBED_FILE)
    if free_bytes is None:
        os.makedirs(models_dir, exist_ok=True)
        free_bytes = shutil.disk_usage(models_dir).free
    plan = ep.provision_plan(iso_files(iso_root), free_bytes=free_bytes, online=False,
                             existing_ok=os.path.isfile(dst) and ep.verify_file(dst, expected))
    if plan["action"] == "skip" and plan["reason"] == "уже установлена":
        return dict(plan, path=dst)
    if plan["action"] != "copy":
        return plan
    src = os.path.join(iso_root, ep.ISO_PATH)
    os.makedirs(dst_dir, exist_ok=True)
    total, done = os.path.getsize(src), 0
    with open(src, "rb") as fi, open(dst + ".part", "wb") as fo:
        while True:
            buf = fi.read(8 << 20)
            if not buf:
                break
            fo.write(buf)
            done += len(buf)
            if progress:
                progress(done, total)
    if not ep.verify_file(dst + ".part", expected):
        os.remove(dst + ".part")
        return {"action": "skip", "reason": "контрольная сумма не совпала"}
    os.replace(dst + ".part", dst)
    return dict(plan, path=dst)


def download(dst: str, *, urls=None, attempts: int = 3, progress=None,
             expected: str = ep.EMBED_SHA256, opener=urllib.request.urlopen) -> str:
    """Докачать e5 в dst (продолжение .part по Range, несколько зеркал/попыток, проверка sha256)."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp, last = dst + ".part", None
    for url, _n in ep.attempt_order(list(urls or URLS), attempts):
        try:
            have = os.path.getsize(tmp) if os.path.exists(tmp) else 0
            req = urllib.request.Request(url, headers=ep.resume_headers(have))
            with opener(req, timeout=60) as r:
                total = 0
                cr = r.headers.get("Content-Range") if getattr(r, "headers", None) else None
                if have and cr:
                    start, _end, total = ep.parse_content_range(cr)
                    mode = "ab" if start == have else "wb"
                    have = have if mode == "ab" else 0
                else:
                    mode, have = "wb", 0
                    total = int(r.headers.get("Content-Length") or 0) if getattr(r, "headers", None) else 0
                with open(tmp, mode) as f:
                    while True:
                        buf = r.read(1 << 20)
                        if not buf:
                            break
                        f.write(buf)
                        have += len(buf)
                        if progress:
                            progress(have, total)
            if ep.verify_file(tmp, expected):
                os.replace(tmp, dst)
                return dst
            os.remove(tmp)
            last = ValueError("контрольная сумма модели эмбеддингов не совпала")
        except Exception as exc:  # noqa: BLE001
            last = exc
    raise last or RuntimeError("не удалось скачать")
