#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
PYTHON_BIN="${PYTHON_BIN:-python3}"
if [[ $# -eq 0 ]]; then
  printf '1: 环境检查  2: 小规模冒烟  3: 正式全量实验\n'
  read -r -p '选择 1/2/3: ' choice
  case "$choice" in
    1) set -- --mode check;;
    2) set -- --mode smoke;;
    3) set -- --mode full;;
    *) printf '已取消\n'; exit 1;;
  esac
fi
"$PYTHON_BIN" -u local_runner.py "$@"
