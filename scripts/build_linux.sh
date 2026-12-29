#!/usr/bin/env bash
# Tests, packages and builds the Linux Mint .deb (Linux counterpart of build.ps1).
#
#   scripts/build_linux.sh              run tests, then build dist/*.deb
#   SKIP_TESTS=1 scripts/build_linux.sh build without running tests
#
# Needs: python3 (3.10+) with pip, dpkg-deb, and internet access to PyPI.
# Tests also need a local PostgreSQL (see tests/conftest.py).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ "${SKIP_TESTS:-0}" != 1 ]; then
    echo "== Running tests"
    python3 -m pytest
fi

echo "== Building the app wheel"
rm -rf build/app_wheel
python3 -m pip wheel --quiet --no-deps -w build/app_wheel .
APP_WHEEL=$(ls build/app_wheel/publisher_pro-*.whl)

echo "== Fetching library wheels"
scripts/fetch_wheels.sh "$ROOT/.cache/wheels" "$ROOT/$APP_WHEEL"

echo "== Third-party notices"
cp LICENSE_AGREEMENT.txt client/legal/LICENSE_AGREEMENT.txt
python3 scripts/third_party_notices.py "$ROOT/.cache/wheels"
rm -rf build/app_wheel    # again, so the wheel carries the up-to-date notices
python3 -m pip wheel --quiet --no-deps -w build/app_wheel .
APP_WHEEL=$(ls build/app_wheel/publisher_pro-*.whl)

echo "== Building the .deb"
installer/linux/build_deb.sh "$APP_WHEEL" "$ROOT/.cache/wheels" "$ROOT/dist"
