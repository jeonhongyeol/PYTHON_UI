#!/usr/bin/env bash
set -euo pipefail

program_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
project_dir="$(cd -- "$program_dir/.." && pwd -P)"
# SITE_GUIDE is the web service directory, while its parent is the work root.
if [[ "$project_dir" == */SITE_GUIDE/web ]]; then
    project_dir="$(cd -- "$project_dir/../.." && pwd -P)"
elif [[ "${project_dir##*/}" == "SITE_GUIDE" ]]; then
    project_dir="$(cd -- "$project_dir/.." && pwd -P)"
fi
cd -- "$program_dir"

test_dir="$program_dir/.pynote/linux-test"
marker="$test_dir/.pynote-owned"
if [[ -L "$program_dir/.pynote" || -L "$test_dir" ]]; then
    printf '%s\n' '테스트 경로가 심볼릭 링크입니다. 실제 설치 폴더를 확인하세요.' >&2
    exit 1
fi
case "${1:-}" in
    --stop|--status)
        if [[ $# != 1 ]]; then exit 2; fi
        exec "${PYNOTE_PYTHON:-python3}" -B -X utf8 script/linux_background.py "$1" "$test_dir"
        ;;
esac
# Keep the lock for the lifetime of the server as well as during cleanup.
exec 9<"$program_dir/start_linux.sh"
if ! flock -n 9; then
    printf '%s\n' 'PyNote Linux 작업이 진행 중입니다. 실행을 종료한 뒤 다시 시도하세요.' >&2
    exit 1
fi

if [[ "${1:-}" == "--uninstall" ]]; then
    if [[ $# != 1 ]]; then exit 2; fi
    if [[ ! -e "$test_dir" ]]; then
        printf '%s\n' '삭제할 Linux 테스트 데이터가 없습니다.'
        exit
    fi
    if [[ ! -f "$marker" || -L "$marker" || "$(cat -- "$marker")" != "pynote-linux-test-v1" ]]; then
        printf '%s\n' '실행기가 만든 테스트 폴더인지 확인할 수 없어 삭제를 중단했습니다.' >&2
        exit 1
    fi
    rm -rf --one-file-system -- "$test_dir"
    printf 'Linux 테스트 파일 삭제 완료 · %s\n' "$test_dir"
    exit
fi

mode="${1:-}"
if [[ "$mode" == "--install" || "$mode" == "--background" ]]; then shift; fi
for arg in "$@"; do
    case "$arg" in
        --port=*|--port|--no-auto-learn|--apache-socket) ;;
        *[!0-9]*)
            printf '지원하지 않는 실행 옵션 · %s\n' "$arg" >&2
            exit 2 ;;
    esac
done
if [[ -e "$test_dir" ]]; then
    if [[ ! -f "$marker" || -L "$marker" || "$(cat -- "$marker")" != "pynote-linux-test-v1" ]]; then
        printf '%s\n' '기존 테스트 폴더의 소유 표시를 확인할 수 없습니다.' >&2
        exit 1
    fi
else
    mkdir -p -- "$test_dir"
    printf '%s\n' 'pynote-linux-test-v1' > "$marker"
fi
for folder in tmp cache state output venv; do
    if [[ -L "$test_dir/$folder" ]]; then
        printf '심볼릭 링크 경로는 사용할 수 없습니다 · %s\n' "$test_dir/$folder" >&2
        exit 1
    fi
done
mkdir -p -- "$test_dir/tmp" "$test_dir/cache"
export TMPDIR="$test_dir/tmp" XDG_CACHE_HOME="$test_dir/cache" PYTHONDONTWRITEBYTECODE=1

python_bin="${PYNOTE_PYTHON:-python3}"
if [[ "$mode" == "--install" ]]; then
    "$python_bin" -X utf8 script/windows_check.py
    "$python_bin" -m venv "$test_dir/venv"
    PATH="$test_dir/venv/bin:$PATH"
    pip_options=()
    if [[ -n "${PYNOTE_WHEELHOUSE:-}" ]]; then
        pip_options=(--no-index --find-links "$PYNOTE_WHEELHOUSE")
    fi
    "$test_dir/venv/bin/python" -m pip --isolated install --no-cache-dir --disable-pip-version-check --no-user -r requirements-dev.txt "${pip_options[@]}"
    "$test_dir/venv/bin/python" -X utf8 script/windows_check.py --smoke
    exit
fi
if [[ -x "$test_dir/venv/bin/python" && -z "${PYNOTE_PYTHON:-}" ]]; then
    python_bin="$test_dir/venv/bin/python"
    fi
python_bin="$(command -v -- "$python_bin")"
export PATH="$(dirname -- "$python_bin"):$PATH"
"$python_bin" -X utf8 script/windows_check.py --smoke
export PYNOTE_LINUX_LOW_RAM="${PYNOTE_LINUX_LOW_RAM:-1}"
server_command=("$python_bin" -X utf8 script/server.py
    --root "$project_dir" --output "$test_dir/output" --state "$test_dir/state" "$@")
if [[ "$mode" == "--background" ]]; then
    exec "$python_bin" -X utf8 script/linux_background.py "$mode" "$test_dir" "${server_command[@]}"
fi
exec "${server_command[@]}"
