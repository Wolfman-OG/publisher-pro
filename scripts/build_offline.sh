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

# Updating a package (Python, say) forces its companions (python3.x-dev, -dbg, ...)
# to update with it, or be removed. Carry the companions this Mint knows about, so a
# computer that has them gets them updated. They are only installed where needed.
for deb in "$work"/repo/*.deb; do
    src=$(dpkg-deb -f "$deb" Source | cut -d' ' -f1)
    echo "${src:-$(dpkg-deb -f "$deb" Package)}"
done | sort -u > "$work/sources"
dpkg-query -W -f='${Package} ${source:Package}\n' \
    | awk 'NR == FNR { want[$1] = 1; next } want[$2] { print $1 }' "$work/sources" - > "$work/companions"
(cd "$work/repo" && while read -r pkg; do
    ls "$pkg"_*.deb >/dev/null 2>&1 || apt-get -o APT::Sandbox::User=root download -q "$pkg" || true
done < "$work/companions")
cp "$DEB" "$work/repo/"
(cd "$work/repo" && dpkg-scanpackages -m . /dev/null > Packages)

mkdir -p "$ROOT/dist"
sed -e "s/@VERSION@/$VERSION/g" -e "s/@FAMILY@/$FAMILY/g" -e "s/@CODENAME@/$CODENAME/g" -e "s/@NAME@/$NAME/g" \
    "$ROOT/installer/linux/offline/install.sh" > "$ROOT/dist/$NAME"
tar -c -C "$work/repo" . >> "$ROOT/dist/$NAME"
chmod 755 "$ROOT/dist/$NAME"
echo "Built dist/$NAME ($(du -h "$ROOT/dist/$NAME" | cut -f1), $(ls "$work/repo"/*.deb | wc -l) packages)"
rm -rf "$work"
