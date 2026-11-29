"""Чистые функции настроек модели: данные и планы, без I/O и запуска движка."""

import ipaddress
import json
import re
import shlex
from pathlib import PurePosixPath
from urllib.parse import urlsplit, urlunsplit

NEXT_ID = "qwen3-next-80b-a3b"
SMALL_ID = "qwen3-8b"
MODEL_FILES = {
    NEXT_ID: "Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf",
    SMALL_ID: "Qwen3-8B-Q4_K_M.gguf",
}
MODELS_DIR = "/models"
TOKEN_PATH = "/etc/aios/secrets/engine-token"
SECRETS_DIR = "/etc/aios/secrets"
_BUILTIN = {"next": NEXT_ID, "small": SMALL_ID}
_CHOICES = ("next", "small", "custom")
# Необязательные внешние OpenAI-совместимые провайдеры. Адреса по умолчанию нет: он задаётся в конфиге
# (engine.providers.<имя>.base_url, пример в config/aios.example.yaml). Ключ лежит только в файле token_file
# и не попадает ни в конфиг, ни в журнал.
REMOTE_PROFILES = {
    "9router": {"base_url": "", "model": "free", "tool_model": "free_strong",
                "token_file": "/etc/aios/9router.key", "api_key_env": "AIOS_9ROUTER_KEY"},
}


def remote_profile(name: str, engine_cfg: dict | None = None) -> dict:
    """Профиль провайдера с настройками из конфига (engine.providers.<name>): base_url, model, tool_model."""
    prof = dict(REMOTE_PROFILES[name])
    over = ((engine_cfg or {}).get("providers") or {}).get(name) or {}
    for key in ("base_url", "model", "tool_model", "token_file"):
        if isinstance(over.get(key), str) and over[key].strip():
            prof[key] = over[key].strip()
    # адрес задаёт администратор в конфиге: http допустим и для своего сервера в интернете (как было у 9router)
    prof["base_url"] = prof["base_url"].rstrip("/")
    return prof
