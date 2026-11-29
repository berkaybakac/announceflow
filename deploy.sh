#!/bin/bash
# ================================
# AnnounceFlow - Deployment Script
# Raspberry Pi deployment
# ================================

set -e  # Exit on error

# Configuration
if [ "${1:-}" != "local" ]; then
    PI_HOST="${1:-${PI_HOST:?Pass the device hostname or set PI_HOST}}"
    : "${PI_USER:?Set PI_USER to the device SSH account}"
    if [[ ! "$PI_USER" =~ ^[a-zA-Z0-9_][a-zA-Z0-9_-]*$ || ! "$PI_HOST" =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*$ ]]; then
        echo "Unsupported SSH user or IPv4 hostname." >&2
        exit 1
    fi
fi
SERVICE_NAME="announceflow.service"
RELEASE_STAMP_FILE="release_stamp.json"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOYED_AT_UTC="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"

RSYNC_FLAGS=(-av --progress)
RSYNC_COMPRESSION_STATE="off"
if [ "${DEPLOY_RSYNC_COMPRESS:-0}" = "1" ]; then
    RSYNC_FLAGS=(-avz --progress)
    RSYNC_COMPRESSION_STATE="on"
fi

DEPLOY_PROFILE="${DEPLOY_PROFILE:-standard}"
case "${DEPLOY_PROFILE}" in
    standard|field-update|clean-delivery)
        ;;
    *)
        echo "Invalid DEPLOY_PROFILE: ${DEPLOY_PROFILE}"
        echo "Allowed values: standard, field-update, clean-delivery"
        exit 1
        ;;
esac

BASE_RSYNC_EXCLUDES=(
    "__pycache__"
    "venv/"
    ".venv/"
    ".venv*/"
    "*.pyc"
    ".git"
    ".DS_Store"
    ".env"
    ".env.*"
    "agent_config.local.json"
    "agent_config.json"
    "config.json"
    "agent/build"
    "agent/dist"
    "logs/"
    "*.db"
    "*.log"
    "*.md"
)

PROFILE_RSYNC_EXCLUDES=()
if [ "${DEPLOY_PROFILE}" = "field-update" ]; then
    PROFILE_RSYNC_EXCLUDES=(
        ".env"
        "config.json"
        "media/"
        "logs/"
        "runtime/"
        "prayer_times_cache.json"
        "cities_districts_cache.json"
        "announceflow.db"
        "announceflow.db-*"
        "announceflow.db*"
        "*.db"
        "*.db-wal"
        "*.db-shm"
    )
elif [ "${DEPLOY_PROFILE}" = "clean-delivery" ]; then
    PROFILE_RSYNC_EXCLUDES=(
        "media/"
        "runtime/"
        "announceflow.db"
        "*.db-wal"
        "*.db-shm"
        "*.db-journal"
        "prayer_times_cache.json"
        "cities_districts_cache.json"
    )
fi

if git -C "${SCRIPT_DIR}" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    RELEASE_COMMIT="$(git -C "${SCRIPT_DIR}" rev-parse HEAD 2>/dev/null || echo unknown)"
    RELEASE_COMMIT_SHORT="$(git -C "${SCRIPT_DIR}" rev-parse --short HEAD 2>/dev/null || echo unknown)"
    # Show operator-facing release as the nearest tag (no commit suffix/hash).
    RELEASE_REF="$(git -C "${SCRIPT_DIR}" describe --tags --abbrev=0 2>/dev/null || echo unknown)"
    RELEASE_BRANCH="$(git -C "${SCRIPT_DIR}" rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)"
else
    RELEASE_COMMIT="unknown"
    RELEASE_COMMIT_SHORT="unknown"
    RELEASE_REF="unknown"
    RELEASE_BRANCH="unknown"
fi

if RELEASE_STAMP_LOCAL="$(mktemp -t announceflow_release_stamp 2>/dev/null)"; then
    :
