"""Пакет системных модулей ИИ-ОС.


"""

from aios.config import ConfigError, load_config
from aios.hwprobe import (
    OFFICIAL_GGUF_BYTES,
    format_report,
    parse_memtotal_bytes,
    recommend_quants,
)
from aios.engine import (
    LauncherError,
    build_llama_server_cmd,
    is_models_payload_healthy,
    model_path,
    openai_v1_base,
)
from aios.snapshots import (
    build_snapshot_commands,
    grub_rootflags,
    parse_subvolume_list,
    should_block_mutation,
    snapshot_name,
)
from aios.daemon.policy import (
    LAB_ONLY_TOOLS,
    SAFE_TOOLS,
    classify_tool,
    plan_action,
)
from aios.chat import (
    DEFAULT_TEMPERATURE,
    DEFAULT_TOP_P,
    ChatError,
    append_turn,
    build_chat_request,
    format_tty,
    new_history,
    parse_assistant_message,
)
from aios.qemulab import LabError, assert_lab_isolation, build_qemu_lab_cmd
from aios.qemulab import LAB_ONLY_TOOLS as QEMU_LAB_ONLY_TOOLS

__all__ = [
    "ConfigError",
    "load_config",
    "OFFICIAL_GGUF_BYTES",
    "format_report",
    "parse_memtotal_bytes",
    "recommend_quants",
    "LauncherError",
    "build_llama_server_cmd",
    "is_models_payload_healthy",
    "model_path",
    "openai_v1_base",
    "build_snapshot_commands",
    "grub_rootflags",
    "parse_subvolume_list",
    "should_block_mutation",
    "snapshot_name",
    "LAB_ONLY_TOOLS",
    "SAFE_TOOLS",
    "classify_tool",
    "plan_action",
    "DEFAULT_TEMPERATURE",
    "DEFAULT_TOP_P",
    "ChatError",
    "append_turn",
    "build_chat_request",
    "format_tty",
    "new_history",
    "parse_assistant_message",
    "LabError",
    "assert_lab_isolation",
    "build_qemu_lab_cmd",
    "QEMU_LAB_ONLY_TOOLS",
]
