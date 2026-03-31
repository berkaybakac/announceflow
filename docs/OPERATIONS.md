# Deployment and Operations

## Development

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python main.py
```

## Production (Raspberry Pi)

```bash
# Standard deploy (dev/test)
./deploy.sh speaker.example

# Customer delivery deploy (clean content)
DEPLOY_PROFILE=clean-delivery ./deploy.sh speaker.example
```

### Deploy Profiles

- `standard`: routine deploy for development and regression validation.
- `clean-delivery`: handoff-only deploy. Clears existing `media/`, `logs/`, `runtime/`, and local `*.db` files on target before first customer upload.

### Deploy Pipeline Details

The `deploy.sh` script handles end-to-end deployment:

1. Rsync project files to Pi (excludes `.git`, `venv`, `.env`, `config.json`, logs, databases).
2. (clean-delivery only) Sanitize media/logs/runtime directories.
3. Upload release stamp (commit hash, ref, branch, UTC deploy timestamp).
4. Generate Flask secret key if missing, protect `.env` permissions.
5. Install system dependencies (`mpg123`, `ffmpeg`, `alsa-utils`).
6. Install Python dependencies (filters out desktop-only packages for Pi).
7. Create and enable systemd service with auto-restart policy.
8. Post-deploy health check: retries `/api/health` up to 15 times (2s intervals), validates player backend and scheduler state.

SSH multiplexing is used to avoid repeated password prompts.

## Hostname Standard (Single Branch = Single Pi)

- Primary endpoint for panel and agent: `http://speaker.example:5001`
- Hostname-first is the default operational model.
- If hostname resolution fails on-site, use router/ARP-discovered Pi IP as temporary fallback.

## Windows Agent Distribution Flow

1. Put the latest EXE at `agent/releases/AnnounceFlowAgent.exe`.
2. After deployment, technical staff downloads EXE from panel (`/downloads/agent/latest`).
3. First Windows login should use `http://speaker.example:5001`.

## Release Workflow

1. Build/update `AnnounceFlowAgent.exe`.
2. Place EXE under `agent/releases/AnnounceFlowAgent.exe`.
3. Run standard deploy (`./deploy.sh speaker.example`).
4. Run test gate (`python -m pytest -q`).
5. Validate panel health and agent download path.
6. Commit, tag, release notes.

## XRUN Auto-Restart Validation (Staging/Pi)

Expected event names:

- `stream_xrun_auto_restart_dry_run` (default mode, no real restart)
- `stream_xrun_auto_restart` (success only)
- `stream_xrun_auto_restart_aborted`
- `stream_xrun_auto_restart_skipped_cooldown`
- `stream_xrun_auto_restart_skipped_throttled`
- `stream_xrun_auto_restart_failed`

Expected payload keys (all events above):

- `correlation_id`, `xruns_in_window`, `total_xruns`
- `restarts_this_hour`, `state`, `active`, `reason`
- `dry_run`, `threshold`, `window_seconds`
- `xrun_peak_1s`, `xrun_peak_60s`, `xrun_max_consecutive`, `xrun_current_consecutive`

XRUN runtime tuning (.env / environment):

- `ANNOUNCEFLOW_XRUN_AUTO_RECOVERY_DRY_RUN=true` (default)
- `ANNOUNCEFLOW_XRUN_RESTART_THRESHOLD=100` (default)
- `ANNOUNCEFLOW_XRUN_RESTART_WINDOW_SECONDS=300` (default)

Manual race scenario (critical):

1. Keep stream state `live`.
2. Increase `logs/receiver_xrun_status.json` `alsa_xrun` to cross threshold for active `correlation_id`.
3. Immediately trigger stream stop from panel/API.
4. Verify no false success:
   - terminal event should be `...aborted` or `...failed`
   - no `stream_xrun_auto_restart` for that intent
   - stream stays stopped (no unintended restart).

Manual cooldown scenario:

1. Trigger one successful auto-restart (`stream_xrun_auto_restart`).
2. Within 60 seconds, increase `alsa_xrun` above threshold again for the same active `correlation_id`.
3. Verify `stream_xrun_auto_restart_skipped_cooldown` is logged and no new restart occurs.
4. After 60 seconds, repeat threshold crossing and verify restart is allowed again.

Dry-run scenario (default safe mode):

1. Keep `ANNOUNCEFLOW_XRUN_AUTO_RECOVERY_DRY_RUN=true`.
2. Cross XRUN threshold for active `correlation_id`.
3. Verify `stream_xrun_auto_restart_dry_run` is logged.
4. Verify receiver process is not restarted (no stop/start cycle).
