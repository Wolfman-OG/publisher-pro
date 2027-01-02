#!/bin/sh
# Installs the complete installer on a clean Linux Mint with NO network, checks the
# app works, installs over itself, then removes it and checks only backups remain.
# Run as root inside a fresh container started with --network none.
set -eu

RUN=$(readlink -f "${1:?the .run file}")
export DEBIAN_FRONTEND=noninteractive
VENV=/opt/publisher-pro/venv
step() { echo; echo "=== $*"; }
die() { echo "FAILED: $*" >&2; exit 1; }

step "1. Install with no network"
sh "$RUN"

step "2. The server answers"
runuser -u publisher-pro -- publisher-pro-server serve > /tmp/server.log 2>&1 &
ok=0
for i in $(seq 30); do
    "$VENV/bin/python" -c 'import urllib.request as u; u.urlopen("http://127.0.0.1:8765/api/health", timeout=3)' \
        2>/dev/null && { ok=1; break; }
    sleep 2
done
[ "$ok" = 1 ] || { cat /tmp/server.log; die "the server did not start"; }

step "3. The desktop app's libraries are all there, and it starts"
for lib in $(find "$VENV" -path '*PySide6/Qt/plugins/platforms/libqxcb.so' -o -path '*PySide6/Qt/plugins/platforms/libqwayland*.so'); do
    ! ldd "$lib" | grep "not found" || die "missing libraries for $lib"
done
rc=0
QT_QPA_PLATFORM=offscreen timeout 20 publisher-pro > /tmp/client.log 2>&1 || rc=$?
[ "$rc" = 124 ] || { cat /tmp/client.log; die "the app stopped by itself (exit $rc)"; }
pkill -u publisher-pro || true
sleep 2

step "4. Install again over itself: a backup is made first"
sh "$RUN"
ls /var/backups/publisher-pro/pre-upgrade-*.dump >/dev/null || die "no backup was made"

step "5. Remove: everything goes except the backups"
apt-get purge -y publisher-pro
for gone in /opt/publisher-pro /var/lib/publisher-pro /var/log/publisher-pro /etc/publisher-pro; do
    [ ! -e "$gone" ] || die "$gone is still there"
done
! getent passwd publisher-pro >/dev/null || die "the service account is still there"
ls /var/backups/publisher-pro/pre-upgrade-*.dump >/dev/null || die "the backups are gone"

step "Offline install test passed"
