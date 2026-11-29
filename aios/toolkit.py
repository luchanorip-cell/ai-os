"""Реестр, валидация и гейты инструментов ИИ-ОС. Обработчики передаёт вызывающий код."""

from __future__ import annotations

import json
import math
import posixpath
import re
from copy import deepcopy

RISKS = ("safe", "moderate", "dangerous")
CATEGORIES = ("files", "process", "service", "network", "packages", "gui", "logs", "snapshots", "settings", "hardware", "system", "memory")
SYSTEM_PATH_PREFIXES = ("/etc", "/boot", "/usr", "/bin", "/sbin", "/lib", "/lib64", "/aios", "/var")
DENY_WRITE_PREFIXES = ("/proc", "/sys", "/dev", "/boot/efi")
SECRET_KEY_PARTS = ("token", "password", "passwd", "secret", "api_key", "apikey", "private_key")
_TYPES = ("string", "integer", "number", "boolean", "array", "object")
_TOOL_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
_COMMON = frozenset({"type", "description", "enum", "default"})
_CONSTRAINTS = {
    "string": {"minLength", "maxLength", "pattern"},
    "integer": {"minimum", "maximum"}, "number": {"minimum", "maximum"},
    "array": {"minItems", "maxItems", "items"},
    "object": {"properties", "required", "additionalProperties"},
}
_RISK_LABELS = dict(zip(RISKS, ("безопасное", "умеренное", "опасное")))


class ToolkitError(Exception):
    """Некорректная спецификация или запрос к реестру."""


def _is_number(value: object) -> bool:
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _is_type(value: object, kind: str) -> bool:
    if kind == "number":
        return _is_number(value)
    return type(value) is {"string": str, "integer": int, "boolean": bool, "array": list, "object": dict}[kind]


def _json_equal(left: object, right: object) -> bool:
    # bool и числа в JSON не взаимозаменяемы, в том числе внутри enum-объектов.
    if type(left) is not type(right):
        return _is_number(left) and _is_number(right) and left == right
    if isinstance(left, list):
        return len(left) == len(right) and all(_json_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_json_equal(left[key], right[key]) for key in left)
    return left == right


def _check_args(schema: dict, value: object, path: str, errors: list[str]) -> None:
    kind = schema["type"]
    if not _is_type(value, kind):
        errors.append(f"{path}: ожидается значение типа {kind}.")
        return
    if "enum" in schema and not any(_json_equal(value, allowed) for allowed in schema["enum"]):
        errors.append(f"{path}: значение отсутствует в списке допустимых.")
    if kind in ("integer", "number"):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: число меньше минимума.")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: число больше максимума.")
    elif kind == "string":
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{path}: строка короче минимума.")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path}: строка длиннее максимума.")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{path}: строка не соответствует шаблону.")
    elif kind == "array":
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: слишком мало элементов массива.")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: слишком много элементов массива.")
        for i, item in enumerate(value):
            _check_args(schema["items"], item, f"{path}[{i}]", errors)
    elif kind == "object":
        props = schema["properties"]
        errors.extend(f"{path}.{key}: обязательное поле отсутствует."
                      for key in schema.get("required", []) if key not in value)
        # Не повторять непроверенные имена входных полей и сами значения в ошибках.
        if value.keys() - props.keys():
            errors.append(f"{path}: переданы неизвестные поля.")
        for key, prop in props.items():
            if key in value:
                _check_args(prop, value[key], f"{path}.{key}", errors)


def validate_args(schema: dict, args: object) -> list[str]:
    errors: list[str] = []
    _check_args(schema, args, "parameters", errors)
    return errors


def _check_range(schema: dict, path: str, low: str, high: str, predicate, errors: list[str]) -> None:
    present = [key for key in (low, high) if key in schema]
    wrong = [key for key in present if not predicate(schema[key])]
    errors.extend(f"{path}.{key}: недопустимая граница." for key in wrong)
    if not wrong and len(present) == 2 and schema[low] > schema[high]:
        errors.append(f"{path}: ограничение {low} больше {high}.")


