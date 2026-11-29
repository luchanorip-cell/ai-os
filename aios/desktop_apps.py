"""Чистая логика проводника, рабочего стола и терминала: только данные и планы."""

import posixpath
import re
from datetime import datetime
from urllib.parse import quote

PROTECTED_EXACT = frozenset({"/", "/home", "/tmp", "/etc", "/var", "/models", "/aios", "/media", "/mnt",
                             "/opt", "/srv", "/root", "/.snapshots"})
PROTECTED_TREES = ("/boot", "/proc", "/sys", "/dev", "/run", "/usr", "/bin", "/sbin", "/lib", "/lib64")
SYSTEM_TREES = ("/etc", "/var", "/opt", "/srv", "/aios", "/models", "/.snapshots", "/root")
USER_TREES = ("/home", "/tmp", "/media", "/mnt")
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
_TRASH_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}")
_NUMBER_PART = re.compile(r"([0-9]+)")
_MIME_TYPES = {
    "txt": "text/plain", "md": "text/markdown", "json": "application/json",
    "py": "text/x-python", "sh": "application/x-shellscript",
    "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif",
    "webp": "image/webp", "svg": "image/svg+xml", "pdf": "application/pdf", "mp3": "audio/mpeg",
    "mp4": "video/mp4", "zip": "application/zip", "gz": "application/gzip", "tar": "application/x-tar",
    "gguf": "application/x-gguf", "exe": "application/vnd.microsoft.portable-executable", "msi": "application/x-msi",
}
_WINDOWS_MIME = frozenset({_MIME_TYPES["exe"], _MIME_TYPES["msi"]})


class DesktopError(Exception):
    """Некорректные данные или параметры настольного приложения."""


def _natural_name(name: str) -> tuple:
    parts = _NUMBER_PART.split(name.casefold())
    return tuple(int(part) if i % 2 else part for i, part in enumerate(parts)), name


def _extension(name: str) -> str:
    return posixpath.splitext(posixpath.basename(name))[1][1:].lower()


def sort_entries(entries: list[dict], *, key: str = "name", reverse: bool = False,
                 dirs_first: bool = True, show_hidden: bool = False) -> list[dict]:
    if key not in ("name", "size", "mtime", "type"):
        raise DesktopError("Неизвестный ключ сортировки.")

    def rank(entry: dict) -> tuple:
        name_key = _natural_name(entry["name"])
        if key == "name":
            return name_key
        if key == "type":
            return _extension(entry["name"]), name_key
        if key == "size" and entry["is_dir"]:
            return 0, name_key
        return entry[key], name_key

    visible = [entry for entry in entries if show_hidden or not entry["name"].startswith(".")]
    ordered = sorted(visible, key=rank, reverse=reverse)
    if dirs_first:
        # Стабильная сортировка меняет только порядок групп, не разворачивая их.
        ordered.sort(key=lambda entry: not entry["is_dir"])
    return ordered


def human_size(n: int) -> str:
    if type(n) is not int or n < 0:
        raise DesktopError("Размер должен быть неотрицательным целым числом байт.")
    if n < 1024:
        return f"{n} Б"
    scale = 1024
    units = ("КиБ", "МиБ", "ГиБ", "ТиБ")
    for unit in units:
        if n < scale * 1024 or unit == units[-1]:
            return f"{n / scale:.1f} {unit}"
        scale *= 1024


def normalize_path(path: str) -> str:
    if not isinstance(path, str) or not path.startswith("/") or "\x00" in path:
        raise DesktopError("Нужен абсолютный путь без нулевых символов.")
    return posixpath.normpath("/" + path.lstrip("/"))


def breadcrumbs(path: str) -> list[dict]:
    path = normalize_path(path)
    crumbs = [dict(name="/", path="/")]
    if path != "/":
        current = ""
        for name in path[1:].split("/"):
            current += "/" + name
            crumbs.append(dict(name=name, path=current))
    return crumbs


def _is_in(path: str, trees: tuple[str, ...]) -> bool:
    return any(path == tree or path.startswith(tree + "/") for tree in trees)


def _is_home(path: str) -> bool:
    return path.startswith("/home/") and path.count("/") == 2


def classify_path(path: str, *, home: str | None = None) -> str:
    path = normalize_path(path)
    if home is not None:
        home = normalize_path(home)
    if path in PROTECTED_EXACT or _is_in(path, PROTECTED_TREES) or path == home or _is_home(path):
        return "protected"
    if _is_in(path, SYSTEM_TREES):
        return "system"
    return "user" if _is_in(path, USER_TREES) else "system"


def trash_name(name: str, existing: set[str] | list[str]) -> str:
    if not isinstance(name, str) or not name or name in (".", "..") or "/" in name or "\x00" in name:
        raise DesktopError("Нужно имя файла корзины, а не путь.")
    taken = set(existing)
    if name not in taken:
        return name
    index = 2
    while f"{name}.{index}" in taken:
        index += 1
    return f"{name}.{index}"


