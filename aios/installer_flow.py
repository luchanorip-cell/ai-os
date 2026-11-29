"""Общая логика шагов установщика без привязки к GUI, TTY или устройствам."""

import math
from copy import deepcopy

STEPS = ["welcome", "language", "keyboard", "timezone", "network", "disk", "model", "user", "summary", "install", "done"]
INSTALL_PHASES = ["partition", "format", "system", "models", "bootloader", "configure", "finalize"]
DATA_STEPS = STEPS[1:8]
REQUIRED_KEYS = [
    *(f"step.{step}" for step in STEPS),
    "btn.next", "btn.back", "btn.install", "btn.reboot", "btn.cancel",
    "msg.erase_warning", "msg.progress", "msg.done", "err.step_incomplete", "err.password_mismatch",
    *(f"phase.{phase}" for phase in INSTALL_PHASES),
]

CATALOG: dict[str, dict[str, str]] = {
    "ru": {
        "step.welcome": "Добро пожаловать в ИИ-ОС",
        "step.language": "Язык",
        "step.keyboard": "Раскладка клавиатуры",
        "step.timezone": "Часовой пояс",
        "step.network": "Сеть",
        "step.disk": "Диск",
        "step.model": "Модель",
        "step.user": "Пользователь",
        "step.summary": "Проверка настроек",
        "step.install": "Установка",
        "step.done": "Готово",
        "btn.next": "Далее",
        "btn.back": "Назад",
        "btn.install": "Установить",
        "btn.reboot": "Перезагрузить",
        "btn.cancel": "Отмена",
        "msg.erase_warning": "Внимание: все данные на диске {device} будут безвозвратно удалены.",
        "msg.progress": "Выполнено: {percent} %",
        "msg.done": "Установка завершена. Можно перезагрузить компьютер.",
        "err.step_incomplete": "Заполните и проверьте данные этого шага.",
        "err.password_mismatch": "Пароли не совпадают.",
        "phase.partition": "Разметка диска",
        "phase.format": "Форматирование разделов",
        "phase.system": "Копирование системы",
        "phase.models": "Подготовка модели",
        "phase.bootloader": "Установка загрузчика",
        "phase.configure": "Настройка системы",
        "phase.finalize": "Завершение установки",
    },
    "en": {
        "step.welcome": "Welcome to AI-OS",
        "step.language": "Language",
        "step.keyboard": "Keyboard layout",
        "step.timezone": "Time zone",
        "step.network": "Network",
        "step.disk": "Disk",
        "step.model": "Model",
        "step.user": "User",
        "step.summary": "Review settings",
        "step.install": "Installation",
        "step.done": "Done",
        "btn.next": "Next",
        "btn.back": "Back",
        "btn.install": "Install",
        "btn.reboot": "Restart",
        "btn.cancel": "Cancel",
        "msg.erase_warning": "Warning: all data on disk {device} will be permanently erased.",
        "msg.progress": "Progress: {percent}%",
        "msg.done": "Installation is complete. You can now restart the computer.",
        "err.step_incomplete": "Complete and check this step before continuing.",
        "err.password_mismatch": "The passwords do not match.",
        "phase.partition": "Partitioning the disk",
        "phase.format": "Formatting partitions",
        "phase.system": "Copying the system",
        "phase.models": "Preparing the model",
        "phase.bootloader": "Installing the bootloader",
        "phase.configure": "Configuring the system",
        "phase.finalize": "Finalizing the installation",
    },
}


class FlowError(Exception):
    """Недопустимое действие или неполные данные интерфейса."""


def initial_state(*, frontend: str = "gui", lang: str = "ru") -> dict:
    if frontend not in ("gui", "text") or lang not in ("ru", "en"):
        raise FlowError("Неизвестный интерфейс или язык установщика.")
    return dict(step="welcome", lang=lang, frontend=frontend, answers={}, errors={}, history=[])


