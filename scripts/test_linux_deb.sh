#!/bin/sh
# Tries the .deb on a Linux Mint container started with --network none, installing
# with dpkg alone (so nothing can be downloaded). Run as root.
#
#   test_linux_deb.sh fresh   NEW.deb    new install, reinstall, removal
#   test_linux_deb.sh upgrade NEW.deb    over an older version (already installed in
#                                        the container, with data in the system PostgreSQL)
set -eu

MODE="$1"
DEB=$(readlink -f "$2")
HERE=$(dirname "$(readlink -f "$0")")
APP=/opt/publisher-pro
PY=$APP/python/bin/python3
PGDATA=/var/lib/publisher-pro/pgdata
step() { echo; echo "=== $*"; }
die() { echo "FAILED: $*" >&2; exit 1; }

serve() {    # the container has no systemd: start the API the way its service would
    pkill -f "publisher-pro-server serve" 2>/dev/null && sleep 3 || true
    runuser -u publisher-pro -- publisher-pro-server serve > /tmp/server.log 2>&1 &
}
data() { "$PY" "$HERE/linux_test_data.py" "$1" || { cat /tmp/server.log; die "data $1"; }; }

step "1. Install with dpkg, no network"
dpkg -i "$DEB"

if [ "$MODE" = fresh ]; then
    step "2. A company, a sale, a backup"
    serve; data create
    ls /var/backups/publisher-pro/*.dump >/dev/null || die "no backup file"
    ! command -v postgres >/dev/null 2>&1 && [ ! -d /usr/lib/postgresql ] || die "a system PostgreSQL appeared"
else
    step "2. The data was moved into the app's own database"
    grep -q "host=/run/publisher-pro-db" /etc/publisher-pro/server.conf || die "settings still point at the old database"
    ls /var/backups/publisher-pro/pre-upgrade-*.dump >/dev/null || die "no backup was made before moving"
    serve; data check
fi

step "3. The desktop app loads every screen and finds its libraries"
runuser -u nobody -- env HOME=/tmp publisher-pro --self-test /tmp/self-test.txt || { cat /tmp/self-test.txt; die "self-test"; }
cat /tmp/self-test.txt
for lib in $(find "$APP/python" -path '*PySide6/Qt/plugins/platforms/libqxcb.so' -o -path '*PySide6/Qt/plugins/platforms/libqwayland*.so'); do
    ! LD_LIBRARY_PATH=$APP/lib ldd "$lib" | grep "not found" || die "missing libraries for $lib"
done
! find "$APP/pgsql/usr" -type f -perm -u+x -exec ldd {} + 2>/dev/null | grep "not found" || die "PostgreSQL misses libraries"

step "4. Install again over itself: data stays, a backup is made first"
pkill -f "publisher-pro-server serve" || true
before=$(ls /var/backups/publisher-pro/pre-upgrade-*.dump 2>/dev/null | wc -l)
sleep 2
dpkg -i "$DEB"
[ "$(ls /var/backups/publisher-pro/pre-upgrade-*.dump | wc -l)" -gt "$before" ] || die "no backup was made"
serve; data check

step "5. Remove: everything goes except the backups"
pkill -f "publisher-pro-server serve" || true
sleep 2
dpkg -P publisher-pro
for gone in /opt/publisher-pro /var/lib/publisher-pro /var/log/publisher-pro /etc/publisher-pro /run/publisher-pro-db; do
    [ ! -e "$gone" ] || die "$gone is still there"
done
! pgrep -f "$PGDATA" >/dev/null || die "the database server is still running"
! getent passwd publisher-pro >/dev/null || die "the service account is still there"
ls /var/backups/publisher-pro/*.dump >/dev/null || die "the backups are gone"
if [ "$MODE" = upgrade ]; then
    left=$(runuser -u postgres -- psql -XtAc "SELECT count(*) FROM pg_database WHERE datname LIKE 'publisher_pro%'")
    [ "$left" = 0 ] || die "company data left in the old database server"
fi

step "Test passed"
