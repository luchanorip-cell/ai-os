from __future__ import annotations

from typing import Any, Callable


class UpdateError(Exception):
    """Ошибка конфигурации или процесса автообновления ИИ-ОС."""


ALLOWED_MODES = frozenset({"auto", "notify", "off"})
DEFAULT_REMOTE = "https://github.com/luchanorip-cell/ai-os.git"
DEFAULT_BRANCH = "main"


def _require_non_empty_str(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise UpdateError(f"Поле {name} должно быть непустой строкой")
    return value


def normalize_remote(url: str) -> str:
    if not isinstance(url, str):
        raise UpdateError("URL remote должен быть строкой")
    cleaned = url.strip().rstrip("/")
    if cleaned.lower().endswith(".git"):
        cleaned = cleaned[:-4]
    cleaned = cleaned.rstrip("/")
    if not cleaned:
        raise UpdateError("URL remote не может быть пустым")
    return cleaned


def parse_update_config(cfg: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(cfg, dict) or "update" not in cfg or not isinstance(cfg["update"], dict):
        raise UpdateError("Секция 'update' обязательна и должна быть словарём")

    raw = cfg["update"]
    mode = raw.get("mode", "off")
    if mode not in ALLOWED_MODES:
        raise UpdateError(f"Неизвестный режим обновления: {mode!r}")

    remote_url = raw.get("remote_url", DEFAULT_REMOTE)
    branch = raw.get("branch", DEFAULT_BRANCH)
    pinned_remote = raw.get("pinned_remote", remote_url)
    require_signature = raw.get("require_signature", False)

    if not isinstance(remote_url, str):
        raise UpdateError("remote_url должен быть строкой")
    if not isinstance(branch, str) or not branch.strip():
        raise UpdateError("branch должен быть непустой строкой")
    if not isinstance(pinned_remote, str):
        raise UpdateError("pinned_remote должен быть строкой")
    if not isinstance(require_signature, bool):
        raise UpdateError("require_signature должен иметь тип bool")

    if mode != "off" and not remote_url.strip():
        raise UpdateError("remote_url не может быть пустым при активном режиме обновления")

    return {
        "mode": mode,
        "remote_url": remote_url,
        "branch": branch,
        "pinned_remote": pinned_remote,
        "require_signature": require_signature,
    }


def is_trusted_source(*, remote_url: str, pinned_remote: str, signature_ok: bool | None) -> bool:
    if normalize_remote(remote_url) != normalize_remote(pinned_remote):
        return False
    if signature_ok is False:
        return False
    return True


def decide(*, mode: str, current_sha: str, fetched_sha: str, trusted: bool) -> dict[str, str]:
    if mode not in ALLOWED_MODES:
        raise UpdateError(f"Неизвестный режим обновления: {mode!r}")
    _require_non_empty_str(current_sha, "current_sha")
    _require_non_empty_str(fetched_sha, "fetched_sha")

    if mode == "off":
        return {"action": "noop", "reason": "Автообновление отключено (mode=off)."}
    if current_sha == fetched_sha:
        return {"action": "noop", "reason": "Установлена актуальная версия."}
    if not trusted:
        return {"action": "reject", "reason": "Источник обновления не прошёл проверку доверия."}
    if mode == "notify":
        return {"action": "notify", "reason": "Доступно новое обновление (режим уведомления)."}
    return {"action": "apply", "reason": "Доступно доверенное обновление для применения."}


def plan_snapshot(*, subvolume: str, snapshot_dir: str, name: str) -> list[list[str]]:
    _require_non_empty_str(subvolume, "subvolume")
    _require_non_empty_str(snapshot_dir, "snapshot_dir")
    _require_non_empty_str(name, "name")
    return [
        ["mkdir", "-p", snapshot_dir],
        ["btrfs", "subvolume", "snapshot", "-r", subvolume, f"{snapshot_dir.rstrip('/')}/{name}"],
    ]


def plan_apply_commands(*, work_tree: str, remote_url: str, branch: str, sha: str) -> list[list[str]]:
    _require_non_empty_str(work_tree, "work_tree")
    _require_non_empty_str(remote_url, "remote_url")
    _require_non_empty_str(branch, "branch")
    _require_non_empty_str(sha, "sha")
    return [
        ["git", "-C", work_tree, "fetch", remote_url, branch],
        ["git", "-C", work_tree, "reset", "--hard", sha],
    ]


def plan_rollback(*, snapshot_path: str, subvolume: str) -> list[list[str]]:
    _require_non_empty_str(snapshot_path, "snapshot_path")
    _require_non_empty_str(subvolume, "subvolume")
    return [
        ["btrfs", "subvolume", "snapshot", snapshot_path, subvolume],
    ]


def format_journal_entry(*, event: str, sha: str, reason: str) -> dict[str, str]:
    _require_non_empty_str(event, "event")
    _require_non_empty_str(sha, "sha")
    _require_non_empty_str(reason, "reason")
    return {"event": event, "sha": sha, "reason": reason}


def run_update(
    *,
    mode: str,
    current_sha: str,
    fetched_sha: str,
    trusted: bool,
    snapshot_ok: bool,
    healthcheck: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    decision = decide(mode=mode, current_sha=current_sha, fetched_sha=fetched_sha, trusted=trusted)
    action = decision["action"]
    reason = decision["reason"]

    if action != "apply":
        return {
            "action": action,
            "status": action,
            "rolled_back": False,
            "journal": [format_journal_entry(event=action, sha=fetched_sha, reason=reason)],
            "reason": reason,
        }

    if not snapshot_ok:
        blocked_reason = "Обновление заблокировано: не создан обязательный снимок btrfs."
        return {
            "action": "blocked",
            "status": "blocked",
            "rolled_back": False,
            "journal": [format_journal_entry(event="blocked", sha=fetched_sha, reason=blocked_reason)],
            "reason": blocked_reason,
        }

    healthy = False
    try:
        hc_result = healthcheck()
        healthy = isinstance(hc_result, dict) and hc_result.get("ok") is True
    except Exception:
        healthy = False

    if healthy:
        ok_reason = "Обновление успешно применено и прошло проверку здоровья."
        return {
            "action": "apply",
            "status": "applied",
            "rolled_back": False,
            "journal": [format_journal_entry(event="applied", sha=fetched_sha, reason=ok_reason)],
            "reason": ok_reason,
        }

    rb_reason = "Проверка здоровья после обновления не пройдена, выполнен откат на снимок."
    return {
        "action": "apply",
        "status": "rolled_back",
        "rolled_back": True,
        "journal": [format_journal_entry(event="rolled_back", sha=fetched_sha, reason=rb_reason)],
        "reason": rb_reason,
    }


def render_update_service(*, config_path: str = "/etc/aios.yaml") -> str:
    _require_non_empty_str(config_path, "config_path")
    return "\n".join(
        [
            "[Unit]",
            "Description=AIOS Auto-Update Service",
            "After=network-online.target",
            "",
            "[Service]",
            "Type=oneshot",
            f"ExecStart=/usr/bin/aios-update --config {config_path}",
            "",
            "[Install]",
            "WantedBy=multi-user.target",
            "",
        ]
    )


def render_update_timer(*, on_calendar: str = "hourly") -> str:
    _require_non_empty_str(on_calendar, "on_calendar")
    return "\n".join(
        [
            "[Unit]",
            "Description=AIOS Auto-Update Timer",
            "",
            "[Timer]",
            f"OnCalendar={on_calendar}",
            "Persistent=true",
            "",
            "[Install]",
            "WantedBy=timers.target",
            "",
        ]
    )
