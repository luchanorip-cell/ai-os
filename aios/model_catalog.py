"""Каталог GGUF и планы выбора/установки, не обращающиеся к диску или сети."""

GIB = 1024 ** 3
NEXT_ID = "qwen3-next-80b-a3b"
SMALL_ID = "qwen3-8b"

MODELS: dict[str, dict] = {
    NEXT_ID: {
        "id": NEXT_ID,
        "title": "Qwen3-Next-80B-A3B Instruct",
        "repo": "Qwen/Qwen3-Next-80B-A3B-Instruct-GGUF",
        "filename": "Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf",
        "quant": "Q4_K_M",
        "bytes": 48410988384,
        "sha256": "d103b2733ec1012a52d01edda66b7e5c24ae50508c9f99f5297ea459ef3c061a",
        "kind": "moe",
        "license": "Apache-2.0",
    },
    # Плотная модель того же семейства: один GGUF, без выгрузки экспертов MoE.
    SMALL_ID: {
        "id": SMALL_ID,
        "title": "Qwen3-8B",
        "repo": "Qwen/Qwen3-8B-GGUF",
        "filename": "Qwen3-8B-Q4_K_M.gguf",
        "quant": "Q4_K_M",
        "bytes": 5027783488,
        "sha256": "d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785",
        "kind": "dense",
        "license": "Apache-2.0",
    },
}

MODELS_POLICY: dict[str, int] = {
    "next_min_ram_bytes": 32 * GIB,
    "next_min_ram_with_gpu_bytes": 16 * GIB,
    "next_min_vram_bytes": 12 * GIB,
    "next_min_threads": 8,
    "next_min_free_bytes": MODELS[NEXT_ID]["bytes"] + 16 * GIB,
    "small_min_ram_bytes": 6 * GIB,
    "small_min_free_bytes": MODELS[SMALL_ID]["bytes"] + 8 * GIB,
}

_ISO_MODELS = {"full": (NEXT_ID, SMALL_ID), "lite": (SMALL_ID,)}
_PROFILE_NUMBERS = ("ram_bytes", "vram_bytes", "cpu_threads", "disk_free_bytes")
_PROFILE_FLAGS = ("avx2", "avx512")


class CatalogError(Exception):
    """Недопустимый профиль, модель, вариант ISO или объём данных."""


def _model(model_id: str) -> dict:
    if not isinstance(model_id, str) or model_id not in MODELS:
        raise CatalogError(f"Неизвестная модель: {model_id!r}.")
    return MODELS[model_id]


def _included_models(variant: str) -> tuple[str, ...]:
    if not isinstance(variant, str) or variant not in _ISO_MODELS:
        raise CatalogError(f"Неизвестный вариант ISO: {variant!r}.")
    return _ISO_MODELS[variant]