def _check_schema(schema: dict, path: str, errors: list[str], *, describe: bool, depth: int) -> None:
    first_error = len(errors)
    if depth > 64:
        errors.append(f"{path}: схема слишком глубоко вложена или содержит цикл.")
        return
    if not isinstance(schema, dict):
        errors.append(f"{path}: схема должна быть словарём.")
        return
    kind = schema.get("type")
    if kind not in _TYPES or (depth == 0 and kind != "object"):
        errors.append(f"{path}: недопустимый тип схемы.")
        return
    if schema.keys() - (_COMMON | _CONSTRAINTS.get(kind, set())):
        errors.append(f"{path}: недопустимые ключи схемы для типа {kind}.")
    if describe or "description" in schema:
        description = schema.get("description")
        if not isinstance(description, str) or not description.strip():
            errors.append(f"{path}.description: нужно непустое описание.")
    if "enum" in schema:
        choices = schema["enum"]
        if not isinstance(choices, list) or not choices:
            errors.append(f"{path}.enum: нужен непустой список.")
        else:
            try:
                json.dumps(choices, allow_nan=False)
            except (TypeError, ValueError, RecursionError):
                errors.append(f"{path}.enum: нужны значения, совместимые с JSON.")

    nonnegative_int = lambda v: type(v) is int and v >= 0
    if kind in ("integer", "number"):
        _check_range(schema, path, "minimum", "maximum", _is_number, errors)
    elif kind == "string":
        _check_range(schema, path, "minLength", "maxLength", nonnegative_int, errors)
        if "pattern" in schema:
            try:
                if not isinstance(schema["pattern"], str):
                    raise TypeError
                re.compile(schema["pattern"])
            except (re.error, TypeError, RecursionError, OverflowError):
                errors.append(f"{path}.pattern: некорректное регулярное выражение.")
    elif kind == "array":
        _check_range(schema, path, "minItems", "maxItems", nonnegative_int, errors)
        _check_schema(schema.get("items"), f"{path}.items", errors, describe=False, depth=depth + 1)
    elif kind == "object":
        if schema.get("additionalProperties") is not False:
            errors.append(f"{path}.additionalProperties: дополнительные поля должны быть запрещены.")
        props, required = schema.get("properties"), schema.get("required", [])
        if not isinstance(props, dict):
            errors.append(f"{path}.properties: нужен словарь свойств.")
        else:
            if not isinstance(required, list) or any(not isinstance(k, str) or k not in props for k in required):
                errors.append(f"{path}.required: нужен список имён из properties.")
            for key, prop in props.items():
                if not isinstance(key, str):
                    errors.append(f"{path}.properties: имена свойств должны быть строками.")
                else:
                    _check_schema(prop, f"{path}.{key}", errors, describe=True, depth=depth + 1)
    if "default" in schema and len(errors) == first_error:
        _check_args(schema, schema["default"], f"{path}.default", errors)


def validate_schema(schema: dict) -> list[str]:
    errors: list[str] = []
    _check_schema(schema, "parameters", errors, describe=False, depth=0)
    return errors


def _add_defaults(schema: dict, value: object) -> None:
    if schema["type"] == "object" and isinstance(value, dict):
        for key, prop in schema["properties"].items():
            if key not in value and "default" in prop:
                value[key] = deepcopy(prop["default"])
            if key in value:
                _add_defaults(prop, value[key])
    elif schema["type"] == "array" and isinstance(value, list):
        for item in value:
            _add_defaults(schema["items"], item)


def apply_defaults(schema: dict, args: dict) -> dict:
    result = deepcopy(args)
    _add_defaults(schema, result)
    return result


