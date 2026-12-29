#!/usr/bin/env bash
# Assembles the .deb from the app wheel and the downloaded library wheels.
# Usage: installer/linux/build_deb.sh APP_WHEEL WHEELS_DIR OUTPUT_DIR
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
APP_WHEEL="${1:?app wheel}"
WHEELS="${2:?wheels dir}"
OUT="${3:?output dir}"

VERSION=$(python3 -c "import re,pathlib;print(re.search(r'^version = \"([^\"]+)\"', pathlib.Path('$ROOT/pyproject.toml').read_text(), re.M).group(1))")
PKG=publisher-pro
STAGE="$ROOT/build/staging/${PKG}_${VERSION}_amd64"

rm -rf "$STAGE"
mkdir -p "$STAGE/DEBIAN" \
         "$STAGE/opt/$PKG/wheels" "$STAGE/opt/$PKG/bin" \
         "$STAGE/usr/bin" \
         "$STAGE/usr/share/$PKG" \
         "$STAGE/lib/systemd/system" \
         "$STAGE/usr/share/applications" \
         "$STAGE/usr/share/icons/hicolor/scalable/apps" \
         "$STAGE/usr/share/doc/$PKG"

# Application files
cp "$WHEELS"/*.whl "$WHEELS"/py*.ok "$WHEELS/SHA256SUMS" "$STAGE/opt/$PKG/wheels/"
cp "$APP_WHEEL" "$STAGE/opt/$PKG/wheels/"
cp "$ROOT/requirements.txt" "$STAGE/opt/$PKG/requirements.txt"
echo "$VERSION" > "$STAGE/opt/$PKG/VERSION"
cp "$ROOT/README.md" "$STAGE/opt/$PKG/README.md"
install -m 755 "$HERE/bin/build-venv" "$STAGE/opt/$PKG/bin/build-venv"
install -m 755 "$HERE/bin/reset-password" "$STAGE/opt/$PKG/bin/reset-password"
install -m 755 "$HERE/bin/network-sharing" "$STAGE/opt/$PKG/bin/network-sharing"
install -m 755 "$HERE/bin/remove-accounting-app" "$STAGE/opt/$PKG/bin/remove-accounting-app"
install -D -m 644 "$HERE/com.publisherpro.policy" \
    "$STAGE/usr/share/polkit-1/actions/com.publisherpro.policy"
install -m 755 "$HERE/bin/publisher-pro" "$STAGE/usr/bin/publisher-pro"
install -m 755 "$HERE/bin/publisher-pro-server" "$STAGE/usr/bin/publisher-pro-server"

# System integration
install -m 644 "$HERE/server.conf" "$STAGE/usr/share/$PKG/server.conf.default"
install -m 644 "$HERE/publisher-pro-api.service" "$STAGE/lib/systemd/system/publisher-pro-api.service"
install -m 644 "$HERE/publisher-pro.desktop" "$STAGE/usr/share/applications/publisher-pro.desktop"
install -m 644 "$ROOT/client/ui/app_icon.svg" "$STAGE/usr/share/icons/hicolor/scalable/apps/publisher-pro.svg"
printf 'Publisher Pro\nCopyright (c) 2026 O'"'"'niel Cole. All rights reserved.\n' \
    > "$STAGE/usr/share/doc/$PKG/copyright"
install -m 644 "$ROOT/LICENSE_AGREEMENT.txt" "$STAGE/usr/share/doc/$PKG/LICENSE_AGREEMENT.txt"
install -m 644 "$ROOT/THIRD_PARTY_NOTICES.txt" "$STAGE/usr/share/doc/$PKG/THIRD_PARTY_NOTICES.txt"

# Package metadata and scripts
SIZE_KB=$(du -sk --exclude=DEBIAN "$STAGE" | cut -f1)
SIZE_KB=$((SIZE_KB + 400000))   # the Python environment built at install time
sed -e "s/@VERSION@/$VERSION/" -e "s/@INSTALLED_SIZE@/$SIZE_KB/" "$HERE/control" > "$STAGE/DEBIAN/control"
for s in preinst postinst prerm postrm; do
    install -m 755 "$HERE/$s" "$STAGE/DEBIAN/$s"
done

mkdir -p "$OUT"
DEB="$OUT/${PKG}_${VERSION}_amd64.deb"
dpkg-deb --root-owner-group -Zxz --build "$STAGE" "$DEB" >/dev/null
(cd "$OUT" && sha256sum "$(basename "$DEB")" > "$(basename "$DEB").sha256")
echo "Built $DEB ($(du -h "$DEB" | cut -f1))"
