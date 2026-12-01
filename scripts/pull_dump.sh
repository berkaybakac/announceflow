#!/bin/bash
# ================================
# AnnounceFlow - Pull a field dump (read-only)
# ================================
#
# Copies what scripts/usage_report.py, diagnose.py and incident_report.py
# read: logs/ (events + ffmpeg receiver log), a consistent copy of
# announceflow.db, and announceflow.log* and release_stamp.json when present.
# config.json and .env are NOT copied (they hold credentials).
#
# The only write on the device is a temporary SQLite backup in /tmp, which
# is removed afterwards (the live DB is in WAL mode; copying the file alone
# can miss recent writes).
#
# Usage:
#   scripts/pull_dump.sh <host> [dest-dir]
#   PI_USER="<ssh-user>" scripts/pull_dump.sh "<device-host>" "$HOME/announceflow-dumps"
# Then:
#   python3 scripts/usage_report.py --dir "<directory printed by the collector>"

set -euo pipefail
umask 077

if [ $# -lt 1 ]; then
    echo "Usage: $0 <host> [dest-dir]" >&2
    exit 1
fi

: "${PI_USER:?Set PI_USER to the device SSH account}"
HOST="$1"
if [[ ! "$PI_USER" =~ ^[a-zA-Z0-9_][a-zA-Z0-9_-]*$ || ! "$HOST" =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*$ ]]; then
    echo "Unsupported SSH user or hostname." >&2
    exit 1
fi
DEST_ROOT="${2:-$HOME/announceflow-dumps}"
REMOTE_DIR="announceflow"
TARGET="${PI_USER}@${HOST}"

mkdir -p "$DEST_ROOT"
staging="$(mktemp -d "${DEST_ROOT}/.${HOST}-$(date -u +%Y%m%dT%H%M%SZ).XXXXXX")"
trap 'rm -rf -- "$staging"' EXIT
trap 'exit 1' HUP INT TERM
staging_name="${staging##*/}"
DEST="${DEST_ROOT}/${staging_name#.}"
mkdir "$staging/logs"

echo "Pulling logs from ${TARGET}"
rsync -az --chmod=go-rwx "${TARGET}:${REMOTE_DIR}/logs/" "$staging/logs/"
rsync -az --chmod=go-rwx --include='announceflow.log*' --include='release_stamp.json' --exclude='*' \
    "${TARGET}:${REMOTE_DIR}/" "$staging/"

echo "Taking a consistent DB snapshot"
# Keep allocation, backup, transfer and cleanup in one SSH session. A
# disconnected client cannot strand the backup between separate SSH calls.
ssh "${TARGET}" 'bash -s' > "$staging/announceflow.db" <<'REMOTE'
set -eu
umask 077
copy="$(mktemp /tmp/announceflow_dump.XXXXXX)"
trap 'rm -f "$copy" "$copy-journal" "$copy-wal" "$copy-shm"' EXIT
trap 'exit 1' HUP INT TERM
python3 - "$copy" <<'PYTHON'
import sqlite3
import sys
from contextlib import closing

with closing(sqlite3.connect("file:announceflow/announceflow.db?mode=ro", uri=True)) as src:
    with closing(sqlite3.connect(sys.argv[1])) as dst:
        src.backup(dst)
PYTHON
cat "$copy"
REMOTE
if [[ ! -s "$staging/announceflow.db" ]]; then
    echo "The database snapshot is empty." >&2
    exit 1
fi
size="$(du -sh "$staging" | cut -f1)"
if [[ -e "$DEST" || -L "$DEST" ]]; then
    echo "Dump destination already exists: $DEST" >&2
    exit 1
fi
mv -- "$staging" "$DEST"
trap - EXIT
echo "Done: ${DEST} (${size})"