class Registry:
    def __init__(self):
        self._specs: dict[str, dict] = {}

    def register(self, spec: dict) -> None:
        if not isinstance(spec, dict):
            raise ToolkitError("Спецификация должна быть словарём.")
        name, description = spec.get("name"), spec.get("description")
        if not isinstance(name, str) or not _TOOL_NAME.fullmatch(name) or name in self._specs:
            raise ToolkitError("Имя инструмента недопустимо или уже занято.")
        if not isinstance(description, str) or not description.strip():
            raise ToolkitError("Нужно непустое описание инструмента.")
        category, risk = spec.get("category"), spec.get("risk")
        if category not in CATEGORIES or risk not in RISKS:
            raise ToolkitError("Неизвестная категория или уровень риска.")
        needs_snapshot, lab_only = spec.get("snapshot_first", False), spec.get("lab_only", False)
        if type(needs_snapshot) is not bool or type(lab_only) is not bool:
            raise ToolkitError("snapshot_first и lab_only должны быть логическими значениями.")
        parameters = spec.get("parameters")
        errors = validate_schema(parameters)
        if errors:
            raise ToolkitError("; ".join(errors))
        self._specs[name] = dict(name=name, description=description, category=category, risk=risk,
                                 parameters=deepcopy(parameters), snapshot_first=needs_snapshot, lab_only=lab_only)

    def get(self, name: str) -> dict:
        if not isinstance(name, str) or name not in self._specs:
            raise ToolkitError("Неизвестный инструмент.")
        return deepcopy(self._specs[name])

    def names(self) -> list[str]:
        return list(self._specs)

    def list(self, *, category: str | None = None, risk: str | None = None) -> list[dict]:
        return [deepcopy(spec) for spec in self._specs.values()
                if (category is None or spec["category"] == category) and (risk is None or spec["risk"] == risk)]

    def to_openai_tools(self) -> list[dict]:
        return [dict(type="function", function={key: spec[key] for key in ("name", "description", "parameters")})
                for spec in self.list()]


def _s(description: str, **constraints) -> dict:
    return dict(type="string", description=description, **constraints)


def _i(description: str, **constraints) -> dict:
    return dict(type="integer", description=description, **constraints)


def _choice(description: str, default: str, *choices: str) -> dict:
    return _s(description, enum=list(choices), default=default)


def _flag(description: str) -> dict:
    return dict(type="boolean", description=description, default=False)


