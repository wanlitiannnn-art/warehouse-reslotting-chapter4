#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
exec "${CHAPTER4_PYTHON:-python3}" -B src/chapter4.py "$@"
