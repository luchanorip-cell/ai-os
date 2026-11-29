"""
gui_screenshot картинкой для модели: размер PNG, масштаб, data URL,
сообщение с изображением, оценка токенов. Только стандартная библиотека.
"""

import base64
import math
import re
import struct

PNG_SIG = b"\x89PNG\r\n\x1a\n"
MAX_SIDE = 1280
MAX_BYTES = 4 * 1024 * 1024
VISION_PATTERNS = [
    r"gpt-4o", r"gpt-4\.1", r"gpt-5", r"gpt-6",
    r"claude-(3|4|opus|sonnet|haiku|fable)",
    r"gemini", r"qwen.*vl", r"llava", r"pixtral", r"vision",
]


class VisionError(Exception):
    pass


def png_dimensions(data: bytes) -> tuple[int, int]:
    if len(data) < 24:
        raise VisionError("data too short")
    if data[:8] != PNG_SIG:
        raise VisionError("not PNG")
    # Check IHDR chunk
    length = struct.unpack(">I", data[8:12])[0]
    chunk_type = data[12:16]
    if chunk_type != b"IHDR" or length != 13:
        raise VisionError("missing or invalid IHDR")
    w = struct.unpack(">I", data[16:20])[0]
    h = struct.unpack(">I", data[20:24])[0]
    if w == 0 or h == 0:
        raise VisionError("zero dimension")
    return (w, h)


def fit_size(w: int, h: int, max_side: int = MAX_SIDE) -> tuple[int, int]:
    if w <= 0 or h <= 0:
        raise VisionError("dimensions must be positive")
    big = max(w, h)
    if big <= max_side:
        return (w, h)
    small = min(w, h)
    if w >= h:
        new_w = max_side
        new_h = max(1, round(small * max_side / big))
    else:
        new_h = max_side
        new_w = max(1, round(small * max_side / big))
    return (new_w, new_h)


def grim_argv(out_path: str, *, region: tuple[int, int, int, int] | None = None,
              scale: float | None = None) -> list[str]:
    if not out_path.startswith("/"):
        raise VisionError("out_path must be absolute")
    if not out_path.endswith(".png"):
        raise VisionError("out_path must end with .png")

    argv = ["grim"]

    if scale is not None:
        if scale <= 0 or scale > 1:
            raise VisionError("scale must be 0 < scale <= 1")
        argv.extend(["-s", str(scale)])

    if region is not None:
        x, y, rw, rh = region
        if x < 0 or y < 0:
            raise VisionError("region x/y must be >= 0")
        if rw <= 0 or rh <= 0:
            raise VisionError("region w/h must be > 0")
        argv.extend(["-g", f"{x},{y} {rw}x{rh}"])

    argv.append(out_path)
    return argv


def data_url(data: bytes, mime: str = "image/png") -> str:
    if not data:
        raise VisionError("empty data")
    if len(data) > MAX_BYTES:
        raise VisionError("data too large")
    b64 = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{b64}"


def image_message(text: str, data: bytes, *, detail: str = "auto") -> dict:
    if detail not in ("low", "high", "auto"):
        raise VisionError(f"invalid detail: {detail}")

    content = []
    if text:
        content.append({"type": "text", "text": text})
    content.append({
        "type": "image_url",
        "image_url": {"url": data_url(data), "detail": detail},
    })

    return {"role": "user", "content": content}


def model_supports_vision(model: str, overrides: dict[str, bool] | None = None) -> bool:
    if overrides and model in overrides:
        return overrides[model]

    # Strip provider prefix (part after last /)
    name = model.rsplit("/", 1)[-1] if "/" in model else model

    for pattern in VISION_PATTERNS:
        if re.search(pattern, name, re.IGNORECASE):
            return True
    return False


def estimate_image_tokens(w: int, h: int, detail: str = "auto") -> int:
    if detail == "low":
        return 85

    # high or auto: fit into 2048x2048
    if w > 2048 or h > 2048:
        big = max(w, h)
        small = min(w, h)
        if w >= h:
            w = 2048
            h = int(small * 2048 / big)
        else:
            h = 2048
            w = int(small * 2048 / big)

    # Scale down so smallest side <= 768
    if min(w, h) > 768:
        big = max(w, h)
        small = min(w, h)
        if w >= h:
            h = 768
            w = int(big * 768 / small)
        else:
            w = 768
            h = int(big * 768 / small)

    tiles_w = math.ceil(w / 512)
    tiles_h = math.ceil(h / 512)
    return 85 + 170 * tiles_w * tiles_h


def tool_result(path: str, data: bytes, model: str, *, overrides: dict | None = None) -> dict:
    w, h = png_dimensions(data)

    if model_supports_vision(model, overrides):
        tokens = estimate_image_tokens(w, h, "auto")
        text = f"Снимок экрана {w}×{h} сохранён в {path}; изображение приложено (~{tokens} токенов)."
        image = image_message("Снимок экрана", data)
    else:
        text = f"Снимок экрана {w}×{h} сохранён в {path}; модель {model} не принимает изображения — используй gui_windows и описания."
        image = None

    return {"text": text, "image": image}