def default_registry() -> Registry:
    registry = Registry()

    def add(name: str, category: str, risk: str, description: str, props: dict | None = None,
            required: tuple[str, ...] = (), *, snapshot: bool = False) -> None:
        parameters = dict(type="object", properties=props or {}, required=list(required), additionalProperties=False)
        registry.register(dict(name=name, category=category, risk=risk, description=description,
                               parameters=parameters, snapshot_first=snapshot))

    path = _s("Путь к файлу или каталогу.")
    add("files_list", "files", "safe", "Показать содержимое каталога.",
        dict(path=path, show_hidden=_flag("Показывать скрытые файлы.")), ("path",))
    add("files_read", "files", "safe", "Прочитать фрагмент файла.",
        dict(path=path, offset=_i("Начальное смещение в байтах.", minimum=0, default=0),
             max_bytes=_i("Максимум байт для чтения.", minimum=1, maximum=1048576, default=65536)), ("path",))
    add("files_search", "files", "safe", "Найти совпадения в дереве файлов.",
        dict(root=_s("Корень поиска."), pattern=_s("Поисковый шаблон.", minLength=1, maxLength=200),
             glob=_s("Шаблон имён файлов.", maxLength=200),
             max_results=_i("Лимит совпадений.", minimum=1, maximum=500, default=50)), ("root", "pattern"))
    add("files_diff", "files", "safe", "Сравнить два файла.",
        dict(path_a=_s("Путь к первому файлу."), path_b=_s("Путь ко второму файлу."),
             context=_i("Строки контекста.", minimum=0, maximum=20, default=3)), ("path_a", "path_b"))
    add("files_write", "files", "moderate", "Записать текст в файл.",
        dict(path=path, content=_s("Содержимое файла.", maxLength=1000000),
             mode=_choice("Режим записи.", "overwrite", "overwrite", "append")), ("path", "content"))
    add("files_delete", "files", "dangerous", "Удалить файл или каталог.",
        dict(path=path, recursive=_flag("Удалять рекурсивно.")), ("path",), snapshot=True)
    add("process_list", "process", "safe", "Показать процессы.",
        dict(filter=_s("Фильтр процессов.", maxLength=100), limit=_i("Лимит строк.", minimum=1, maximum=500, default=100)))
    add("process_kill", "process", "dangerous", "Послать сигнал процессу.",
        dict(pid=_i("Идентификатор процесса.", minimum=2), signal=_choice("Сигнал.", "TERM", "TERM", "KILL", "HUP")), ("pid",))
    service = dict(name=_s("Имя сервиса.", pattern=r"^[a-zA-Z0-9_.@-]{1,64}$"))
    add("service_status", "service", "safe", "Показать состояние сервиса.", service, ("name",))
    add("service_restart", "service", "moderate", "Перезапустить сервис.", service, ("name",), snapshot=True)
    add("net_info", "network", "safe", "Показать конфигурацию сетевых интерфейсов.")
    add("net_ping", "network", "safe", "Проверить доступность указанного узла.",
        dict(host=_s("Имя или IP-адрес узла.", minLength=1, maxLength=253),
             count=_i("Число запросов.", minimum=1, maximum=10, default=3)), ("host",))
    add("net_connections", "network", "safe", "Показать сетевые соединения.",
        dict(state=_choice("Состояние соединения.", "all", "all", "listening", "established")))
    add("net_configure", "network", "dangerous", "Изменить сетевую конфигурацию.",
        dict(interface=_s("Имя интерфейса.", pattern=r"^[a-z0-9_.-]{1,32}$"),
             mode=_s("Режим сети.", enum=["dhcp", "static", "offline"]), address=_s("Адрес интерфейса.", maxLength=64),
             gateway=_s("Адрес шлюза.", maxLength=64),
             dns=dict(type="array", description="Адреса DNS.", items=dict(type="string"), minItems=1, maxItems=3)),
        ("interface", "mode"), snapshot=True)
    add("pkg_search", "packages", "safe", "Искать пакеты.", dict(query=_s("Имя пакета.", minLength=1, maxLength=100)), ("query",))
    packages = dict(packages=dict(type="array", description="Имена пакетов.", minItems=1, maxItems=20,
                                  items=dict(type="string", pattern=r"^[a-z0-9][a-z0-9+_.-]*$")))
    add("pkg_install", "packages", "moderate", "Установить пакеты.", packages, ("packages",), snapshot=True)
    add("pkg_remove", "packages", "dangerous", "Удалить пакеты.", packages, ("packages",), snapshot=True)
    add("memory_search", "memory", "safe",
        "Искать в постоянной памяти: прошлые чаты и события ОС (установки, настройки, окна) по смыслу и словам.",
        dict(query=_s("Что искать.", minLength=1, maxLength=300),
             kind=_choice("Тип записей.", "all", "all", "chat", "event", "note"),
             limit=_i("Сколько записей.", minimum=1, maximum=20, default=5),
             scope=_choice("Где искать: сначала текущий чат, потом общая память (по умолчанию) или только этот чат.",
                           "chat_first", "chat_first", "chat")), ("query",))
    add("task_queue_add", "memory", "safe",
        "Поставить просьбы пользователя в очередь этого чата: они выполнятся по одной после текущего ответа. "
        "Используй, когда в одном сообщении несколько независимых задач (по пункту на задачу).",
        dict(items=dict(type="array", description="Тексты задач, по одной просьбе на пункт.", minItems=1, maxItems=10,
                        items=dict(type="string", minLength=1, maxLength=2000))), ("items",))
    add("task_queue_list", "memory", "safe", "Показать очередь задач этого чата.")
    add("desktop_widget", "gui", "safe",
        "Виджет системных показателей на рабочем столе (ЦП, память, диск, сеть): включить, выключить или настроить.",
        dict(action=_choice("Действие.", "on", "on", "off", "config", "status"),
             items=dict(type="array", description="Что показывать.", maxItems=5,
                        items=dict(type="string", enum=["cpu", "ram", "disk", "net", "uptime"])),
             corner=_choice("Угол экрана.", "top-right", "top-right", "top-left", "bottom-right", "bottom-left"),
             interval=_i("Обновление, секунд.", minimum=1, maximum=60, default=2)))
    # саморазвитие (aios.selfimprove): правки своих промптов/описаний инструментов/интерфейса в песочнице
    change = dict(type="object", additionalProperties=False, properties=dict(
        path=_s("Путь в песочнице: prompts/<имя>.md, tools/overrides.json, ui/<файл рабочего стола>, tests/<тест>.py.",
                minLength=1, maxLength=300),
        content=_s("Новое содержимое файла целиком.", maxLength=200000),
        find=_s("Фрагмент, который заменить (вместо content).", maxLength=20000),
        replace=_s("На что заменить find.", maxLength=20000),
        delete=_flag("Удалить файл.")), required=["path"])
    add("self_improve_propose", "system", "moderate",
        "Саморазвитие: предложить правку своих промптов (prompts/*.md), описаний инструментов (tools/overrides.json) "
        "или интерфейса (ui/…) в песочнице (git-ветка), прогнать проверки и тесты (tests/*.py). Систему не меняет. "
        "Нельзя менять проверку кодового слова владельца, политику подтверждений и механизм отката.",
        dict(title=_s("Коротко, что меняем.", minLength=3, maxLength=200),
             reason=_s("Зачем.", maxLength=1000),
             changes=dict(type="array", description="Файлы.", minItems=1, maxItems=20, items=change)),
        ("title", "changes"))
    add("self_improve_apply", "system", "dangerous",
        "Саморазвитие: применить предложение к системе (снапшот, проверки после применения, автооткат при сбое). "
        "Глобальное действие — нужно подтверждение пользователя или режим владельца.",
        dict(id=_s("id предложения.", pattern=r"^[0-9a-f]{6}$")), ("id",))  # снапшот делает само применение
    add("self_improve_rollback", "system", "dangerous", "Саморазвитие: откатить применённое изменение.",
        dict(id=_s("id предложения.", pattern=r"^[0-9a-f]{6}$")), ("id",), snapshot=True)
    add("self_improve_list", "system", "safe", "Саморазвитие: журнал предложений и изменений; с id — дифф.",
        dict(id=_s("id предложения для показа диффа.", maxLength=6)))
    add("memory_save", "memory", "moderate", "Запомнить факт надолго (предпочтения пользователя, договорённости).",
        dict(text=_s("Что запомнить.", minLength=1, maxLength=1000)), ("text",))
    add("gui_screenshot", "gui", "safe", "Снимок экрана (до 1280 px). Если модель принимает изображения — картинка придёт "
        "следующим сообщением, посмотри на неё; иначе — только размер и путь (тогда используй gui_windows).",
        dict(window_id=_i("Идентификатор окна.", minimum=1), format=_choice("Формат снимка.", "png", "png", "jpeg")))
    add("gui_windows", "gui", "safe", "Показать открытые окна (app_id, заголовок, состояние).")
    add("gui_window_action", "gui", "moderate", "Действие с окном: перевести фокус, свернуть, развернуть, закрыть.",
        dict(action=_s("Действие.", enum=["focus", "close", "minimize", "maximize", "fullscreen", "unminimize",
                                          "unmaximize", "unfullscreen"]),
             window=_s("app_id или часть заголовка окна.", minLength=1, maxLength=200)), ("action", "window"))
    add("gui_input", "gui", "moderate", "Передать ввод графическому интерфейсу.",
        dict(action=_s("Вид ввода.", enum=["type", "key", "click", "move", "scroll"]),
             text=_s("Вводимый текст.", maxLength=1000), key=_s("Клавиша или сочетание: Super, Super+E, ctrl+alt+t, alt+F4, Enter, Escape.", maxLength=40),
             x=_i("Координата по горизонтали.", minimum=0), y=_i("Координата по вертикали.", minimum=0),
             button=_choice("Кнопка мыши.", "left", "left", "right", "middle")), ("action",))
    source = _choice("Источник сообщений.", "system", "kernel", "aiosd", "engine", "system")
    add("logs_tail", "logs", "safe", "Показать последние записи журнала.",
        dict(source=source, lines=_i("Количество строк.", minimum=1, maximum=1000, default=100)))
    add("logs_search", "logs", "safe", "Искать сообщения в журнале.",
        dict(query=_s("Строка поиска.", minLength=1, maxLength=200), source=source,
             since=_s("Интервал от текущего времени.", pattern=r"^\d+[smhd]$"),
             max_results=_i("Лимит совпадений.", minimum=1, maximum=500, default=100)), ("query",))
    add("snapshot_list", "snapshots", "safe", "Показать доступные снапшоты.",
        dict(limit=_i("Лимит записей.", minimum=1, maximum=200, default=20)))
    label = _s("Метка снапшота.", pattern=r"^[A-Za-z0-9._-]{1,64}$")
    add("snapshot_create", "snapshots", "safe", "Создать снапшот.",
        dict(label=label, description=_s("Описание снапшота.", maxLength=200)), ("label",))
    add("snapshot_rollback", "snapshots", "dangerous", "Откатиться к снапшоту.",
        dict(label=label, reboot=_flag("Перезагрузиться после отката.")), ("label",), snapshot=True)
    setting_key = _s("Имя настройки.", pattern=r"^[a-z0-9_.-]{1,64}$")
    add("settings_get", "settings", "safe", "Прочитать настройку.", dict(key=setting_key), ("key",))
    add("settings_set", "settings", "moderate", "Изменить настройку.",
        dict(key=setting_key, value=_s("Новое значение.", maxLength=1000)), ("key", "value"), snapshot=True)
    add("hw_info", "hardware", "safe", "Показать оборудование.",
        dict(section=_choice("Раздел сведений.", "all", "all", "cpu", "memory", "disk", "gpu", "network")))
    add("hw_sensors", "hardware", "safe", "Показать показания датчиков.")
    add("system_whoami", "system", "safe", "Показать сведения о системе и её возможностях.",
        dict(topic=_choice("Тема запроса.", "who", "who", "can")))
    return registry