_ALIASES = {"7b": "small", "8b": "small", SMALL_ID: "small", "80b": "next", "qwen3-next": "next"}
_LABEL = re.compile(r"[A-Za-z0-9._-]{1,64}")
_TOKEN = re.compile(r"[!-~]{8,512}")
_ENV_NAME = re.compile(r"[A-Z_][A-Z0-9_]*")
_HOST_LABEL = re.compile(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?", re.ASCII | re.IGNORECASE)
_LOG_SECRET = re.compile(r"(\bAuthorization:[ \t]*Bearer[ \t]+|(?<![\w-])--(?:token|api-key)(?:[ \t]+|=))\S+",
                         re.IGNORECASE)


class SettingsError(Exception):
    """Ошибка настроек; сообщения не включают пользовательский токен."""


def _check_choice(choice: str) -> None:
    if choice not in _CHOICES:
        raise SettingsError("Выберите модель next, small или custom.")


def _has_ascii_control(value: str) -> bool:
    return any(ord(char) < 32 or ord(char) == 127 for char in value)


def _parse_authority(parts) -> tuple[str, bool]:
    """Нормализовать authority, не позволяя urlsplit отбросить неверный суффикс."""
    netloc, host = parts.netloc, parts.hostname
    if not host or "@" in netloc or "%" in netloc:
        raise ValueError
    if netloc.startswith("["):
        _, _, port_suffix = netloc.partition("]")
        address = ipaddress.IPv6Address(host)
        normalized = f"[{host}]"
    else:
        _, separator, port_text = netloc.partition(":")
        port_suffix = separator + port_text
        normalized = host
        try:
            address = ipaddress.IPv4Address(host)
        except ValueError:
            address = None
            dns_name = host.removesuffix(".").encode("idna").decode("ascii")
            if not all(_HOST_LABEL.fullmatch(label) for label in dns_name.split(".")):
                raise ValueError from None
    if port_suffix:
        if not re.fullmatch(r":[0-9]+", port_suffix):
            raise ValueError
        # .port проверяет диапазон; синтаксис суффикса проверен отдельно.
        if parts.port is None:
            raise ValueError
        normalized += port_suffix
    if address is None:
        local = host == "localhost" or host.endswith((".local", ".lan"))
    else:
        local = address.is_private or address.is_loopback
    return normalized, local


def validate_api_url(url: str) -> str:
    if not isinstance(url, str) or not url.strip():
        raise SettingsError("Укажите URL API с протоколом HTTP или HTTPS.")
    url = url.strip()
    if any(c in url for c in "\\?#") or _has_ascii_control(url) or any(c.isspace() for c in url):
        raise SettingsError("URL API не должен содержать запрос, фрагмент, пробелы или управляющие символы.")
    try:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            raise ValueError
        authority, local = _parse_authority(parts)
    except ValueError:
        raise SettingsError("Нужен корректный URL HTTP/HTTPS с хостом, без логина и пароля.") from None
    if parts.scheme == "http" and not local:
        raise SettingsError("Для публичного адреса API обязателен HTTPS; HTTP разрешён только для локальных адресов.")
    return urlunsplit((parts.scheme, authority, parts.path.rstrip("/") or "/v1", "", ""))


def validate_token(token: str) -> str:
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise SettingsError("Токен должен содержать от 8 до 512 печатных символов ASCII без пробелов.")
    return token


def mask_token(token: str) -> str:
    if not isinstance(token, str):
        raise SettingsError("Токен должен быть строкой.")
    if not token:
        return ""
    return "••••" + (token[-4:] if len(token) >= 12 else "")


def redact_text(text: str, secrets: list[str] | None = None) -> str:
    text = _LOG_SECRET.sub(r"\g<1>***", text)
    values = sorted({secret for secret in (secrets or []) if secret}, key=len, reverse=True)
    if values:
        text = re.sub("|".join(map(re.escape, values)), "***", text)
    return text


def _secret_path(path: str) -> str:
    if not isinstance(path, str) or not path or _has_ascii_control(path):
        raise SettingsError("Укажите путь к файлу в каталоге секретов.")
    file_path, directory = PurePosixPath(path), PurePosixPath(SECRETS_DIR)
    if file_path == directory or not file_path.is_relative_to(directory) or ".." in file_path.parts:
        raise SettingsError("Файл токена должен находиться внутри каталога секретов; переходы через .. запрещены.")
    return str(file_path)


def plan_store_token(token: str, path: str = TOKEN_PATH) -> dict:
    return dict(path=_secret_path(path), content=validate_token(token) + "\n",
                mode=0o600, dir_mode=0o700, owner="root", group="root")


def render_engine_config(choice: str, *, custom_url: str | None = None, token_file: str | None = None) -> dict:
    _check_choice(choice)
    if choice == "custom":
        engine = dict(backend="openai", base_url=validate_api_url(custom_url),
                      token_file=_secret_path(TOKEN_PATH if token_file is None else token_file))
    else:
        engine = dict(backend="builtin", model_file=MODEL_FILES[_BUILTIN[choice]], models_dir=MODELS_DIR)
    return {"engine": engine}


def plan_switch(current: str, target: str, *, snapshot_label: str) -> dict:
    _check_choice(current)
    _check_choice(target)
    if (not isinstance(snapshot_label, str) or not _LABEL.fullmatch(snapshot_label)
            or snapshot_label in (".", "..")):
        raise SettingsError("Недопустимая метка снапшота: нужны 1–64 латинских символа, цифры, точки, _ или -.")
    if current == target:
        return dict(noop=True, steps=[], rollback=[])
    steps = [{"op": "snapshot", "label": snapshot_label}]
    if target == "next":
        steps.append({"op": "check-resources"})
    steps.extend({"op": op} for op in ("write-config", "restart-engine", "healthcheck"))
    return dict(noop=False, steps=steps, rollback=[{"op": "rollback-to", "label": snapshot_label},
                                                 {"op": "restart-engine"}])


def build_models_probe(base_url: str, token: str | None) -> dict:
    url = validate_api_url(base_url) + "/models"
    headers = {"Accept": "application/json"}
    if token is not None:
        headers["Authorization"] = "Bearer " + validate_token(token)
    return dict(method="GET", url=url, headers=headers, timeout_s=10)


def describe_probe_for_log(probe: dict) -> str:
    headers, secrets = [], []
    for name, value in probe["headers"].items():
        if name.casefold() == "authorization":
            headers.append("Authorization: Bearer ***")
            scheme, _, credential = value.partition(" ")
            if scheme.casefold() == "bearer":
                secrets.append(credential)
        else:
            headers.append(name)
    return redact_text(f"GET {probe['url']}; заголовки: {', '.join(headers)}", secrets)


def parse_models_response(body, expected_model: str | None = None) -> dict:
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except (ValueError, RecursionError):
            return dict(ok=False, models=[], reason="Ответ API не является корректным JSON.")
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, list):
        return dict(ok=False, models=[], reason="В ответе API нет списка моделей data.")
    if not data:
        return dict(ok=False, models=[], reason="API не вернуло ни одной модели.")
    models = []
    for entry in data:
        model_id = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(model_id, str) or not model_id.strip():
            return dict(ok=False, models=[], reason="В ответе API есть модель без строкового идентификатора.")
        models.append(model_id)
    if expected_model is not None and expected_model not in models:
        return dict(ok=False, models=models, reason=f"В ответе API нет модели {expected_model!r}.")
    return dict(ok=True, models=models, reason="Подключение работает")


