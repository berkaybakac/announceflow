# Deployment and operations

For a local development environment, follow the [Python 3.11 quick start](../README.md#quick-start). On a Pi, install `ffmpeg`, `mpg123` and `alsa-utils`. Tk is used by the Windows desktop agent.

## Deploy to a Raspberry Pi

Run [deploy.sh](../deploy.sh) from the repository root. Export `PI_HOST` as the installation’s hostname and `PI_USER` as its SSH account. Choose one profile for the target.

| Profile | Use | Command |
| --- | --- | --- |
| `standard` (default) | Development and staging | `./deploy.sh "$PI_HOST"` |
| `field-update` | Update an installed site and preserve its content | `DEPLOY_PROFILE=field-update ./deploy.sh "$PI_HOST"` |
| `clean-delivery` | Prepare hardware for a handoff that calls for erasing content | `DEPLOY_PROFILE=clean-delivery ./deploy.sh "$PI_HOST"` |

All profiles exclude `.env`, `config.json`, logs and database files matching `*.db` from rsync. **Field updates** also exclude media, runtime state, prayer and district caches and SQLite sidecars. Once the service starts it can migrate the database and backfill missing media durations. **Clean delivery stops the installed service before erasing content.** It clears the target’s media, logs and runtime directories, top-level SQLite databases and their WAL, SHM and rollback-journal files, and the prayer and district caches. If the service cannot be stopped, the wipe aborts. Existing configuration and credentials survive that content wipe. [Profile tests](../tests/test_deploy_profiles.py) · [Database upgrade fixtures](../tests/test_db_upgrade_from_old_versions.py)

The script multiplexes SSH connections, syncs from the working directory and separately transfers a release stamp and service file. The stamp records the commit, nearest tag, branch and UTC deploy time. The script provisions a Flask session secret in `.env` if the entry is absent and sets file mode 600. It installs Pi-filtered Python requirements and configures persistent journald with `SystemMaxUse=200M` if the configuration marker is absent.

Standard and clean deployments install OS audio packages and install and enable the systemd unit by default. The unit runs the service under the deployment account with audio group access, control-group cleanup and `Restart=always` after ten seconds. A field update skips OS package and unit installation by default. It sends SIGTERM to the matching application process, if present, and relies on the existing supervisor to restart it. To install a revised unit during a field update, set `DEPLOY_INSTALL_SYSTEMD_SERVICE=1`. The separate package switch is `DEPLOY_INSTALL_SYSTEM_DEPS=1`.

**Verify the running installation.** The deploy probe tries `/api/health` up to 15 times, waiting two seconds between attempts. It requires HTTP 200 and `status=ok`. A release that reports `scheduler.running` must return `true`. Older releases can omit that field. Check the printed backend and verify audible output at the intended jack. The probe reads `web_port` in `config.json`, defaulting to 5001. When using the deployment probe, set `web_port` in `config.json` to match any `ANNOUNCEFLOW_WEB_PORT` override.

## Windows release and distribution

1. Commit and test the release revision. A push to `main` builds the Windows EXE and requires exit code zero and a `RESULT=PASS` line from its packaged self-test. A `v*` tag builds and self-tests a version-stamped EXE and attaches it to a GitHub Release. [Build workflow](../.github/workflows/build-windows-agent.yml) · [Release workflow](../.github/workflows/release-windows-agent.yml)
2. In the checkout you deploy from, place the tagged release asset `AnnounceFlowAgent.exe` at `agent/releases/AnnounceFlowAgent.exe`. The Settings page looks for that exact path. Use `field-update` for an installed site.
3. Sign in to `http://<device-host>:5001` (or the configured port), open Settings and verify the agent download. The panel serves the staged Windows agent.
4. On first connection, enter the full installation URL, including the port. The agent reads `agent_config.local.json` in its working directory, falling back to `agent_config.json`, and saves changes to `agent_config.local.json`. LAN discovery can find a candidate when hostname resolution fails and checks the expected installation identity when known. Remembered credentials use the OS keyring when available and can fall back to local JSON. Closing the desktop window stops its sender and exits.

## Network trust boundary

Use AnnounceFlow on a trusted LAN only. The panel binds to every IPv4 interface by default and serves plain HTTP. Credentials and session cookies travel in cleartext on this connection. Limit inbound TCP on the panel port (default 5001) to operator and agent hosts using the device or network firewall. For a local quick start, allow loopback only. Keep the development debugger off on a shared LAN.

The stream receiver accepts unauthenticated UDP audio on its configured port (default 5800) and unauthenticated telemetry on the next port (default 5801). Allow both UDP ports only from authorized sender hosts. The public health endpoint intentionally discloses installation identity for agent discovery, including a site label or hostname. Use a neutral label. Browser writes rely on the signed session cookie with `HttpOnly` and `SameSite=Lax`. The panel sets `Secure` when the request scheme is HTTPS. Forms have no CSRF tokens.

## Configuration and access

Each installation provisions its own admin credentials. Keep installation settings in private local `config.json` and `.env` files. The service generates and persists a signing key when it needs one.

| Setting | Effect |
| --- | --- |
| `FLASK_SECRET_KEY` | Session signing key, at least 16 characters. A shorter override logs a warning and falls back to the installation key. |
| `ANNOUNCEFLOW_WEB_PORT` | Serve on this port. If the requested port is busy, startup tries 5001 when available. |
| `max_content_length` (config.json) | Maximum request body in bytes. Default 209715200 (200 MiB), including multipart overhead. Restart to apply. |
| `ANNOUNCEFLOW_STREAM_UDP_FIFO` | FFmpeg UDP buffer capacity in 188-byte units. Default 22310, about 4 MiB. Positive overrides are honored. |
| `ANNOUNCEFLOW_MEDIA_FOLDER` | Override the media directory |
| `ANNOUNCEFLOW_SCHEDULER_INTERVAL_SECONDS` | Override the scheduler tick interval |
| `ANNOUNCEFLOW_ALSA_DEVICE`, `ANNOUNCEFLOW_ALSA_CARD` | Prefer a device for playback or a card for playback and mixer control |
| `ANNOUNCEFLOW_LOG_DIR` | Directory for event and receiver output |
| `ANNOUNCEFLOW_APP_LOG_FILE` | Path to the application log, default `announceflow.log` |

**Provision the panel before first use.** In the installation directory, run the following command as the service account, substituting the intended panel username. New admin and recovery passwords must contain at least eight characters. The command prompts twice, creates a missing `config.json`, and atomically writes a salted password hash. On an installed service, stop AnnounceFlow before editing the configuration so a running writer cannot overwrite it. Restart the service and verify login from a new browser session.

```bash
sudo systemctl stop announceflow
python3 scripts/reset_admin_password.py --username '<panel-user>'
sudo systemctl start announceflow
```

Alternatively, set `ANNOUNCEFLOW_ADMIN_USERNAME` and `ANNOUNCEFLOW_ADMIN_PASSWORD` privately in the service environment or local `.env`. The legacy names are `ADMIN_USERNAME` and `ADMIN_PASSWORD`. These override the corresponding config values at startup. Routine settings writes keep environment credentials out of the file. Sites using a password override must change that override to make a password change survive a restart.

**Field upgrades.** Playback, scheduling and the health check can start before panel provisioning. Upgrading from the previous credential policy invalidates existing panel and agent sessions. Sign in again with the site's current credentials. Existing installation-specific plaintext passwords and Werkzeug hashes remain valid, including older password-only configurations that inherited the admin account name. For missing or retired credentials, follow the local provisioning command displayed on the login page. If a stored hash corresponds to a retired password, the prompt appears when that password is entered.

**Optional panel recovery.** Recovery defaults to disabled. To enable it, stop the service, run the following command with a separate recovery identity and password, then restart. The command sets `admin_recovery_enabled` and writes `admin_recovery_username` and a salted `admin_recovery_password` hash to the local config. To disable recovery, set `admin_recovery_enabled` to `false` and restart.

```bash
python3 scripts/reset_admin_password.py --recovery --username '<recovery-user>'
```

Recovery uses the normal login form. It opens a restricted session that can change the admin password. The admin username and password stay in effect until the new password is saved. Saving the new password disables recovery and removes its password. Provision it again from the shell for another use. A successful credential change invalidates all previously issued sessions. The browser completing a web change receives a new cookie. Login allows ten attempts per client address in a 60-second window. Success clears that address’s counter. Further attempts during a full window return HTTP 429.

**Rollback on an installed device.** Before starting an older binary, provision an installation-specific admin password, explicitly set `admin_recovery_enabled` to `false` in the retained config, and rotate the effective Flask signing key. Older versions supply their own defaults for missing keys and can accept old session cookies again. The previous panel understands the provisioned Werkzeug hash. Restore the installer expected by the previous download route if that release must serve downloads. A downgraded Windows agent reads its older settings file and may need the installation URL entered again.

## Read a field dump

From the repository root, export `PI_USER` as the device SSH account and collect a private support snapshot. The collector reads the live database through SQLite’s backup API, creates a private temporary database on the Pi and streams it over SSH. The remote shell removes the backup on exit, including transfer failures. The collector replaces the local snapshot only after the stream succeeds. It copies logs and the release stamp and excludes `config.json` and `.env`. Keep raw dumps private. Device names, network identifiers, media names and operator activity can appear in both logs and the database.

```bash
scripts/pull_dump.sh "<device-host>" "$HOME/announceflow-dumps"
```

Set `DUMP_DIR` to the directory printed by the collector. Set `MINUTES` for the diagnostic lookback and `INCIDENT_UTC` for the event of interest. Run from the repository root.

```bash
python3 scripts/usage_report.py --dir "$DUMP_DIR"
python3 diagnose.py "$MINUTES" --dir "$DUMP_DIR"
python3 scripts/incident_report.py --around "$INCIDENT_UTC" --window-minutes 15 \
  --events-file "$DUMP_DIR/logs/events.jsonl" --app-log "$DUMP_DIR/announceflow.log" \
  --db "$DUMP_DIR/announceflow.db"
```

- The usage report accepts repeated `--dir` arguments and local date bounds `--since` and `--until`. It reports playback and stream usage from available sources, including older dumps. It surfaces slow scheduler ticks, cut-short announcements, unexpected music resumes and HDMI selection when the corresponding evidence exists.
- Diagnostics use a positional lookback in minutes (default 60, relative to the time of analysis). Choose a lookback that reaches the dump. Use `--file PATH` for relocated events. The authenticated `/api/diagnose` uses the default event path. Unsupported metrics identify missing source events.
- The incident timeline joins structured events, application log entries and SQLite usage sessions around a timestamp. It and the diagnostic reader include rotated log backups. Use the timeline to relate a sender disconnect to what the scheduler and player did next.

## Validate receiver recovery

On a staging Pi run `scripts/preflight_pi_receiver.sh` from the project root. It checks FFmpeg, ALSA output support, available cards and receiver startup. On Windows run `scripts\preflight_windows_audio.cmd`. Capture the UTC start **before** exercising the stream. For periodic restarts, run comparable windows with a stream alone, with an announcement interruption and across a working-hours or prayer boundary. Include at least 20 minutes per scenario when investigating a roughly five-minute recurrence.

```bash
TS_UTC="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
# Exercise the scenarios, then read their telemetry.
python3 scripts/events_query.py --file logs/events.jsonl --since "$TS_UTC" --summary
python3 scripts/stream_telemetry_report.py --file logs/events.jsonl --since "$TS_UTC" --compact
```

Use `scripts\collect_windows_agent_logs.ps1 -LastMinutes 180` on the sender. Attempt reports live in `%LOCALAPPDATA%\AnnounceFlow\logs\stream_attempts`. The collector copies rotated agent logs and attempts to export Windows power events from the past seven days by default. If Windows cannot provide them, the bundle records the collection error.

Compare events for the same session. `stream_heartbeat_expired` and `stream_agent_heartbeat_returned` report the heartbeat gap and time offline. `stream_desired_command_expired` identifies an unfulfilled panel command. Compare receiver stop reasons, exit classification, and restart events before attributing a restart. The sender liveness and command windows are in the [stream API](API.md#live-stream).

| Staging case | Procedure and expected evidence |
| --- | --- |
| Observation only | Leave `ANNOUNCEFLOW_XRUN_AUTO_RECOVERY_DRY_RUN=true` (default). With a live session and matching correlation ID, let the monitor observe a baseline in `logs/receiver_xrun_status.json`. Increase `alsa_xrun` by the threshold within the tracking window. Expect `stream_xrun_auto_restart_dry_run` with no receiver restart. |
| Real restart | Set dry-run to `false` on staging. Establish the counter baseline, then increase it by at least `ANNOUNCEFLOW_XRUN_RESTART_THRESHOLD` (default 100) within `ANNOUNCEFLOW_XRUN_RESTART_WINDOW_SECONDS` (default 300). Success emits `stream_xrun_auto_restart`. |
| Repeated increases | A successful restart resets tracking and starts a 60-second cooldown. Establish a new baseline and qualifying increase. A cooldown skip consumes no budget. After cooldown a fresh qualifying increase still requires budget, capped at three successful restarts per rolling hour. |
| Concurrent stop | The [restart race test](../tests/test_xrun_auto_restart.py) places a stop between the decision and execution. It checks the aborted outcome and that the receiver stays stopped. Use this deterministic test for that ordering. |

Restart telemetry includes correlation ID, window and total counts, peaks, threshold, reason, stream state, dry-run mode and restarts this hour. The event suffix distinguishes `aborted`, `failed`, `skipped_cooldown` and `skipped_throttled` from success.

## Compare receiver priority on hardware

The receiver requests a **−10 niceness adjustment** by default. Use `ANNOUNCEFLOW_STREAM_RECEIVER_NICE=0` for a baseline. The generated unit grants `CAP_SYS_NICE`. An older installed unit may need a field update with `DEPLOY_INSTALL_SYSTEMD_SERVICE=1`. A failed priority request logs `stream_receiver_priority_failed` and the receiver continues.

1. Check service health and one stream start/stop. With the boost enabled, look for `stream_receiver_priority_applied`.
2. Compare the interval between FFmpeg’s first input and output log markers across several comparable starts. Measure audible startup and the interruption for an announcement separately on the target hardware.
3. On the same device, compare underruns per streaming hour under similar load, with periodic announcements and ordinary panel activity. Count `SLOW_REQUEST` in `announceflow.log` and its rotations over the same time window. Ripgrep (`rg`) is optional and must be installed separately. Check the installed FFmpeg ALSA output device’s supported options before proposing a buffer change.
4. Extend the observation window if the comparison is ambiguous. Use the [session-specific runbook](#investigate-session-specific-xruns) for early or sustained xruns.

```bash
python3 diagnose.py "$MINUTES" --file logs/events.jsonl
python3 scripts/stream_telemetry_report.py --file logs/events.jsonl --since "$TS_UTC" --compact
```

## Investigate session-specific xruns

For early or sustained xruns, collect sender and receiver evidence for the same session. Record session duration, counts and burst timing alongside sender and receiver telemetry before assigning a cause.

1. Set `CID` to the session correlation ID. Run `python3 scripts/events_query.py --event stream_sender_health --contains "$CID"`. The first health-bearing heartbeat from the active sender starts the 60-second diagnostic window for that correlation ID. The service logs each health-bearing heartbeat from that sender during the window. Compare CPU, memory and Wi-Fi readings with the onset of xruns.
2. Inspect the **whole interval** between the receiver start and summary markers for that ID in `logs/stream_receiver_ffmpeg.log`, including rotations. FFmpeg uses `repeat+info` so repeated messages retain individual timestamps. Record whether errors arrived in bursts or persisted throughout the session.
3. The direct-start event `stream_start_api_request` records `device_id` and `device_name`. Match the sender and its Windows attempt report privately. Compare a clean and an affected session under similar conditions and record dated findings in the private field incident record.