def can_go_next(state: dict) -> bool:
    step, answers, errors = state["step"], state["answers"], state["errors"]
    if step == "welcome":
        return True
    if step in DATA_STEPS:
        return step in answers and step not in errors
    if step == "summary":
        return not errors and answers.get("confirm_erase") is True and all(key in answers for key in DATA_STEPS)
    return False


def reduce(state: dict, action: dict, *, validators: dict | None = None) -> dict:
    if not isinstance(state, dict) or state.get("step") not in STEPS or not isinstance(action, dict):
        raise FlowError("Некорректное состояние или действие установщика.")
    result = deepcopy(state)
    step, kind = result["step"], action.get("type")
    history, answers, errors = result["history"], result["answers"], result["errors"]

    if kind == "set":
        field = action.get("step")
        if field not in (*DATA_STEPS, "confirm_erase") or "value" not in action:
            raise FlowError("Действию set нужны допустимый шаг и значение.")
        value = deepcopy(action["value"])
        validator = (validators or {}).get(field)
        if validator is not None:
            try:
                normalized = validator(value)
            except Exception as exc:
                errors[field] = str(exc)
                return result
            value = deepcopy(normalized)
        if field == "disk" and answers.get("disk") != value:
            answers.pop("confirm_erase", None)
            errors.pop("confirm_erase", None)
        answers[field] = value
        errors.pop(field, None)
        # После исправления ввода ошибка перехода со сводки проверяется заново.
        errors.pop("summary", None)
    elif kind == "next":
        if step in ("install", "done"):
            raise FlowError("Из этого шага нельзя перейти кнопкой «Далее».")
        if can_go_next(result):
            history.append(step)
            result["step"] = STEPS[STEPS.index(step) + 1]
        else:
            errors[step] = t(result["lang"], "err.step_incomplete")
    elif kind == "back":
        if step in ("welcome", "install", "done") or not history:
            raise FlowError("Из этого шага нельзя вернуться назад.")
        result["step"] = history.pop()
    elif kind == "jump":
        destination = action.get("step")
        if step in ("install", "done") or destination in ("install", "done") or destination not in history:
            raise FlowError("Переход возможен только на ранее пройденный шаг до установки.")
        result["step"] = destination
        del history[history.index(destination):]
    elif kind == "finish":
        if step != "install":
            raise FlowError("Завершить можно только начатую установку.")
        result["step"] = "done"
    else:
        raise FlowError("Неизвестное действие установщика.")
    return result


def phase_weights(model_action: str) -> dict[str, int]:
    if model_action in ("copy", "download"):
        weights = (3, 2, 15, 65, 5, 7, 3)
    elif model_action == "none":
        weights = (5, 5, 60, 0, 10, 15, 5)
    else:
        raise FlowError("Неизвестный способ установки модели.")
    return dict(zip(INSTALL_PHASES, weights))


def install_progress(weights: dict[str, int], phase: str, fraction: float) -> float:
    if phase not in INSTALL_PHASES:
        raise FlowError("Неизвестная фаза установки.")
    if not isinstance(fraction, (int, float)) or fraction != fraction:
        raise FlowError("Доля выполнения фазы должна быть числом.")
    prior = INSTALL_PHASES[:INSTALL_PHASES.index(phase)]
    fraction = min(1.0, max(0.0, fraction))
    try:
        return round(sum(weights[item] for item in prior) + weights[phase] * fraction, 1)
    except (KeyError, TypeError):
        raise FlowError("Нужны числовые веса пройденных и текущей фаз.") from None


def eta_seconds(elapsed_s: float, percent: float) -> int | None:
    if not isinstance(elapsed_s, (int, float)) or elapsed_s < 0 or not math.isfinite(elapsed_s):
        raise FlowError("Прошедшее время должно быть конечным неотрицательным числом.")
    if not isinstance(percent, (int, float)) or not 0 < percent <= 100:
        return None
    return round(elapsed_s * (100 - percent) / percent)