def trash_info(original_path: str, deletion_date: str) -> str:
    path = normalize_path(original_path)
    try:
        if not isinstance(deletion_date, str) or not _TRASH_DATE.fullmatch(deletion_date):
            raise ValueError
        datetime.fromisoformat(deletion_date)
    except ValueError:
        raise DesktopError("Нужны дата и время удаления в формате ГГГГ-ММ-ДДTчч:мм:сс.") from None
    return f"[Trash Info]\nPath={quote(path, safe='/')}\nDeletionDate={deletion_date}\n"


def plan_delete(path: str, *, home: str, existing_trash_names: list[str], now_iso: str) -> dict:
    path, home = normalize_path(path), normalize_path(home)
    if not _is_home(home):
        raise DesktopError("Укажите домашний каталог вида /home/<имя>.")
    ownership = classify_path(path, home=home)
    if ownership == "protected":
        return dict(action="refuse", reason="Этот путь защищён от удаления.")
    if ownership == "system":
        return dict(action="confirm-snapshot", snapshot_first=True,
                    reason="Для удаления системного пути нужны подтверждение и снапшот.",
                    argv=["rm", "-r", "--", path])
    trash = f"{home}/.local/share/Trash"
    files, info = f"{trash}/files", f"{trash}/info"
    name = trash_name(posixpath.basename(path), existing_trash_names)
    return dict(action="trash", mkdirs=[files, info], move=[path, f"{files}/{name}"],
                info_path=f"{info}/{name}.trashinfo", info_content=trash_info(path, now_iso))


def place_icons(names: list[str], *, width: int, height: int, existing: dict | None = None,
                cell: tuple[int, int] = (96, 104), margin: int = 16) -> dict:
    if (not isinstance(cell, (tuple, list)) or len(cell) != 2
            or any(type(value) is not int for value in (width, height, margin, *cell))
            or margin < 0 or min(cell) < 1):
        raise DesktopError("Недопустимые размеры сетки значков.")
    cell_w, cell_h = cell
    cols, rows = (width - 2 * margin) // cell_w, (height - 2 * margin) // cell_h
    if cols < 1 or rows < 1 or len(names) > cols * rows:
        raise DesktopError("Не хватает места в сетке значков.")
    if any(not isinstance(name, str) for name in names) or len(set(names)) != len(names):
        raise DesktopError("Имена значков должны быть строками и не повторяться.")
    saved = existing if existing is not None else {}
    placements, occupied = {}, set()
    for name in names:
        if name not in saved:
            continue
        position = saved[name]
        if (not isinstance(position, (tuple, list)) or len(position) != 2
                or any(type(value) is not int for value in position)):
            raise DesktopError("Позиция значка должна быть парой целых чисел.")
        col, row = position
        if not (0 <= col < cols and 0 <= row < rows) or (col, row) in occupied:
            raise DesktopError("Сохранённая позиция вне сетки или уже занята.")
        placements[name] = col, row
        occupied.add((col, row))
    free = ((col, row) for col in range(cols) for row in range(rows) if (col, row) not in occupied)
    result = {}
    for name in names:
        col, row = placements[name] if name in placements else next(free)
        result[name] = dict(col=col, row=row, x=margin + col * cell_w, y=margin + row * cell_h)
    return result


def _foot_color(color: str) -> str:
    if not isinstance(color, str) or not _COLOR.fullmatch(color):
        raise DesktopError("Цвет терминала должен иметь формат #rrggbb.")
    return color[1:].lower()


def render_foot_ini(*, theme: dict, font: str = "JetBrains Mono", size: int = 11) -> str:
    if type(size) is not int or not 6 <= size <= 32:
        raise DesktopError("Размер шрифта терминала должен быть от 6 до 32.")
    if not isinstance(font, str) or not font.strip() or any(char in font for char in "\x00\r\n="):
        raise DesktopError("Имя шрифта не должно содержать переводов строки и знака равенства.")
    ansi = theme.get("ansi") if isinstance(theme, dict) else None
    if not isinstance(ansi, list) or len(ansi) != 16:
        raise DesktopError("Для терминала нужны 16 цветов ANSI.")
    bg, fg = _foot_color(theme.get("background")), _foot_color(theme.get("foreground"))
    lines = ["[main]", f"font={font}:size={size}", "pad=12x12", "", "[colors]",
             f"background={bg}", f"foreground={fg}"]
    lines.extend(f"{'regular' if i < 8 else 'bright'}{i % 8}={_foot_color(color)}"
                 for i, color in enumerate(ansi))
    return "\n".join([*lines, ""])


def terminal_argv(*, cwd: str | None = None, command: list[str] | None = None) -> list[str]:
    argv = ["foot"]
    if cwd is not None:
        argv.extend(["--working-directory", normalize_path(cwd)])
    if command is not None:
        if (not isinstance(command, list) or not command or not command[0]
                or any(not isinstance(arg, str) or "\x00" in arg for arg in command)):
            raise DesktopError("Нужен непустой список аргументов запуска без нулевых символов.")
        argv.extend(["--", *command])
    return argv


def guess_mime(filename: str) -> str:
    return _MIME_TYPES.get(_extension(filename), "application/octet-stream")


def pick_opener(filename: str, associations: dict[str, str]) -> str:
    mime = guess_mime(filename)
    return associations.get(mime, "aios-wine" if mime in _WINDOWS_MIME else "ask")
