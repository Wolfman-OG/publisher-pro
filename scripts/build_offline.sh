#!/bin/sh
# Builds the complete (no download) installer. Run as root INSIDE the Linux Mint
# version it is for, e.g. the linuxmintd/mint22-amd64 container (see linux.yml).
# Usage: scripts/build_offline.sh LABEL "Family name" dist/publisher-pro_X_amd64.deb
set -eu

LABEL="${1:?label, e.g. mint22}"
FAMILY="${2:?family name}"
DEB=$(readlink -f "${3:?the .deb}")
ROOT=$(cd "$(dirname "$0")/.." && pwd)
export DEBIAN_FRONTEND=noninteractive

CODENAME=$(. /etc/os-release; echo "${UBUNTU_CODENAME:-${DEBIAN_CODENAME:-$VERSION_CODENAME}}")
VERSION=$(dpkg-deb -f "$DEB" Version)
NAME="publisher-pro_${VERSION}_offline_${LABEL}.run"
work=$(mktemp -d)
mkdir -p "$work/repo/partial"

apt-get update -q
apt-get install -y -q --no-install-recommends dpkg-dev
cp "$DEB" "$work/publisher-pro.deb"

# An empty "installed" list makes apt fetch every package the app needs, not just
# the ones this build container is missing.
: > "$work/status"
apt-get -o Dir::State::status="$work/status" -o Dir::Cache::archives="$work/repo" \
    -o APT::Sandbox::User=root install -y -q --download-only --no-install-recommends \
    "$work/publisher-pro.deb" zenity
rm -rf "$work/repo/partial" "$work/repo/lock"
cp "$DEB" "$work/repo/"
(cd "$work/repo" && dpkg-scanpackages -m . /dev/null > Packages)

mkdir -p "$ROOT/dist"
sed -e "s/@VERSION@/$VERSION/g" -e "s/@FAMILY@/$FAMILY/g" -e "s/@CODENAME@/$CODENAME/g" -e "s/@NAME@/$NAME/g" \
    "$ROOT/installer/linux/offline/install.sh" > "$ROOT/dist/$NAME"
tar -c -C "$work/repo" . >> "$ROOT/dist/$NAME"
chmod 755 "$ROOT/dist/$NAME"
echo "Built dist/$NAME ($(du -h "$ROOT/dist/$NAME" | cut -f1), $(ls "$work/repo"/*.deb | wc -l) packages)"
rm -rf "$work"