def _in_tree(path: str, prefixes: tuple[str, ...]) -> bool:
    return any(path == prefix or path.startswith(prefix + "/") for prefix in prefixes)


def _evaluate(registry: Registry, name: str, args: object, settings: dict | None) -> tuple[dict, dict | None]:
    decision = dict(allowed=False, needs_confirmation=False, snapshot_first=False, risk=None, reasons=[], errors=[])
    try:
        spec = registry.get(name)
    except ToolkitError:
        decision["reasons"].append("Запрошенный инструмент не зарегистрирован.")
        return decision, None
    risk = spec["risk"]
    decision["risk"] = risk
    policy = settings if isinstance(settings, dict) else {}
    if spec["lab_only"] and policy.get("lab") is not True:
        decision["reasons"].append("Инструмент разрешён только во вложенной лаборатории.")
        return decision, None
    schema = spec["parameters"]
    normalized = apply_defaults(schema, args) if isinstance(args, dict) else args
    decision["errors"] = validate_args(schema, normalized)
    if decision["errors"]:
        return decision, None

    confirmation = risk == "dangerous" or (risk == "moderate" and policy.get("auto_approve_moderate") is not True)
    snapshot_first = spec["snapshot_first"]
    if risk != "safe" and "path" in normalized:
        path = normalized["path"]
        if not isinstance(path, str) or not path.startswith("/") or "\x00" in path:
            decision["reasons"].append("Для изменения файла нужен абсолютный путь без нулевых символов.")
            return decision, None
        # normpath оставляет две начальные косые черты: убираем их до проверки.
        path = posixpath.normpath("/" + path.lstrip("/"))
        if path == "/" or _in_tree(path, DENY_WRITE_PREFIXES):
            decision["reasons"].append("Изменение этого пути запрещено политикой.")
            return decision, None
        if _in_tree(path, SYSTEM_PATH_PREFIXES):
            confirmation = snapshot_first = True
            decision["reasons"].append("Системный путь требует подтверждения и снапшота.")
        normalized["path"] = path
    decision.update(allowed=True, needs_confirmation=confirmation, snapshot_first=snapshot_first)
    return decision, normalized