def _is_size(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def hf_url(model_id: str) -> str:
    model = _model(model_id)
    return f"https://huggingface.co/{model['repo']}/resolve/main/{model['filename']}"


def validate_profile(profile: dict) -> dict:
    if not isinstance(profile, dict):
        raise CatalogError("Профиль оборудования должен быть словарём.")
    for field in (*_PROFILE_NUMBERS, *_PROFILE_FLAGS):
        if field not in profile:
            raise CatalogError(f"В профиле оборудования нет поля {field}.")
    for field in _PROFILE_NUMBERS:
        if not _is_size(profile[field]):
            raise CatalogError(f"Поле {field} должно быть неотрицательным целым числом.")
    for field in _PROFILE_FLAGS:
        if not isinstance(profile[field], bool):
            raise CatalogError(f"Поле {field} должно быть логическим.")
    return profile.copy()


def _has_avx(profile: dict) -> bool:
    return profile["avx2"] or profile["avx512"]


def _next_shortfalls(profile: dict) -> list[str]:
    policy = MODELS_POLICY
    ram, vram = profile["ram_bytes"], profile["vram_bytes"]
    min_ram = policy["next_min_ram_bytes"]
    min_gpu_ram = policy["next_min_ram_with_gpu_bytes"]
    min_vram = policy["next_min_vram_bytes"]
    min_threads = policy["next_min_threads"]
    min_free = policy["next_min_free_bytes"]

    missing = []
    if not _has_avx(profile):
        missing.append("Процессор не поддерживает ни AVX2, ни AVX-512.")
    if profile["cpu_threads"] < min_threads:
        missing.append(f"Требуется не менее {min_threads} потоков процессора.")
    if profile["disk_free_bytes"] < min_free:
        missing.append(f"Для автовыбора нужно не менее {min_free} байт на диске с учётом запаса.")
    if not (ram >= min_ram or (ram >= min_gpu_ram and vram >= min_vram)):
        missing.append(
            f"Нужно не менее {min_ram // GIB} ГиБ RAM или "
            f"{min_gpu_ram // GIB} ГиБ RAM с {min_vram // GIB} ГиБ VRAM."
        )
    return missing


def _small_shortfalls(profile: dict) -> list[str]:
    min_ram = MODELS_POLICY["small_min_ram_bytes"]
    min_free = MODELS_POLICY["small_min_free_bytes"]
    missing = []
    if profile["ram_bytes"] < min_ram:
        missing.append(f"Для Qwen3-8B нужно не менее {min_ram // GIB} ГиБ RAM.")
    if profile["disk_free_bytes"] < min_free:
        missing.append(f"Для автовыбора Qwen3-8B нужно {min_free} байт на диске с учётом запаса.")
    return missing


def _small_speed_warnings(profile: dict) -> list[str]:
    if _has_avx(profile):
        return []
    return ["Без AVX2 и AVX-512 Qwen3-8B может работать медленно."]


def select_default_model(profile: dict, *, override: str | None = None) -> dict:
    profile = validate_profile(profile)
    if override == "custom":
        return {"model_id": None, "source": "override",
                "reasons": ["Пользователь выбрал внешний API."], "warnings": []}
    if override is not None:
        model = _model(override)
        if profile["disk_free_bytes"] < model["bytes"]:
            raise CatalogError(f"Недостаточно места для файла {model['title']} ({model['bytes']} байт).")
        warnings = (_next_shortfalls(profile) if override == NEXT_ID
                    else _small_shortfalls(profile) + _small_speed_warnings(profile))
        return {"model_id": override, "source": "override",
                "reasons": [f"Пользователь выбрал {model['title']} вручную."], "warnings": warnings}

    next_shortfalls = _next_shortfalls(profile)
    if not next_shortfalls:
        return {"model_id": NEXT_ID, "source": "auto",
                "reasons": ["Оборудование и место на диске соответствуют требованиям Qwen3-Next."],
                "warnings": []}
    small_shortfalls = _small_shortfalls(profile)
    if not small_shortfalls:
        return {"model_id": SMALL_ID, "source": "auto",
                "reasons": ["Выбрана Qwen3-8B: ресурсы не достигли порогов для Qwen3-Next.",
                            *next_shortfalls],
                "warnings": _small_speed_warnings(profile)}
    return {"model_id": None, "source": "auto",
            "reasons": ["Для локальной модели не хватает ресурсов. Подключите внешний API.",
                        *small_shortfalls],
            "warnings": []}


def plan_iso_variant(variant: str, *, base_bytes: int) -> dict:
    include = _included_models(variant)
    if not _is_size(base_bytes) or base_bytes == 0:
        raise CatalogError("Размер основы ISO должен быть положительным целым числом.")
    sizes = [MODELS[model_id]["bytes"] for model_id in include]
    return {"variant": variant, "include": list(include),
            "post_install_download": [model_id for model_id in MODELS if model_id not in include],
            "total_bytes": base_bytes + sum(sizes),
            "needs_iso_level3": any(size >= 4 * GIB for size in sizes)}


def plan_model_install(*, selected: str | None, variant: str, free_bytes: int) -> dict:
    include = _included_models(variant)
    if not _is_size(free_bytes):
        raise CatalogError("Свободное место должно быть неотрицательным целым числом байт.")
    if selected is None:
        return {"action": "none", "model_id": None, "bytes": 0, "ok": True,
                "reason": "Локальная модель не выбрана; используйте внешний API."}

    model = _model(selected)
    copy_from_iso = selected in include
    size = model["bytes"]
    ok = free_bytes >= size
    if not ok:
        reason = f"Недостаточно места для {model['title']}: требуется {size} байт."
    elif copy_from_iso:
        reason = f"Скопировать {model['title']} из ISO."
    else:
        reason = f"Скачать {model['title']}: модель не включена в ISO."
    result = {"action": "copy" if copy_from_iso else "download", "model_id": selected,
              "bytes": size, "ok": ok, "reason": reason}
    if not copy_from_iso:
        result["url"] = hf_url(selected)
    return result