def _chat_custom(url: str, options: list[str]) -> dict:
    token_file = token_env = None
    if options:
        if len(options) != 2:
            raise SettingsError("Можно указать только один источник токена: --token-file или --token-env.")
        flag, value = options
        if flag == "--token-file":
            token_file = _secret_path(value)
        elif flag == "--token-env" and _ENV_NAME.fullmatch(value):
            token_env = value
        else:
            raise SettingsError("Укажите допустимый --token-file или имя переменной для --token-env.")
    return dict(action="custom", url=validate_api_url(url), token_file=token_file, token_env=token_env)


def parse_chat_command(line: str) -> dict:
    if not isinstance(line, str) or not line.strip():
        raise SettingsError("Введите команду /model или /модель.")
    try:
        words = shlex.split(line)
    except ValueError:
        raise SettingsError("Не удалось разобрать кавычки или экранирование команды модели.") from None
    if not words or words[0].casefold() not in ("/model", "/модель"):
        raise SettingsError("Неизвестная команда, ожидается /model или /модель.")
    args = words[1:]
    if any(arg.partition("=")[0].casefold() in ("--token", "--api-key") for arg in args):
        raise SettingsError("Токен нельзя передавать в чате; используйте --token-file, --token-env или настройки GUI.")
    if not args:
        return {"action": "show"}
    subcommand, *rest = args
    command = subcommand.casefold()
    if command in ("use", "выбрать"):
        if len(rest) != 1:
            raise SettingsError("Укажите одну модель для переключения.")
        name = rest[0].casefold()
        choice = _ALIASES.get(name, name)
        _check_choice(choice)
        return dict(action="use", choice=choice)
    if command == "builtin" and not rest:
        return dict(action="use", choice="builtin")
    if command == "test" and not rest:
        return {"action": "test"}
    if command == "custom" and rest:
        return _chat_custom(rest[0], rest[1:])
    if command.startswith(("https://", "http://")):
        return _chat_custom(subcommand, rest)
    raise SettingsError("Неизвестная подкоманда или неверные аргументы команды модели.")


def validate_form(form: dict) -> dict:
    errors = {}
    normalized = dict(choice=None, url=None, token_set=False)
    choice = form.get("choice") if isinstance(form, dict) else None
    try:
        _check_choice(choice)
    except SettingsError as exc:
        errors["choice"] = str(exc)
    else:
        normalized["choice"] = choice
    if choice == "custom":
        try:
            normalized["url"] = validate_api_url(form.get("url"))
        except SettingsError as exc:
            errors["url"] = str(exc)
        token = form.get("token")
        keeping = form.get("keep_existing_token") is True and token in (None, "")
        if not keeping:
            try:
                validate_token(token)
            except SettingsError as exc:
                errors["token"] = str(exc)
            else:
                normalized["token_set"] = True
    return dict(ok=not errors, errors=errors, normalized=normalized)
