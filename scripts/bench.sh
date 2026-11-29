#!/usr/bin/env bash
set -euo pipefail

if (( $# < 1 || $# > 2 )); then
    printf 'Использование: %s MODEL_PATH [OUT_JSON]\n' "$0" >&2
    exit 2
fi

# Берём argv из того же планировщика, что и Python API, без shell/eval.
exec python3 -B - "$(cd "$(dirname -- "$0")/.." && pwd)" "$@" <<'PY'
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from aios.perf_llm import PerfError, plan_bench

try:
    argv = plan_bench(model_path=sys.argv[2], threads=min(os.cpu_count() or 1, 32))
    if len(sys.argv) == 3:
        result = subprocess.run(argv, check=False)
    else:
        dest = Path(sys.argv[3])
        parent = dest.parent.resolve(strict=True)
        if parent.parts[1:2] in {('sys',), ('proc',), ('dev',)}:
            raise PerfError('Результат можно сохранить только в обычный файл, вне служебных томов.')
        with (parent / dest.name).open('xb') as stream:
            result = subprocess.run(argv, stdout=stream, check=False)
except (OSError, PerfError, RuntimeError) as exc:
    print(f'Не удалось запустить бенчмарк: {exc}', file=sys.stderr)
    raise SystemExit(2)
raise SystemExit(result.returncode if result.returncode >= 0 else 128 - result.returncode)
PY
