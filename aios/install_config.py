"""Проверка ответов установщика и построение конфигурации без записи на диск."""

import ipaddress
import json
import posixpath
import re
import secrets
import unicodedata
from copy import deepcopy
from hashlib import sha512
from pathlib import PurePosixPath

LOCALES = ("ru_RU.UTF-8", "en_US.UTF-8")
LAYOUTS = ("us", "ru")
RESERVED_USERNAMES = frozenset({"root", "daemon", "bin", "sys", "nobody", "aiosd", "adm", "wheel"})
COMMON_PASSWORDS = frozenset({"password", "12345678", "qwerty123", "123456789", "11111111",
                              "password1", "qwertyui", "iloveyou", "admin123", "letmein1"})
_HOSTNAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_USERNAME = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
_TIMEZONE = re.compile(r"[A-Za-z_]+(?:/[A-Za-z0-9_+-]+)+")
_SWITCHES = ("alt_shift", "ctrl_shift", "super_space")
_MODELS = ("auto", "qwen3-next-80b-a3b", "qwen3-8b", "custom")
_CONTROLS = frozenset({"Cc", "Cs", "Zl", "Zp"})
_CRYPT64 = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_SALT = re.compile(r"[./0-9A-Za-z]{1,16}")
_PASSWORD_HASH = re.compile(r"\$6\$(?:rounds=[1-9][0-9]{3,8}\$)?[./0-9A-Za-z]{1,16}\$[./0-9A-Za-z]{86}")
# Группы байтов SHA-512 в порядке кодирования crypt, не обычный Base64.
_CRYPT_GROUPS = (
    (0, 21, 42), (22, 43, 1), (44, 2, 23), (3, 24, 45), (25, 46, 4), (47, 5, 26),
    (6, 27, 48), (28, 49, 7), (50, 8, 29), (9, 30, 51), (31, 52, 10), (53, 11, 32),
    (12, 33, 54), (34, 55, 13), (56, 14, 35), (15, 36, 57), (37, 58, 16), (59, 17, 38),
    (18, 39, 60), (40, 61, 19), (62, 20, 41),
)


class InstallConfigError(Exception):
    """Ошибки ввода по полям, без значений пароля и хеша."""

    def __init__(self, errors: dict[str, str]):
        self.errors = dict(errors)
        super().__init__("; ".join(f"{field}: {message}" for field, message in self.errors.items()))


def validate_locale(value: str) -> str:
    if not isinstance(value, str) or value not in LOCALES:
        raise InstallConfigError({"language": "Выберите русскую или английскую локаль UTF-8."})
    return value


def validate_hostname(value: str) -> str:
    if not isinstance(value, str) or not _HOSTNAME.fullmatch(value):
        raise InstallConfigError({"hostname": "Имя компьютера: от 1 до 63 строчных латинских букв, "
                                             "цифр и дефисов; без дефиса по краям."})
    return value


def validate_username(value: str) -> str:
    if not isinstance(value, str) or not _USERNAME.fullmatch(value) or value in RESERVED_USERNAMES:
        raise InstallConfigError({"username": "Введите допустимое незарезервированное имя пользователя "
                                             "латиницей, до 32 символов."})
    return value


def validate_timezone(value: str, known: set[str] | None = None) -> str:
    if not isinstance(value, str) or (value != "UTC" and not _TIMEZONE.fullmatch(value)):
        raise InstallConfigError({"timezone": "Укажите часовой пояс в формате Область/Город или UTC."})
    if known is not None and value not in known:
        raise InstallConfigError({"timezone": "Часовой пояс отсутствует в списке доступных."})
    return value


