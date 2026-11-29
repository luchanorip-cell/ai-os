#!/usr/bin/env python3
"""Тема иконок AIOS: папки и места Papirus в фирменном индиго, остальное — наследуется от Papirus-Dark.

  make-icon-theme.py SYSROOT [OUT] OUT по умолчанию SYSROOT/usr/share/icons/AIOS

Берёт SVG из Papirus/48x48/places (синий вариант), перекрашивает recolor_svg, проверяет validate_svg,
пишет в OUT/scalable/places и index.theme (Inherits=Papirus-Dark,hicolor). Ничего вне OUT не меняет.
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import icon_theme as IT  # noqa: E402

# Papirus blue → индиго ИИ-ОС (accent #6366f1 из aioskit)
COLORS = {"#5294e2": "#6366f1", "#4877b1": "#4f46e5", "#1d344f": "#1e1b4b"}
NAME = "AIOS"


def with_viewbox(text: str) -> str:
    """Papirus пишет width/height без viewBox — добавляем, иначе иконка не масштабируется и не проходит проверку."""
    m = re.match(r'(\s*<svg\b[^>]*?)(\s*/?>)', text)
    if not m or "viewBox" in m.group(1):
        return text
    w = re.search(r'\bwidth="([0-9.]+)"', m.group(1))
    h = re.search(r'\bheight="([0-9.]+)"', m.group(1))
    if not (w and h):
        return text
    return m.group(1) + f' viewBox="0 0 {w.group(1)} {h.group(1)}"' + m.group(2) + text[m.end():]


def build(sysroot: str, out: str) -> dict:
    src = os.path.join(sysroot, "usr/share/icons/Papirus/48x48/places")
    dst = os.path.join(out, "scalable/places")
    os.makedirs(dst, exist_ok=True)
    stats = {"written": 0, "skipped": 0, "rejected": 0}
    for name in sorted(os.listdir(src)):
        if not name.endswith(".svg"):
            continue
        real = os.path.realpath(os.path.join(src, name))
        if not real.startswith(os.path.realpath(src)):
            stats["skipped"] += 1
            continue
        text = open(real, encoding="utf-8").read()
        if "#5294e2" not in text.lower():
            stats["skipped"] += 1
            continue
        new = IT.recolor_svg(with_viewbox(text), COLORS)
        if IT.validate_svg(new):
            stats["rejected"] += 1
            continue
        with open(os.path.join(dst, name), "w", encoding="utf-8") as f:
            f.write(new)
        stats["written"] += 1
    with open(os.path.join(out, "index.theme"), "w", encoding="utf-8") as f:
        f.write(IT.index_theme(NAME, "ИИ-ОС: Papirus-Dark с фирменными папками", sizes=("scalable",),
                               inherits="Papirus-Dark,hicolor"))
    return stats


if __name__ == "__main__":
    root = sys.argv[1]
    print(build(root, sys.argv[2] if len(sys.argv) > 2 else os.path.join(root, "usr/share/icons/AIOS")))
