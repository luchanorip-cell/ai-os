"""
Тема иконок ИИ-ОС: генерация index.theme, покрытие обязательных иконок,
проверка безопасности SVG и перекраска. Только стандартная библиотека.
"""

import re
import xml.etree.ElementTree as ET

CATEGORIES = ["apps", "places", "actions", "status"]
CONTEXTS = {
    "apps": "Applications",
    "places": "Places",
    "actions": "Actions",
    "status": "Status",
}
REQUIRED_ICONS = {
    "apps": [
        "aios-chat", "system-file-manager", "utilities-terminal",
        "accessories-text-editor", "preferences-system", "web-browser",
        "accessories-calculator",
    ],
    "places": [
        "user-home", "folder", "user-trash", "computer", "network-workgroup",
    ],
    "actions": [
        "system-shutdown", "system-reboot", "system-lock-screen",
        "system-log-out", "document-save", "edit-copy", "edit-paste",
        "go-next", "go-previous",
    ],
    "status": [
        "network-wireless", "audio-volume-high", "audio-volume-muted",
        "battery-full", "dialog-information", "dialog-warning", "dialog-error",
    ],
}


class IconError(Exception):
    pass


def index_theme(name: str, comment: str, *, sizes=(16, 24, 32, 48, "scalable"),
                inherits: str = "breeze") -> str:
    if not name:
        raise IconError("name must be non-empty")

    # Validate sizes
    seen = set()
    dirs = []
    for s in sizes:
        if s == "scalable":
            dirname = "scalable"
        elif isinstance(s, int):
            if s < 8 or s > 512:
                raise IconError(f"size {s} out of range 8..512")
            dirname = f"{s}x{s}"
        else:
            raise IconError(f"unknown size: {s!r}")
        if dirname in seen:
            raise IconError(f"duplicate size: {s}")
        seen.add(dirname)
        for cat in CATEGORIES:
            dirs.append(f"{dirname}/{cat}")

    lines = [
        "[Icon Theme]",
        f"Name={name}",
        f"Comment={comment}",
        f"Inherits={inherits}",
        f"Directories={','.join(dirs)}",
    ]

    for d in dirs:
        lines.append("")
        lines.append(f"[{d}]")
        parts = d.split("/")
        dir_size = parts[0]
        cat = parts[1]
        if dir_size == "scalable":
            lines.append("Size=48")
            lines.append("MinSize=8")
            lines.append("MaxSize=512")
            lines.append(f"Context={CONTEXTS[cat]}")
            lines.append("Type=Scalable")
        else:
            n = int(dir_size.split("x")[0])
            lines.append(f"Size={n}")
            lines.append(f"Context={CONTEXTS[cat]}")
            lines.append("Type=Fixed")

    return "\n".join(lines) + "\n"


def coverage(files: list[str]) -> dict:
    # Normalize file paths and collect present icons per category
    present_per_cat = {cat: set() for cat in CATEGORIES}

    for f in files:
        path = f.lstrip("./")
        parts = path.split("/")
        if len(parts) < 3:
            continue
        # e.g. 48x48/apps/aios-chat.png or scalable/status/battery-full.svg
        # or scalable/apps/aios-chat.svg
        size_dir = parts[-3]
        cat = parts[-2]
        basename = parts[-1]

        if cat not in CATEGORIES:
            continue

        # Check extension
        name_part = ""
        if basename.endswith(".svg"):
            name_part = basename[:-4]
        elif basename.endswith(".png"):
            name_part = basename[:-4]
        else:
            continue

        if name_part:
            present_per_cat[cat].add(name_part)

    total = sum(len(ns) for ns in REQUIRED_ICONS.values())
    present_count = 0
    missing = {}

    for cat in CATEGORIES:
        required = REQUIRED_ICONS[cat]
        cat_missing = [n for n in required if n not in present_per_cat[cat]]
        present_count += len(required) - len(cat_missing)
        if cat_missing:
            missing[cat] = cat_missing

    percent = round(present_count / total * 100, 1) if total > 0 else 0.0

    return {
        "missing": missing,
        "present": present_count,
        "total": total,
        "percent": percent,
    }


def validate_svg(text: str) -> list[str]:
    errors = set()

    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return ["parse"]

    # Check root tag
    tag = root.tag
    svg_ns = "{http://www.w3.org/2000/svg}"
    if tag != "svg" and tag != f"{svg_ns}svg":
        return ["root"]

    # Check viewBox
    vb = root.get("viewBox")
    has_viewbox = False
    is_square = True
    if vb is None:
        errors.add("viewbox")
    else:
        parts = vb.split()
        if len(parts) != 4:
            errors.add("viewbox")
        else:
            try:
                nums = [float(p) for p in parts]
                has_viewbox = True
                if nums[2] != nums[3]:
                    is_square = False
            except ValueError:
                errors.add("viewbox")

    if has_viewbox and not is_square:
        errors.add("square")

    # Walk all elements
    for elem in root.iter():
        etag = elem.tag
        local_tag = etag.split("}")[-1] if "}" in etag else etag

        if local_tag == "script":
            errors.add("script")
        if local_tag == "image":
            errors.add("image")
        if local_tag == "foreignObject":
            errors.add("foreign")

        # Check event handlers
        for attr_name in elem.attrib:
            local_attr = attr_name.split("}")[-1] if "}" in attr_name else attr_name
            if local_attr.lower().startswith("on"):
                errors.add("event")

        # Check external references in href/xlink:href
        for attr_name, attr_val in elem.attrib.items():
            local_attr = attr_name.split("}")[-1] if "}" in attr_name else attr_name
            if local_attr == "href":
                if not attr_val.startswith("#"):
                    errors.add("external")

        # Check style, fill, stroke for url() not pointing to #...
        for attr_name in ("style", "fill", "stroke"):
            val = elem.get(attr_name, "")
            # Find url(...) references
            for m in re.finditer(r'url\(([^)]*)\)', val):
                ref = m.group(1).strip().strip("'\"")
                if not ref.startswith("#"):
                    errors.add("external")

    return sorted(errors)


def _normalize_color(c: str) -> str:
    """Normalize #rgb or #rrggbb to lowercase #rrggbb."""
    c = c.strip().lower()
    if re.match(r'^#[0-9a-f]{3}$', c):
        return f"#{c[1]*2}{c[2]*2}{c[3]*2}"
    if re.match(r'^#[0-9a-f]{6}$', c):
        return c
    raise IconError(f"invalid color: {c}")


def recolor_svg(text: str, mapping: dict[str, str]) -> str:
    # Validate and normalize mapping
    norm_map = {}
    for k, v in mapping.items():
        nk = _normalize_color(k)
        nv = _normalize_color(v)
        norm_map[nk] = nv

    # Find all #rgb or #rrggbb occurrences, replace if in mapping
    # But not after url( or href="
    def replacer(m):
        color_raw = m.group(0)
        # Check what's before
        start = m.start()
        prefix = text[:start]
        # Check if after url( or href="
        if prefix.endswith("url(") or prefix.endswith('href="'):
            return color_raw
        try:
            norm = _normalize_color(color_raw)
        except IconError:
            return color_raw
        if norm in norm_map:
            return norm_map[norm]
        return color_raw

    # Match #rgb or #rrggbb not followed by another hex digit
    result = re.sub(r'#[0-9a-fA-F]{3}(?![0-9a-fA-F])|#[0-9a-fA-F]{6}(?![0-9a-fA-F])', replacer, text)
    return result