else
    RELEASE_STAMP_LOCAL="$(mktemp /tmp/announceflow_release_stamp.XXXXXX)"
fi
cat > "${RELEASE_STAMP_LOCAL}" << EOF
{
  "commit": "${RELEASE_COMMIT}",
  "commit_short": "${RELEASE_COMMIT_SHORT}",
  "ref": "${RELEASE_REF}",
  "branch": "${RELEASE_BRANCH}",
  "deployed_at_utc": "${DEPLOYED_AT_UTC}"
}
EOF

# SSH Multiplexing to ask for password only once
SOCKET="/tmp/aflow_ssh_socket_$$"
SSH_OPTS="-4 -o StrictHostKeyChecking=accept-new -o ControlPath=$SOCKET -o ControlMaster=auto -o ControlPersist=600"

# Cleanup socket on exit
trap 'rm -f "$SOCKET" "$RELEASE_STAMP_LOCAL"' EXIT

echo "========================================"
echo " AnnounceFlow - Deployment Script"
echo "========================================"
echo ""
echo "Deploy profile: ${DEPLOY_PROFILE}"
echo ""

# Check if we're deploying to Pi or running locally
if [ "$1" == "local" ]; then
    echo "Running locally..."
    python main.py
    exit 0
fi

DEST_DIR="$(ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" 'printf "%s/announceflow" "$HOME"')"

# Remote commands and systemd paths below require a shell-safe absolute directory.
if [[ ! "${DEST_DIR}" =~ ^/[a-zA-Z0-9_./-]+$ ]]; then
    echo "Unsupported remote installation path. Check the SSH account home directory." >&2
    exit 1
fi

echo "Deploying to Raspberry Pi: ${PI_HOST}"
echo ""

# 1. Create destination directory on Pi
echo "[1/5] Creating destination directory..."
ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" "mkdir -p ${DEST_DIR}"

# 1.5 Clean remote pycache to ensure fresh code
echo "[1.5/5] Cleaning remote pycache..."
ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" "find ${DEST_DIR} -name '__pycache__' -type d -exec rm -rf {} +"

# 2. Sync files
echo "[2/5] Syncing project files... (compression: ${RSYNC_COMPRESSION_STATE}, profile: ${DEPLOY_PROFILE})"
RSYNC_CMD=(rsync "${RSYNC_FLAGS[@]}" -e "ssh ${SSH_OPTS}")
for exclude in "${BASE_RSYNC_EXCLUDES[@]}"; do
    RSYNC_CMD+=(--exclude "${exclude}")
done
for exclude in "${PROFILE_RSYNC_EXCLUDES[@]}"; do
    RSYNC_CMD+=(--exclude "${exclude}")
done
RSYNC_CMD+=(./ "${PI_USER}@${PI_HOST}:${DEST_DIR}/")
"${RSYNC_CMD[@]}"

if [ "${DEPLOY_PROFILE}" = "clean-delivery" ]; then
    echo ""
    echo "[2.1/5] Applying clean-delivery sanitization on target..."
    ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" "\