def _ip_address(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    if not isinstance(value, str) or "%" in value:
        raise ValueError("Требуется IP-адрес без зоны интерфейса.")
    return ipaddress.ip_address(value)


def validate_network(net: dict) -> dict:
    if not isinstance(net, dict) or net.get("mode") not in ("dhcp", "offline", "static"):
        raise InstallConfigError({"network": "Выберите DHCP, автономный или статический режим сети."})
    mode = net["mode"]
    if mode != "static":
        return {"mode": mode}

    raw_address = net.get("address")
    try:
        if (not isinstance(raw_address, str) or "%" in raw_address
                or not re.fullmatch(r"[0-9]+", raw_address.partition("/")[2])):
            raise ValueError
        address = ipaddress.ip_interface(raw_address)
    except ValueError:
        raise InstallConfigError({"network": "Укажите IP-адрес интерфейса с префиксом CIDR."}) from None
    subnet = address.network
    if subnet.prefixlen >= address.max_prefixlen or address.ip == subnet.network_address:
        raise InstallConfigError({"network": "Нужен адрес узла и префикс с местом для других адресов подсети."})

    try:
        gateway = _ip_address(net.get("gateway"))
    except ValueError:
        raise InstallConfigError({"network": "Укажите корректный IP-адрес шлюза."}) from None
    if gateway.version != address.version or gateway not in subnet or gateway == address.ip:
        raise InstallConfigError({"network": "Шлюз должен быть другим адресом в подсети интерфейса."})

    dns = net.get("dns")
    if not isinstance(dns, list) or not 1 <= len(dns) <= 3:
        raise InstallConfigError({"network": "Укажите от одного до трёх IP-адресов DNS."})
    try:
        nameservers = [str(_ip_address(value)) for value in dns]
    except ValueError:
        raise InstallConfigError({"network": "Некорректный IP-адрес DNS."}) from None
    return {"mode": mode, "address": str(address), "gateway": str(gateway), "dns": nameservers}


def _has_controls(value: str) -> bool:
    return any(unicodedata.category(char) in _CONTROLS for char in value)


def password_check(password: str, username: str = "") -> dict:
    if not isinstance(password, str):
        return {"ok": False, "score": 0, "problems": ["Введите пароль."]}
    problems = []
    if len(password) < 8:
        problems.append("Пароль короче 8 символов.")
    if len(password) > 128:
        problems.append("Пароль длиннее 128 символов.")
    if _has_controls(password):
        problems.append("Пароль содержит управляющие или недопустимые символы.")
    folded = password.casefold()
    if isinstance(username, str) and username:
        user = username.casefold()
        if folded == user or (len(username) >= 3 and user in folded):
            problems.append("Пароль не должен совпадать с именем пользователя или содержать его.")
    if folded in COMMON_PASSWORDS:
        problems.append("Это распространённый пароль.")
    classes = set()
    for char in password:
        if char.islower():
            classes.add("lower")
        elif char.isupper():
            classes.add("upper")
        elif char.isdigit():
            classes.add("digit")
        else:
            classes.add("other")
    if len(classes) < 2:
        problems.append("Используйте хотя бы два класса символов: строчные, прописные, цифры или прочие.")
    return {"ok": not problems, "score": min(4, len(classes) + (len(password) >= 12)), "problems": problems}


def generate_salt() -> str:
    return "".join(secrets.choice(_CRYPT64) for _ in range(16))


def _repeat_to_length(data: bytes, length: int) -> bytes:
    repeats, remainder = divmod(length, len(data))
    return data * repeats + data[:remainder]


def _crypt_digits(value: int, count: int) -> str:
    return "".join(_CRYPT64[(value >> (6 * shift)) & 63] for shift in range(count))


def sha512_crypt(password: str, salt: str, rounds: int = 5000) -> str:
    """SHA-512 crypt по Drepper: начальный дайджест, последовательности P/S, раунды."""
    if not isinstance(salt, str) or not _SALT.fullmatch(salt):
        raise InstallConfigError({"salt": "Соль должна содержать от 1 до 16 символов из ./0-9A-Za-z."})
    if not isinstance(rounds, int) or isinstance(rounds, bool) or not 1000 <= rounds <= 999_999_999:
        raise InstallConfigError({"rounds": "Число раундов должно быть целым от 1000 до 999 999 999."})
    if not isinstance(password, str) or "\x00" in password:
        raise InstallConfigError({"password": "Пароль должен быть строкой без нулевых символов."})
    try:
        pwd = password.encode("utf-8")
    except UnicodeEncodeError:
        raise InstallConfigError({"password": "Пароль должен кодироваться в UTF-8."}) from None
    salt_bytes = salt.encode("ascii")
    alternate = sha512(pwd + salt_bytes + pwd).digest()
    initial = sha512(pwd + salt_bytes)
    initial.update(_repeat_to_length(alternate, len(pwd)))
    length_bits = len(pwd)
    while length_bits:
        initial.update(alternate if length_bits & 1 else pwd)
        length_bits >>= 1
    digest = initial.digest()

    p_hash = sha512()
    for _ in pwd:
        p_hash.update(pwd)
    p_bytes = _repeat_to_length(p_hash.digest(), len(pwd))
    s_hash = sha512(salt_bytes * (16 + digest[0])).digest()
    s_bytes = _repeat_to_length(s_hash, len(salt_bytes))
    for index in range(rounds):
        odd = index & 1
        round_hash = sha512(p_bytes if odd else digest)
        if index % 3:
            round_hash.update(s_bytes)
        if index % 7:
            round_hash.update(p_bytes)
        round_hash.update(digest if odd else p_bytes)
        digest = round_hash.digest()

    encoded = "".join(_crypt_digits(digest[a] << 16 | digest[b] << 8 | digest[c], 4)
                      for a, b, c in _CRYPT_GROUPS) + _crypt_digits(digest[63], 2)
    rounds_field = "" if rounds == 5000 else f"rounds={rounds}$"
    return f"$6${rounds_field}{salt}${encoded}"


def _validate_keyboard(value: dict) -> dict:
    if not isinstance(value, dict):
        raise InstallConfigError({"keyboard": "Укажите раскладки и способ их переключения."})
    layouts, switch = value.get("layouts"), value.get("switch")
    if (not isinstance(layouts, list) or not 1 <= len(layouts) <= 2
            or any(layout not in LAYOUTS for layout in layouts) or len(set(layouts)) != len(layouts)):
        raise InstallConfigError({"keyboard": "Выберите одну или две разные раскладки из us и ru."})
    if switch not in _SWITCHES:
        raise InstallConfigError({"keyboard": "Неизвестный способ переключения раскладки."})
    return {"layouts": list(layouts), "switch": switch}


def _validate_fullname(value: str) -> str:
    if not isinstance(value, str) or len(value) > 64 or ":" in value or _has_controls(value):
        raise InstallConfigError({"fullname": "Полное имя: не более 64 символов, без двоеточий и управляющих символов."})
    return value


def _validate_model(value: str) -> str:
    if value not in _MODELS:
        raise InstallConfigError({"model": "Выберите автовыбор, встроенную модель или внешний API."})
    return value


def build_config(answers: dict, *, salt: str | None = None, known_timezones: set[str] | None = None) -> dict:
    if not isinstance(answers, dict):
        raise InstallConfigError({"answers": "Ответы установщика должны быть словарём."})
    config, errors = {}, {}
    validators = {
        "language": validate_locale,
        "keyboard": _validate_keyboard,
        "timezone": lambda tz: validate_timezone(tz, known_timezones),
        "hostname": validate_hostname,
        "username": validate_username,
        "fullname": _validate_fullname,
        "network": validate_network,
        "model": _validate_model,
    }
    for field, validator in validators.items():
        try:
            config[field] = validator(answers.get(field, "" if field == "fullname" else None))
        except InstallConfigError as exc:
            errors.update(exc.errors)
    password, confirmation = answers.get("password"), answers.get("password_confirm")
    strength = password_check(password, answers.get("username"))
    if not strength["ok"]:
        errors["password"] = " ".join(strength["problems"])
    if not isinstance(confirmation, str) or confirmation != password:
        errors["password_confirm"] = "Подтверждение не совпадает с паролем."
    if errors:
        raise InstallConfigError(errors)
    config["password_hash"] = sha512_crypt(password, generate_salt() if salt is None else salt)
    return config


def redacted_config(cfg: dict) -> dict:
    result = deepcopy(cfg)
    if "password_hash" in result:
        result["password_hash"] = "***"
    return result


def serialize_config(cfg: dict) -> str:
    """Секретный JSON для live-системы; не использовать как запись лога."""
    return json.dumps(cfg, sort_keys=True, ensure_ascii=False, indent=2)


def render_target_files(cfg: dict) -> dict[str, str]:
    hostname = validate_hostname(cfg.get("hostname"))
    language = validate_locale(cfg.get("language"))
    timezone = validate_timezone(cfg.get("timezone"))
    return {
        "etc/hostname": f"{hostname}\n",
        "etc/hosts": f"127.0.0.1 localhost\n127.0.1.1 {hostname}\n::1 localhost\n",
        "etc/locale.conf": f"LANG={language}\n",
        "etc/timezone": f"{timezone}\n",
    }


def plan_account_steps(cfg: dict, *, target: str) -> list[dict]:
    path = PurePosixPath(target) if isinstance(target, str) else PurePosixPath()
    if not path.is_absolute() or len(path.parts) < 2 or ".." in path.parts or _has_controls(target):
        raise InstallConfigError({"target": "Цель должна быть абсолютным путём к корню установленной ОС, не / и без .."})
    timezone = validate_timezone(cfg.get("timezone"))
    username = validate_username(cfg.get("username"))
    fullname = _validate_fullname(cfg.get("fullname", ""))
    password_hash = cfg.get("password_hash")
    if not isinstance(password_hash, str) or not _PASSWORD_HASH.fullmatch(password_hash):
        raise InstallConfigError({"password_hash": "Ожидался хеш пароля в формате SHA-512 crypt."})

    useradd = ["chroot", target, "useradd", "-m", "-s", "/bin/sh", "-G", "wheel"]
    if fullname:
        useradd.extend(["-c", fullname])
    useradd.append(username)
    return [
        {"argv": ["ln", "-sf", f"/usr/share/zoneinfo/{timezone}", posixpath.join(target, "etc/localtime")], "stdin": None},
        {"argv": useradd, "stdin": None},
        {"argv": ["chroot", target, "chpasswd", "-e"], "stdin": f"{username}:{password_hash}\n"},
        {"argv": ["chroot", target, "passwd", "-l", "root"], "stdin": None},
    ]
