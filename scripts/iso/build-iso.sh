#!/usr/bin/env bash
set -euo pipefail

# Планировщик ISO (aios/iso_build.py). Разбор флагов (включая --dry-run) — в Python.
REPO="$(cd "$(dirname -- "$0")/../.." && pwd)"
PYTHONPATH="$REPO${PYTHONPATH:+:$PYTHONPATH}" exec python3 -m aios.iso_build run "$@"
