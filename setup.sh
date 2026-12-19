#!/usr/bin/env bash
set -euo pipefail

# Redirect only the CLI's input; Bash must finish reading the piped bootstrap.
run_cli() {
    if [[ ! -t 0 ]] && { true </dev/tty; } 2>/dev/null; then
        python3 "$@" </dev/tty
    else
        python3 "$@"
    fi
}
if (( EUID == 0 )); then
    echo 'Run Z0 OS as your desktop user.' >&2
    exit 1
fi
if ! command -v python3 >/dev/null; then
    echo 'Python 3 is required. Install it with your distribution package manager, then rerun.' >&2
    exit 1
fi
if [[ -n ${BASH_SOURCE[0]:-} && -f ${BASH_SOURCE[0]} ]]; then
    repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
    if [[ -f $repo/tools/setup.py ]]; then
        run_cli "$repo/tools/setup.py" "$@"
        exit $?
    fi
fi
repo=${XDG_CACHE_HOME:-$HOME/.cache}/z0-os/source
mkdir -p "$(dirname "$repo")"
staging=$(mktemp -d "$(dirname "$repo")/.source.XXXXXXXX")
trap 'rm -rf -- "$staging"' EXIT
curl -fsSL --retry 2 https://github.com/falcon-Z/z0-os/archive/refs/heads/main.tar.gz | tar -xz -C "$staging" --strip-components=1
if [[ ! -f $staging/tools/setup.py ]]; then
    echo 'The downloaded source does not contain the setup CLI.' >&2
    exit 1
fi
# A uniquely named checkout keeps concurrent launches and failed downloads independent.
run_cli "$staging/tools/setup.py" "$@"
