#!/usr/bin/env bash
# Downloads the pinned Python libraries as pre-built wheels for every Python
# version found on supported Linux Mint releases, so the .deb can install
# them without internet access. (Linux counterpart of fetch_redist.ps1.)
#
#   Mint 21.x -> Python 3.10   Mint 22.x -> 3.12   LMDE 7 -> 3.13
#   3.11 and 3.14 are included for Debian-based variants and the next Mint.
#
# Usage: scripts/fetch_wheels.sh OUTPUT_DIR [APP_WHEEL]
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:?usage: fetch_wheels.sh OUTPUT_DIR [APP_WHEEL]}"
APP_WHEEL="${2:-}"
PYTHON_VERSIONS="${PYTHON_VERSIONS:-3.10 3.11 3.12 3.13 3.14}"
PIP_VERSION="${PIP_VERSION:-26.3.1}"

# Oldest glibc we support is 2.35 (Mint 21), so accept wheels built for 2.34 or older.
PLATFORMS=(manylinux_2_34_x86_64 manylinux_2_28_x86_64 manylinux_2_17_x86_64 manylinux2014_x86_64)
PLATFORM_ARGS=()
for p in "${PLATFORMS[@]}"; do PLATFORM_ARGS+=(--platform "$p"); done

rm -rf "$OUT"
mkdir -p "$OUT"

for v in $PYTHON_VERSIONS; do
    echo "== Wheels for Python $v"
    # Requirements with conditions (e.g. pillow; python_version >= "3.11") are worked out for the
    # target Python here, because pip would judge them by the Python running it.
    REQS="$(mktemp)"
    python3 - "$ROOT/requirements.txt" "$v" > "$REQS" <<'PY'
import sys
from packaging.requirements import Requirement
path, version = sys.argv[1], sys.argv[2]
env = {"python_version": version, "python_full_version": version + ".0", "sys_platform": "linux",
       "platform_system": "Linux", "platform_machine": "x86_64", "implementation_name": "cpython",
       "platform_python_implementation": "CPython", "os_name": "posix"}
for line in open(path):
    line = line.split("#", 1)[0].strip()
    if not line:
        continue
    req = Requirement(line)
    if req.marker is None or req.marker.evaluate(env):
        req.marker = None
        print(req)
PY
    if python3 -m pip download --quiet --disable-pip-version-check \
        -r "$REQS" -d "$OUT" \
        --only-binary=:all: --implementation cp --python-version "$v" \
        "${PLATFORM_ARGS[@]}"; then
        touch "$OUT/py$v.ok"   # marks this Python version as supported
    else
        echo "   WARNING: Python $v skipped (some libraries have no wheel for it)" >&2
    fi
    rm -f "$REQS"
done

# pip picks conditional dependencies (e.g. tomli for Python < 3.11) using the
# Python running pip, not the target. Walk each target's dependency tree
# properly and fetch anything that was skipped, then verify.
SUPPORTED=$(ls "$OUT" | sed -n 's/^py\(.*\)\.ok$/\1/p' | sort -V | tr '\n' ' ')
APP_ARGS=()
[ -n "$APP_WHEEL" ] && APP_ARGS=(--app-wheel "$APP_WHEEL")
echo "== Completing version-specific dependencies"
python3 "$ROOT/scripts/complete_wheels.py" "$OUT" "$ROOT/requirements.txt" $SUPPORTED "${APP_ARGS[@]}"

echo "== pip $PIP_VERSION (used to install the wheels)"
python3 -m pip download --quiet --disable-pip-version-check --no-deps \
    --only-binary=:all: -d "$OUT" "pip==$PIP_VERSION"

# Refuse wheels that need a newer glibc than Mint 21 has.
bad=$(ls "$OUT"/*.whl | grep -E 'manylinux_2_(3[5-9]|[4-9][0-9])' || true)
if [ -n "$bad" ]; then
    echo "ERROR: these wheels need glibc newer than 2.34:" >&2
    echo "$bad" >&2
    exit 1
fi

for required in 3.10 3.12 3.13; do
    [ -f "$OUT/py$required.ok" ] || { echo "ERROR: Python $required is required (Mint 21/22, LMDE 7)" >&2; exit 1; }
done

(cd "$OUT" && sha256sum *.whl > SHA256SUMS)
echo "Wheels: $(ls "$OUT"/*.whl | wc -l) files, $(du -sh "$OUT" | cut -f1)"
