"""Модуль авторизации веб-чата ИИ-ОС, привязки к интерфейсу и rate limiting."""
from __future__ import annotations

import hashlib
import hmac

TOKEN_PATH = "/aios/etc/webchat.token"
COOKIE_NAME = "aios_session"

_PBKDF2_ITERATIONS = 100_000
_LOCAL_IPS = frozenset({"127.0.0.1", "::1"})


class AuthError(Exception):
    """Ошибка генерации, хранения или проверки учётных данных веб-чата."""


def _require_non_empty(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AuthError(f"Параметр {name} не должен быть пустым")
    return value


def generate_token(*, nbytes: int = 16, entropy: bytes) -> str:
    if isinstance(nbytes, bool) or not isinstance(nbytes, int) or not (8 <= nbytes <= 64):
        raise AuthError("Параметр nbytes должен быть в диапазоне 8..64")
    if not isinstance(entropy, (bytes, bytearray)) or len(entropy) != nbytes:
        raise AuthError(f"entropy должен быть байтовой последовательностью длиной ровно {nbytes}")
    return bytes(entropy).hex()


def hash_secret(secret: str, salt: str) -> str:
    _require_non_empty(secret, "secret")
    _require_non_empty(salt, "salt")
    return hashlib.pbkdf2_hmac(
        "sha256",
        secret.encode("utf-8"),
        salt.encode("utf-8"),
        _PBKDF2_ITERATIONS,
    ).hex()


def verify_secret(secret: str, salt: str, expected: str) -> bool:
    if not isinstance(expected, str) or not expected.strip():
        return False
    digest = hash_secret(secret, salt)
    return hmac.compare_digest(digest.lower(), expected.strip().lower())


def format_token_record(*, salt: str, digest: str) -> str:
    _require_non_empty(salt, "salt")
    _require_non_empty(digest, "digest")
    if "\n" in salt or "\r" in salt or "\n" in digest or "\r" in digest:
        raise AuthError("salt и digest не должны содержать переводы строк")
    return f"salt={salt}\ndigest={digest}\n"


def parse_token_record(text: str) -> dict:
    if not isinstance(text, str):
        raise AuthError("Содержимое файла токена должно быть строкой")
    data: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if "=" not in line:
            raise AuthError(f"Некорректная строка в файле токена: {line!r}")
        key, value = line.split("=", 1)
        data[key.strip()] = value.strip()
    if not data.get("salt") or not data.get("digest"):
        raise AuthError("В записи токена должны присутствовать непустые поля salt и digest")
    return {"salt": data["salt"], "digest": data["digest"]}


def first_boot_notice(token: str) -> str:
    _require_non_empty(token, "token")
    return (
        f"Первый запуск ИИ-ОС: одноразовый токен доступа к веб-чату (порт 9080): {token}\n"
        "Внимание: не передавайте и не светите этот токен в открытой сети и не сохраняйте в git."
    )


def parse_authorization(*, header: str, cookie: str) -> str | None:
    if isinstance(header, str):
        stripped = header.strip()
        if stripped.lower().startswith("bearer "):
            tok = stripped[7:].strip()
            if tok:
                return tok
    if isinstance(cookie, str) and cookie.strip():
        prefix = f"{COOKIE_NAME}="
        for chunk in cookie.split(";"):
            part = chunk.strip()
            if part.startswith(prefix):
                tok = part[len(prefix) :].strip()
                if tok:
                    return tok
    return None


def rate_limit(
    *,
    key: str,
    now: float,
    window: float,
    max_attempts: int,
    history: list[float],
) -> dict:
    _require_non_empty(key, "key")
    if isinstance(now, bool) or not isinstance(now, (int, float)):
        raise AuthError("now должен быть числом")
    if isinstance(window, bool) or not isinstance(window, (int, float)) or window <= 0:
        raise AuthError("window должен быть положительным числом")
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
        raise AuthError("max_attempts должен быть целым числом >= 1")
    if not isinstance(history, list):
        raise AuthError("history должен быть списком временных меток")

    cutoff = now - window
    recent = [ts for ts in history if cutoff < ts <= now]
    if len(recent) >= max_attempts:
        oldest = min(recent)
        retry_after = max((oldest + window) - now, 0.001)
        return {"allowed": False, "retry_after": retry_after}
    return {"allowed": True, "retry_after": 0}


def authorize_request(
    *,
    method: str,
    path: str,
    header: str = "",
    cookie: str = "",
    stored: dict,
    client_ip: str,
    bind_host: str,
    now: float,
    attempts: dict,
) -> dict:
    _require_non_empty(method, "method")
    _require_non_empty(path, "path")
    _require_non_empty(client_ip, "client_ip")
    _require_non_empty(bind_host, "bind_host")
    if not isinstance(stored, dict) or not stored.get("salt") or not stored.get("digest"):
        raise AuthError("stored должен содержать поля salt и digest")
    if not isinstance(attempts, dict):
        raise AuthError("attempts должен быть словарём")

    if bind_host == "127.0.0.1" and client_ip not in _LOCAL_IPS:
        return {
            "allowed": False,
            "status": 403,
            "reason": "Доступ к веб-чату разрешён только с локального интерфейса.",
        }

    if method.upper() == "GET" and path in {"/", "/login"}:
        return {
            "allowed": True,
            "status": 200,
            "reason": "Страница входа доступна без токена.",
        }

    ip_history = attempts.get(client_ip, [])
    rl = rate_limit(
        key=client_ip,
        now=now,
        window=60.0,
        max_attempts=10,
        history=ip_history,
    )
    if not rl["allowed"]:
        return {
            "allowed": False,
            "status": 429,
            "reason": f"Превышен лимит попыток авторизации, повторите через {rl['retry_after']:.1f} с.",
        }

    token = parse_authorization(header=header, cookie=cookie)
    if not token:
        return {
            "allowed": False,
            "status": 401,
            "reason": "Отсутствует токен авторизации.",
        }

    if not verify_secret(token, stored["salt"], stored["digest"]):
        return {
            "allowed": False,
            "status": 401,
            "reason": "Неверный токен авторизации.",
        }

    return {
        "allowed": True,
        "status": 200,
        "reason": "Авторизация успешна.",
    }
