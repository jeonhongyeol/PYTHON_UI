#!/usr/bin/env bash
set -euo pipefail

program_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
project_dir="$(cd -- "$program_dir/.." && pwd -P)"
cd -- "$program_dir"

# Keep Linux dependencies separate from any copied Windows environment.
venv_bin="$program_dir/.venv-linux/bin"
venv_python="$venv_bin/python"
if [[ "${1:-}" == "--install" ]]; then
    shift
    "${PYNOTE_PYTHON:-python3}" -X utf8 script/windows_check.py
    if [[ ! -x "$venv_python" ]]; then
        "${PYNOTE_PYTHON:-python3}" -m venv "$program_dir/.venv-linux"
    fi
    "$venv_python" -m pip install --disable-pip-version-check -r requirements-dev.txt "$@"
    PATH="$venv_bin:$PATH" "$venv_python" -X utf8 script/windows_check.py --smoke
    exit
fi

if [[ ! -x "$venv_python" ]]; then
    printf '%s\n' 'Linux 환경이 없습니다. 먼저 bash start_linux.sh --install 을 실행하세요.' >&2
    exit 1
fi

export PATH="$venv_bin:$PATH"
exec "$venv_python" -X utf8 script/server.py \
    --root "$project_dir" --output "$project_dir/../pynote-craweld" \
    --state "$program_dir/.pynote/linux-state" "$@"