def decide(registry: Registry, name: str, args: object, *, settings: dict | None = None) -> dict:
    return _evaluate(registry, name, args, settings)[0]


def _secret_key(key: object) -> bool:
    return isinstance(key, str) and any(part in key.casefold() for part in SECRET_KEY_PARTS)


def _secret_field(parent: dict, key: str) -> bool:
    return _secret_key(key) or (key == "value" and _secret_key(parent.get("key")))


def _visible_string(text: str) -> str:
    return "".join(char if char.isprintable() else char.encode("unicode_escape").decode("ascii") for char in text)


def _display(value: object) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    short = text[:200] + ("…" if len(text) > 200 else "")
    return _visible_string(short)


def _mask_fields(value: object, secrets: set[str]):
    if isinstance(value, dict):
        return {key: "***" if _secret_field(value, key) else _mask_fields(item, secrets)
                for key, item in value.items()}
    if isinstance(value, list):
        return [_mask_fields(item, secrets) for item in value]
    if isinstance(value, str):
        return _redact_literals(value, secrets)
    return value


def _secret_literals(args: dict) -> set[str]:
    def walk(value: object, hidden: bool = False):
        if isinstance(value, dict):
            for key, item in value.items():
                yield from walk(item, hidden or _secret_field(value, key))
        elif isinstance(value, list):
            for item in value:
                yield from walk(item, hidden)
        elif hidden and isinstance(value, str) and value:
            yield value
    return set(walk(args))


