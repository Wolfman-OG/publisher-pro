#!/bin/sh
# Publisher Pro @VERSION@ for @FAMILY@: the complete installer. It installs the app,
# PostgreSQL and the system libraries from inside this file; nothing is downloaded.
# Run it with:   sudo sh @NAME@
#
# Copyright (c) 2026 O'niel Cole <oniel_cole@yahoo.com> (https://github.com/Wolfman-OG/publisher-pro)
set -eu

say() { echo "publisher-pro: $*"; }
fail() { say "ERROR: $*" >&2; exit 1; }

if [ "$(id -u)" -ne 0 ]; then
    command -v sudo >/dev/null 2>&1 || fail "Run this as root."
    exec sudo sh "$0" "$@"
fi

base=$(. /etc/os-release; echo "${UBUNTU_CODENAME:-${DEBIAN_CODENAME:-${VERSION_CODENAME:-}}}")
[ "$base" = "@CODENAME@" ] || fail "This file is for @FAMILY@. Download the one for your version of Linux Mint."
[ "$(dpkg --print-architecture)" = amd64 ] || fail "Publisher Pro needs a 64-bit (amd64) computer."

work=$(mktemp -d /var/tmp/publisher-pro-install.XXXXXX)
trap 'rm -rf "$work"' EXIT
chmod 755 "$work"    # apt reads the packages as its own unprivileged account

say "Unpacking..."
start=$(awk '/^__PACKAGES__$/ { print NR + 1; exit }' "$0")
tail -n +"$start" "$0" | tar -x -C "$work"
mkdir -p "$work/lists/partial"
echo "deb [trusted=yes] file:$work ./" > "$work/sources.list"

# apt sees only the packages in this file, and installs just the ones this computer lacks.
offline_apt() {
    apt-get -o Dir::Etc::SourceList="$work/sources.list" -o Dir::Etc::SourceParts=- \
        -o Dir::State::Lists="$work/lists" -o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache= \
        -o APT::Install-Recommends=false "$@"
}
offline_apt -qq update
# --no-remove: never take anything off the computer to make room.
offline_apt install -y --no-remove --reinstall publisher-pro zenity || fail "Nothing was installed. \
This computer's software doesn't match this installer. Install the updates in Update Manager and try again, \
or install the ordinary .deb, which downloads what it needs."
say "Done. Open \"Publisher Pro\" from the menu."
exit 0
__PACKAGES__