def t(lang: str, key: str, **fmt) -> str:
    try:
        template = CATALOG[lang][key]
    except (KeyError, TypeError):
        raise FlowError("Неизвестный язык или ключ перевода.") from None
    try:
        return template.format(**fmt)
    except (KeyError, ValueError, IndexError):
        raise FlowError(f"Не удалось подставить параметры перевода {key}.") from None


def missing_keys(catalog: dict | None = None) -> dict[str, list[str]]:
    source = CATALOG if catalog is None else catalog
    return {lang: [key for key in REQUIRED_KEYS if key not in source.get(lang, {})] for lang in ("ru", "en")}


def choose_frontend(cmdline: str, *, drm_available: bool) -> str:
    switches = cmdline.split()
    if not drm_available or "aios.ui=text" in switches or "aios.mode=install-text" in switches:
        return "text"
    return "gui"


def _menu_default(options: list[dict], default: str | None) -> int | None:
    if not isinstance(options, list) or not options:
        raise FlowError("Меню должно содержать хотя бы один вариант.")
    ids = set()
    default_number = None
    for number, option in enumerate(options, 1):
        if not isinstance(option, dict) or any(not isinstance(option.get(k), str) or not option[k] for k in ("id", "label")):
            raise FlowError("У каждого варианта должны быть строковые id и подпись.")
        option_id = option["id"]
        if option_id in ids:
            raise FlowError("Идентификаторы вариантов меню должны быть уникальны.")
        ids.add(option_id)
        if option_id == default:
            default_number = number
    if default is not None and default_number is None:
        raise FlowError("Вариант по умолчанию отсутствует в меню.")
    return default_number


def render_text_menu(title: str, options: list[dict], *, default: str | None = None) -> str:
    number = _menu_default(options, default)
    lines = [title, ""]
    for index, option in enumerate(options, 1):
        marker = " *" if index == number else ""
        lines.append(f"  {index}) {option['label']}{marker}")
    lines.extend(["", "> " if number is None else f"[{number}]> "])
    return "\n".join(lines)


def parse_menu_choice(raw: str, options: list[dict], default: str | None = None) -> str:
    number = _menu_default(options, default)
    if not isinstance(raw, str):
        raise FlowError("Введите номер, идентификатор или подпись варианта.")
    choice = raw.strip()
    if not choice:
        if number is None:
            raise FlowError("Выберите вариант: по умолчанию ничего не задано.")
        return options[number - 1]["id"]
    if choice.isdecimal():
        try:
            index = int(choice)
        except ValueError:
            index = 0
        if not 1 <= index <= len(options):
            raise FlowError("Номер варианта вне диапазона меню.")
        return options[index - 1]["id"]
    folded = choice.casefold()
    matches = [option["id"] for option in options
               if folded in (option["id"].casefold(), option["label"].casefold())]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise FlowError("Вариант неоднозначен; введите его номер.")
    raise FlowError("Неизвестный вариант меню.")


def render_summary(answers: dict, lang: str) -> str:
    if not isinstance(answers, dict) or any(step not in answers for step in DATA_STEPS):
        raise FlowError("Для сводки нужны данные всех шагов установщика.")
    # Только явно перечисленные публичные поля; пользовательский словарь целиком не форматируется.
    try:
        device = answers["disk"]["device"]
        layouts = answers["keyboard"]["layouts"]
        username, hostname = (answers["user"][key] for key in ("username", "hostname"))
        if not isinstance(layouts, list) or not isinstance(username, str) or not isinstance(hostname, str):
            raise TypeError
        values = (answers["language"], ", ".join(layouts), answers["timezone"], answers["network"]["mode"],
                  device, answers["model"], f"{username} @ {hostname}")
        if not all(isinstance(value, str) for value in values):
            raise TypeError
    except (KeyError, TypeError):
        raise FlowError("Данные для сводки имеют неверный формат.") from None
    lines = [f"{t(lang, 'step.' + step)}: {value}" for step, value in zip(DATA_STEPS, values)]
    lines.extend(["", t(lang, "msg.erase_warning", device=device)])
    return "\n".join(lines)
