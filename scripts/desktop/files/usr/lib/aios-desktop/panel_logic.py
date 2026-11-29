"""
Правая выдвижная панель ассистента ИИ-ОС: геометрия, анимация, состояния,
общая история чата. Только стандартная библиотека.
"""

PANEL_WIDTH = 400
MIN_WIDTH = 320
MAX_FRACTION = 0.4
ANIM_MS = 160
FPS = 60
HISTORY_LIMIT = 200
STATES = ("hidden", "opening", "shown", "closing")


class PanelError(Exception):
    pass


def panel_geometry(screen_w: int, screen_h: int, *, width: int = PANEL_WIDTH,
                   panel_h: int = 40, panel_pos: str = "bottom") -> dict:
    if screen_w <= 0 or screen_h <= 0:
        raise PanelError("screen_w and screen_h must be > 0")
    if panel_h < 0 or panel_h >= screen_h:
        raise PanelError("panel_h must be >= 0 and < screen_h")
    if panel_pos not in ("bottom", "top"):
        raise PanelError("panel_pos must be 'bottom' or 'top'")

    max_w = int(screen_w * MAX_FRACTION)
    if max_w < MIN_WIDTH:
        w = screen_w
    else:
        w = min(max(width, MIN_WIDTH), max_w)

    h = screen_h - panel_h
    x = screen_w - w
    y = panel_h if panel_pos == "top" else 0

    return {
        "x": x,
        "y": y,
        "w": w,
        "h": h,
        "anchor": ["top", "right", "bottom"],
        "layer": "overlay",
        "exclusive_zone": 0,
        "keyboard": "on_demand",
    }


def slide_frames(width: int, *, duration_ms: int = ANIM_MS, fps: int = FPS,
                 opening: bool = True, reduce_motion: bool = False) -> list[int]:
    if width <= 0:
        raise PanelError("width must be > 0")
    if duration_ms < 0:
        raise PanelError("duration_ms must be >= 0")
    if fps <= 0:
        raise PanelError("fps must be > 0")

    if reduce_motion or duration_ms == 0:
        return [0] if opening else [width]

    n = max(1, round(duration_ms * fps / 1000))
    opening_offsets = []
    for i in range(1, n + 1):
        t = i / n
        opening_offsets.append(round(width * (1 - t) ** 3))

    if opening:
        return opening_offsets
    else:
        return [width - x for x in opening_offsets]


class PanelState:
    def __init__(self):
        self.state: str = "hidden"
        self.pinned: bool = False

    def toggle(self) -> str:
        if self.state == "hidden":
            self.state = "opening"
        elif self.state == "opening":
            self.state = "closing"
        elif self.state == "shown":
            self.state = "closing"
        elif self.state == "closing":
            self.state = "opening"
        return self.state

    def finish(self) -> str:
        if self.state == "opening":
            self.state = "shown"
        elif self.state == "closing":
            self.state = "hidden"
        return self.state

    def escape(self) -> str:
        if self.state in ("shown", "opening"):
            self.state = "closing"
        return self.state

    def focus_lost(self) -> str:
        if self.state == "shown" and not self.pinned:
            self.state = "closing"
        return self.state

    def pin(self, on: bool) -> None:
        self.pinned = on


_MODIFIER_ALIASES = {
    "meta": "super",
    "win": "super",
    "logo": "super",
    "mod4": "super",
    "ctrl": "ctrl",
    "control": "ctrl",
    "option": "alt",
}

_MODIFIER_ALIASES["esc"] = "escape"

_MODIFIERS = {"super", "ctrl", "alt", "shift"}


def _normalize_key(key: str) -> str:
    k = key.strip().lower()
    if k in _MODIFIER_ALIASES:
        return _MODIFIER_ALIASES[k]
    return k


def parse_hotkey(spec: str) -> frozenset:
    if not spec or not spec.strip():
        raise PanelError("empty hotkey spec")

    parts = spec.split("+")

    normalized = []
    for p in parts:
        k = _normalize_key(p)
        if not k:
            raise PanelError("empty element in hotkey")
        normalized.append(k)

    non_modifiers = [k for k in normalized if k not in _MODIFIERS]
    if len(non_modifiers) != 1:
        raise PanelError("exactly one non-modifier key required")

    return frozenset(normalized)


def hotkey_matches(spec: str, pressed: list[str]) -> bool:
    expected = parse_hotkey(spec)
    actual = set()
    for key in pressed:
        actual.add(_normalize_key(key))
    return actual == expected


def merge_history(local: list[dict], incoming: list[dict],
                  limit: int = HISTORY_LIMIT) -> list[dict]:
    if limit < 1:
        raise PanelError("limit must be >= 1")

    by_n = {}
    for entry in local:
        n = entry.get("n")
        if not isinstance(n, int) or isinstance(n, bool):
            continue
        by_n[n] = entry

    for entry in incoming:
        n = entry.get("n")
        if not isinstance(n, int) or isinstance(n, bool):
            continue
        by_n[n] = entry

    sorted_entries = sorted(by_n.values(), key=lambda e: e["n"])
    if len(sorted_entries) > limit:
        sorted_entries = sorted_entries[-limit:]

    return sorted_entries
