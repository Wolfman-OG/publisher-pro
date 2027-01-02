#!/usr/bin/env bash
# Builds the self-contained Linux .deb (Linux counterpart of build.ps1). Like the
# Windows installer it carries everything: the app, its own Python, its own
# PostgreSQL and the few libraries a Mint desktop may lack. Nothing is downloaded
# when it is installed.
#
#   scripts/build_linux.sh     build dist/*.deb (tests are run separately: pytest)
#
# Needs Docker and internet access. The work is done in Ubuntu 22.04, the base of
# Mint 21 and the oldest supported, so that the result also runs on Mint 22 and LMDE 7.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ "${IN_BUILD_CONTAINER:-0}" != 1 ]; then
    exec docker run --rm -e IN_BUILD_CONTAINER=1 -e HOST_OWNER="$(id -u):$(id -g)" \
        -v "$ROOT:/src" -w /src ubuntu:22.04 scripts/build_linux.sh
fi

PG_MAJOR=17
PYTHON_VERSION=3.12.16
UV_VERSION=0.14.0
APP=/opt/publisher-pro          # built at its installed path, so nothing needs relocating
PG=$APP/pgsql
export DEBIAN_FRONTEND=noninteractive
cd "$ROOT"

echo "== Build tools and PostgreSQL $PG_MAJOR"
apt-get update -q
apt-get install -y -q curl ca-certificates patchelf dpkg-dev python3 python3-venv postgresql-common \
    libegl1 libgl1 libfontconfig1 libdbus-1-3 libglib2.0-0 libxkbcommon0
echo "create_main_cluster = false" >> /etc/postgresql-common/createcluster.conf
/usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y
apt-get install -y -q "postgresql-$PG_MAJOR" "postgresql-client-$PG_MAJOR"
QT_PACKAGES="libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0
             libxcb-util1 libxcb-xinerama0 libxcb-xkb1 libxkbcommon-x11-0"
# shellcheck disable=SC2086
apt-get install -y -q $QT_PACKAGES

rm -rf "$APP" build/app_wheel .cache/wheels
mkdir -p "$APP" .cache/wheels

echo "== Python $PYTHON_VERSION"
python3 -m venv /tmp/uv
/tmp/uv/bin/pip install -q "uv==$UV_VERSION"
UV_PYTHON_INSTALL_DIR=/tmp/pys /tmp/uv/bin/uv python install "$PYTHON_VERSION"
cp -a /tmp/pys/cpython-"$PYTHON_VERSION"-*/. "$APP/python"
PY=$APP/python/bin/python3
find "$APP/python" -name EXTERNALLY-MANAGED -delete

echo "== Python libraries"
"$PY" -m pip install -q "setuptools" "wheel"
"$PY" -m pip wheel -q --no-deps -w build/app_wheel .
"$PY" -m pip download -q --only-binary=:all: -r requirements.txt -d .cache/wheels
cp LICENSE_AGREEMENT.txt client/legal/LICENSE_AGREEMENT.txt
"$PY" scripts/third_party_notices.py .cache/wheels
rm -rf build/app_wheel      # again, so the wheel carries the up-to-date notices
"$PY" -m pip wheel -q --no-deps -w build/app_wheel .
"$PY" -m pip install -q --no-index --find-links .cache/wheels -r requirements.txt build/app_wheel/*.whl
"$PY" -c 'import server, client, PySide6.QtWidgets'

echo "== PostgreSQL"
mkdir -p "$PG/usr/lib/postgresql/$PG_MAJOR" "$PG/usr/share/postgresql/$PG_MAJOR" "$PG/libs" "$APP/lib"
cp -a "/usr/lib/postgresql/$PG_MAJOR/bin" "/usr/lib/postgresql/$PG_MAJOR/lib" "$PG/usr/lib/postgresql/$PG_MAJOR/"
cp -aL "/usr/share/postgresql/$PG_MAJOR/." "$PG/usr/share/postgresql/$PG_MAJOR/"
rm -rf "$PG/usr/lib/postgresql/$PG_MAJOR/lib/bitcode" "$PG/usr/lib/postgresql/$PG_MAJOR/lib"/llvmjit*

# The libraries PostgreSQL needs, except the ones every Mint has (same name on 21, 22 and LMDE 7).
SYSTEM='^(ld-linux.*|libc|libm|libdl|libpthread|librt|libresolv|libgcc_s|libstdc\+\+|libssl|libcrypto|libz|libzstd|liblz4|liblzma|libpam|libaudit|libcap|libcap-ng|libsystemd|libselinux|libpcre2-8|libgcrypt|libgpg-error|libuuid|libgssapi_krb5|libkrb5|libk5crypto|libkrb5support|libcom_err|libkeyutils|libtinfo|libreadline)\.so'
find "$PG/usr/lib/postgresql/$PG_MAJOR" -type f \( -perm -u+x -o -name '*.so*' \) -print0 |
    { xargs -0 -n1 ldd 2>/dev/null || true; } | awk '$2 == "=>" && $3 ~ /^\// { print $3 }' | sort -u |
    while read -r lib; do
        name=$(basename "$lib")
        echo "$name" | grep -qE "$SYSTEM" || cp -L "$lib" "$PG/libs/$name"
    done
find "$PG" -type f -print0 | while IFS= read -r -d '' f; do
    if head -c4 "$f" | grep -q ELF; then
        patchelf --force-rpath --set-rpath "$PG/libs" "$f"
    fi
done
"$PG/usr/lib/postgresql/$PG_MAJOR/bin/postgres" --version

echo "== Libraries for the desktop app"
for pkg in $QT_PACKAGES; do
    dpkg -L "$pkg" | grep -E '\.so\.[0-9]+$' | while read -r so; do cp -L "$so" "$APP/lib/"; done
done

echo "== Licences of the bundled programs and libraries"
DOCS=build/third-party
rm -rf "$DOCS" && mkdir -p "$DOCS"
{
    echo "postgresql-$PG_MAJOR"
    for f in "$PG"/libs/* "$APP"/lib/*; do
        dpkg -S "*/$(basename "$f")" 2>/dev/null | head -n 1 | cut -d: -f1 || true
    done
    for pkg in $QT_PACKAGES; do echo "$pkg"; done
} | sort -u | while read -r pkg; do
    if [ -f "/usr/share/doc/$pkg/copyright" ]; then cp "/usr/share/doc/$pkg/copyright" "$DOCS/$pkg.copyright"; fi
done

echo "== Building the .deb"
installer/linux/build_deb.sh "$ROOT/dist"
chown -R "$HOST_OWNER" dist build .cache client/legal
