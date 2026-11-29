#!/usr/bin/env python3
"""Процедурные обои ИИ-ОС «Aurora»: тёмный градиент, мягкое свечение, сеть узлов, тонкая сетка.

    gen-wallpaper.py OUT.jpg [--size 2560x1440] [--seed 7]
"""
import argparse
import math
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("--size", default="2560x1440")
ap.add_argument("--seed", type=int, default=7)
a = ap.parse_args()
W, H = map(int, a.size.split("x"))
rnd = random.Random(a.seed)
y, x = np.mgrid[0:H, 0:W].astype(np.float32)
u, v = x / W, y / H
# базовый вертикальный градиент: #070b17 -> #0d1430
top, bot = np.array([7, 11, 23], np.float32), np.array([13, 18, 44], np.float32)
img = top[None, None, :] * (1 - v[..., None]) + bot[None, None, :] * v[..., None]


def glow(cx, cy, rx, ry, color, k):
    d = ((u - cx) / rx) ** 2 + ((v - cy) / ry) ** 2
    return np.exp(-d)[..., None] * np.array(color, np.float32)[None, None, :] * k


# «северное сияние» справа-сверху, отражение снизу
img += glow(0.72, 0.30, 0.35, 0.22, (124, 58, 237), 0.55)   # фиолетовый
img += glow(0.86, 0.48, 0.25, 0.30, (34, 211, 238), 0.32)   # циан
img += glow(0.55, 0.62, 0.40, 0.18, (79, 70, 229), 0.30)    # индиго
img += glow(0.15, 1.05, 0.50, 0.25, (14, 165, 233), 0.12)
# лента сияния: синусоидальная дуга
band = np.exp(-((v - (0.42 + 0.10 * np.sin(u * 5.2 + 0.6) * (u + 0.2))) / 0.035) ** 2) * np.clip((u - 0.25) * 1.6, 0, 1)
img += band[..., None] * np.array([90, 120, 255], np.float32)[None, None, :] * 0.35
# виньетка
vig = 1 - 0.55 * (((u - 0.55) ** 2) / 0.45 + ((v - 0.45) ** 2) / 0.55)
img *= np.clip(vig, 0.35, 1)[..., None]
base = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")

# сеть узлов (нейросеть) справа: точки + линии к соседям, с размытием как свечение
layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
dr = ImageDraw.Draw(layer)
pts = []
for _ in range(110):
    px = rnd.uniform(0.42, 1.02) * W
    py = rnd.uniform(0.05, 0.95) * H
    pts.append((px, py))
for i, (px, py) in enumerate(pts):
    near = sorted(pts, key=lambda q: (q[0] - px) ** 2 + (q[1] - py) ** 2)[1:4]
    for qx, qy in near:
        dist = math.hypot(qx - px, qy - py)
        if dist < W * 0.11:
            alpha = int(70 * (1 - dist / (W * 0.11)))
            dr.line([(px, py), (qx, qy)], fill=(147, 197, 253, alpha), width=max(1, W // 1600))
for px, py in pts:
    r = rnd.choice([1.5, 2, 2.5, 3.5]) * W / 1920
    dr.ellipse([px - r, py - r, px + r, py + r], fill=(200, 220, 255, rnd.randint(90, 200)))
glowl = layer.filter(ImageFilter.GaussianBlur(W / 640))
base = Image.alpha_composite(base.convert("RGBA"), glowl)
base = Image.alpha_composite(base, layer)
# тонкая точечная сетка слева (под иконками — спокойный фон)
grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
gd = ImageDraw.Draw(grid)
step = W // 64
for gx in range(0, W, step):
    for gy in range(0, H, step):
        fade = max(0.0, 1 - gx / (W * 0.6))
        if fade > 0:
            gd.point((gx, gy), fill=(148, 163, 184, int(28 * fade)))
base = Image.alpha_composite(base, grid).convert("RGB")
# лёгкий шум против бандинга
noise = (np.random.default_rng(a.seed).normal(0, 2.2, (H, W, 1))).astype(np.float32)
arr = np.clip(np.asarray(base, np.float32) + noise, 0, 255).astype(np.uint8)
Image.fromarray(arr).save(a.out, quality=90, optimize=True, progressive=True)
print(a.out, W, H)