set -e; \
if [ \"\$(systemctl show -p LoadState --value ${SERVICE_NAME})\" != not-found ]; then sudo -n systemctl stop ${SERVICE_NAME}; fi; \
mkdir -p ${DEST_DIR}/media ${DEST_DIR}/logs ${DEST_DIR}/runtime; \
find ${DEST_DIR}/media -mindepth 1 -delete; \
find ${DEST_DIR}/logs -mindepth 1 -delete; \
find ${DEST_DIR}/runtime -mindepth 1 -delete; \
find ${DEST_DIR} -maxdepth 1 -type f \( -name '*.db' -o -name '*.db-wal' -o -name '*.db-shm' -o -name '*.db-journal' -o -name 'prayer_times_cache.json' -o -name 'cities_districts_cache.json' -o -name 'prayer_times_cache.json.corrupt.*' -o -name 'cities_districts_cache.json.corrupt.*' \) -delete; \
touch ${DEST_DIR}/media/.gitkeep"
fi

echo ""
# 2.2 Upload release stamp (commit metadata)
echo "[2.2/5] Uploading release stamp..."
scp ${SSH_OPTS} "${RELEASE_STAMP_LOCAL}" "${PI_USER}@${PI_HOST}:${DEST_DIR}/${RELEASE_STAMP_FILE}"
ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" "chmod 644 ${DEST_DIR}/${RELEASE_STAMP_FILE}"

echo ""
# Ensure Flask secret key exists on Pi and protect .env permissions
ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" "\
if [ ! -f ${DEST_DIR}/.env ]; then touch ${DEST_DIR}/.env; fi; \
if ! grep -q '^FLASK_SECRET_KEY=' ${DEST_DIR}/.env; then \
  echo \"FLASK_SECRET_KEY=\$(/usr/bin/python3 -c 'import secrets;print(secrets.token_hex(32))')\" >> ${DEST_DIR}/.env; \
fi; \
chmod 600 ${DEST_DIR}/.env"

echo ""
# 2.5 Install system dependencies (mpg123 needed for audio)
INSTALL_SYSTEM_DEPS="${DEPLOY_INSTALL_SYSTEM_DEPS:-1}"
if [ "${DEPLOY_PROFILE}" = "field-update" ] && [ -z "${DEPLOY_INSTALL_SYSTEM_DEPS+x}" ]; then
    INSTALL_SYSTEM_DEPS="0"
fi

if [ "${INSTALL_SYSTEM_DEPS}" = "1" ]; then
    echo "[2.5/5] Installing system dependencies (mpg123, ffmpeg)..."
    ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" "sudo -n true"
    ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" "sudo apt-get update && sudo apt-get install -y mpg123 ffmpeg alsa-utils"
else
    echo "[2.5/5] Skipping system dependencies (DEPLOY_INSTALL_SYSTEM_DEPS=${INSTALL_SYSTEM_DEPS})"
fi

# Persist journald (200MB cap), once per device — idempotent, runs even on
# field-update. Was previously nested under INSTALL_SYSTEM_DEPS, which
# field-update defaults to 0, so it never actually applied on live sites.
JOURNALD_MARKER="/etc/systemd/journald.conf.d/announceflow-persist.conf"
if ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" "test -f ${JOURNALD_MARKER}"; then
    echo "[2.6/5] Persistent journald already configured"
else
    echo "[2.6/5] Enabling persistent journald..."
    ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" "\
        sudo mkdir -p /var/log/journal && \
        sudo systemd-tmpfiles --create --prefix /var/log/journal && \
        sudo mkdir -p /etc/systemd/journald.conf.d && \
        printf '[Journal]\nStorage=persistent\nSystemMaxUse=200M\n' | sudo tee ${JOURNALD_MARKER} > /dev/null && \
        sudo systemctl restart systemd-journald"
fi

echo ""
echo "[3/5] Installing Python dependencies on Pi..."
# Filter out pygame and desktop build tools (pyinstaller, etc) from requirements.txt
ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" "cd ${DEST_DIR} && grep -vE 'pygame|pyinstaller|altgraph|macholib|pefile' requirements.txt > requirements_pi.txt && pip3 install --break-system-packages -r requirements_pi.txt"

echo ""
echo "[4/6] Creating systemd service file..."
cat > announceflow.service << EOF
[Unit]
Description=AnnounceFlow - Scheduled Audio System
After=network.target

[Service]
Type=simple
User=${PI_USER}
SupplementaryGroups=audio
WorkingDirectory=${DEST_DIR}
EnvironmentFile=-${DEST_DIR}/.env
ExecStart=/usr/bin/python3 ${DEST_DIR}/main.py
Restart=always
RestartSec=10

# Lets the receiver self-nice (on by default) without running as root.
AmbientCapabilities=CAP_SYS_NICE

# Use systemd’s default control-group cleanup for all service children.
KillMode=control-group

[Install]
WantedBy=multi-user.target
EOF

# Copy service file
scp ${SSH_OPTS} announceflow.service "${PI_USER}@${PI_HOST}:${DEST_DIR}/"

echo ""
INSTALL_SYSTEMD_SERVICE="${DEPLOY_INSTALL_SYSTEMD_SERVICE:-1}"
if [ "${DEPLOY_PROFILE}" = "field-update" ] && [ -z "${DEPLOY_INSTALL_SYSTEMD_SERVICE+x}" ]; then
    INSTALL_SYSTEMD_SERVICE="0"
fi

if [ "${INSTALL_SYSTEMD_SERVICE}" = "1" ]; then
    echo "[5/6] Installing and reloading systemd service..."
    ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" "sudo -n true"
    ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" "sudo install -m 644 ${DEST_DIR}/${SERVICE_NAME} /etc/systemd/system/${SERVICE_NAME} && sudo systemctl daemon-reload && sudo systemctl enable ${SERVICE_NAME}"
else
    echo "[5/6] Skipping systemd service install (DEPLOY_INSTALL_SYSTEMD_SERVICE=${INSTALL_SYSTEMD_SERVICE})"
fi

echo ""
echo "[6/6] Restarting announceflow service..."
if [ "${DEPLOY_PROFILE}" = "field-update" ] && [ "${INSTALL_SYSTEMD_SERVICE}" != "1" ]; then
    ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" "\
pid=\$(pgrep -u ${PI_USER} -f '^/usr/bin/python3 ${DEST_DIR}/main.py$' | head -n 1); \
if [ -n \"\$pid\" ]; then kill -TERM \"\$pid\"; else echo 'announceflow process not found; assuming service manager will start it'; fi"
else
    ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" "sudo -n true"
    ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" "sudo systemctl restart ${SERVICE_NAME} && sudo systemctl status ${SERVICE_NAME} --no-pager | head -n 10"
fi

echo ""
# 6.5 Post-deploy health check
echo "[6.5/6] Running post-deploy health check..."
ssh ${SSH_OPTS} "${PI_USER}@${PI_HOST}" "cd ${DEST_DIR} && /usr/bin/python3 - << 'PY'
import json
import time
import urllib.request
from urllib.error import URLError, HTTPError

port = 5001
try:
    with open('config.json', 'r', encoding='utf-8') as f:
        raw = json.load(f).get('web_port', 5001)
    parsed = int(raw)
    if 1 <= parsed <= 65535:
        port = parsed
except Exception:
    pass

url = f'http://127.0.0.1:{port}/api/health'
last_error = 'unknown'
for attempt in range(1, 16):
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            body = response.read().decode('utf-8', errors='replace')
            data = json.loads(body)
            scheduler = data.get('scheduler', {})
            if response.status == 200 and data.get('status') == 'ok' and isinstance(scheduler, dict) and scheduler.get('running', True) is True:
                print(f'Health check OK (attempt {attempt}): {url}')
                print(f'Backend: {data.get(\"player\", {}).get(\"backend\", \"unknown\")}')
                print(f'Scheduler running: {data.get(\"scheduler\", {}).get(\"running\", False)}')
                raise SystemExit(0)
            last_error = f'Unexpected payload/status: status={response.status}, body={body[:160]}'
    except (URLError, HTTPError, TimeoutError, json.JSONDecodeError) as exc:
        last_error = str(exc)
    time.sleep(2)

print(f'Health check FAILED after 15 attempts ({url}): {last_error}')
raise SystemExit(1)
PY"

echo ""
echo "========================================"
echo " Deployment & Restart Complete!"
echo "========================================"
echo ""
echo "Web panel: http://${PI_HOST}:5001"
echo "Release stamp: ref=${RELEASE_REF}, commit=${RELEASE_COMMIT_SHORT}, deployed_at=${DEPLOYED_AT_UTC}"
echo ""
echo "To view logs: tail -f ~/announceflow/announceflow.log"