def _redact_literals(text: str, secrets: set[str]) -> str:
    if not secrets:
        return text
    pattern = "|".join(re.escape(secret) for secret in sorted(secrets, key=len, reverse=True))
    return re.sub(pattern, "***", text)


def render_confirmation(registry: Registry, name: str, args: dict, *, snapshot_first: bool) -> str:
    spec = registry.get(name)
    lines = [f"Подтвердите действие: {spec['description']}", f"Инструмент: {name}",
             f"Риск: {_RISK_LABELS[spec['risk']]}", "Параметры:"]
    secrets = _secret_literals(args)
    for key, value in _mask_fields(args, secrets).items():
        lines.append(f"  {_visible_string(key)}: {_display(value)}")
    if snapshot_first:
        lines.append("Перед выполнением будет создан снапшот.")
    return "\n".join(lines)


def dispatch(registry: Registry, call: dict, handlers: dict, *, settings: dict | None = None,
             confirm, snapshot) -> dict:
    name, args = (call.get("name"), call.get("arguments")) if isinstance(call, dict) else (None, None)
    decision, args = _evaluate(registry, name, args, settings)
    if not decision["allowed"]:
        return dict(ok=False, status="denied", errors=decision["errors"], reasons=decision["reasons"])
    audit = dict(name=name, risk=decision["risk"], confirmed=False, snapshot=None)
    if decision["needs_confirmation"]:
        try:
            prompt = render_confirmation(registry, name, args, snapshot_first=decision["snapshot_first"])
            accepted = confirm(prompt) is True
        except Exception:
            return dict(ok=False, status="error", error="Не удалось получить подтверждение.", audit=audit)
        if not accepted:
            return dict(ok=False, status="declined", audit=audit)
        audit["confirmed"] = True
    if decision["snapshot_first"]:
        label = f"before-{name}"
        try:
            if snapshot(label) is False:
                raise ToolkitError("Снапшот не создан.")
        except Exception:
            return dict(ok=False, status="error", error="Снапшот не создан; действие остановлено.", audit=audit)
        audit["snapshot"] = label
    handler = handlers.get(name)
    if not callable(handler):
        return dict(ok=False, status="no-handler", audit=audit)
    secrets = _secret_literals(args)
    try:
        result = handler(args)
    except Exception as exc:
        error = _visible_string(_redact_literals(str(exc), secrets))
        return dict(ok=False, status="error", error=error, audit=audit)
    return dict(ok=True, status="done", result=result, audit=audit)


def export_schemas(registry: Registry) -> str:
    return json.dumps(registry.list(), sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False)
