# Deployment and operations

For a local development environment, follow the [Python 3.11 quick start](../README.md#quick-start). On a Pi, install `ffmpeg`, `mpg123` and `alsa-utils`. Tk is used by the Windows desktop agent.

## Deploy to a Raspberry Pi

Run [deploy.sh](../deploy.sh) from the repository root. Set `PI_HOST` to the Pi’s address and export `PI_USER` as its SSH account. The target is the account’s `announceflow/` directory. Default installation uses sudo for packages and service setup.

| Profile | Use | Command |
| --- | --- | --- |
| `standard` (default) | Development and staging | `./deploy.sh "$PI_HOST"` |
| `field-update` | Update an installed store | `DEPLOY_PROFILE=field-update ./deploy.sh "$PI_HOST"` |
| `clean-delivery` | Prepare hardware for a handoff that calls for erasing content | `DEPLOY_PROFILE=clean-delivery ./deploy.sh "$PI_HOST"` |

All profiles exclude `.env`, `.env.*`, `config.json`, `logs/`, `*.log` and `*.db` from rsync. **Field update** also excludes `media/`, `runtime/`, prayer and district caches, and the patterns `announceflow.db*`, `*.db-wal` and `*.db-shm`. Startup can migrate the database and backfill media durations. Clean delivery syncs application files before it attempts to stop the installed service. A stop failure aborts the wipe. After stopping the service, it empties `media/`, `logs/` and `runtime/` and deletes top-level SQLite files, sidecars and prayer and district caches. The wipe leaves configuration, credentials and top-level application logs in place. Rsync can still transfer top-level log rotations. If you relocate media, check the actual path against the transfer exclusions before a field update and against the wipe paths before a handoff. [Profile tests](../tests/test_deploy_profiles.py) · [Upgrade fixtures](../tests/test_db_upgrade_from_old_versions.py)

Deploy from the root of a fresh checkout of the intended commit. Stage only the reviewed matching agent, if required. The script multiplexes SSH, copies that working directory and the unit file, and stamps the checkout’s commit, nearest tag, branch and UTC time. The script provisions a missing signing-key entry in `.env`, sets mode 600, installs Pi-filtered Python requirements and configures persistent journald at `SystemMaxUse=200M` if its marker is absent.

Standard and clean delivery install OS audio packages and enable the systemd unit by default. It runs under the deployment account with audio-group access and control-group cleanup, and restarts after ten seconds. For each field-update switch, unset or 0 skips its install and an empty value enables it. A field update signals the matching process, relying on the installed supervisor. Set `DEPLOY_INSTALL_SYSTEMD_SERVICE=1` to install a revised unit or `DEPLOY_INSTALL_SYSTEM_DEPS=1` for OS packages.

**Verify installation.** The probe tries up to 15 times with a two-second wait after each failed attempt. It requires HTTP 200 and `status=ok`. A reported `scheduler.running` must be `true`. Match the new boot event’s commit and deploy time to the intended release. Check the printed backend and verify speaker output separately. Match the probe’s `web_port` in `config.json` (default 5001) to the effective service port, including any environment override or startup fallback.

## Windows release and distribution

CI builds and self-tests the EXE on `main` and `v*` tags. GitHub Releases are reserved for release notes. Stage an approved matching build in `agent/releases/AnnounceFlowAgent.exe` if available. To build and test a local copy, check out the intended revision on Windows. From the repository root, run the following in PowerShell with an active Python 3.11 environment. A source build uses the version in `agent/_version.py`, which defaults to `dev`. [Build workflow](../.github/workflows/build-windows-agent.yml) · [Tag workflow](../.github/workflows/release-windows-agent.yml)

```powershell
Set-Location .\agent -ErrorAction Stop
python -m pip install -r requirements-agent.txt
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed" }
python build_agent.py
if ($LASTEXITCODE -ne 0) { throw "Agent build failed" }

$exe = ".\dist\AnnounceFlowAgent.exe"
$report = New-TemporaryFile -ErrorAction Stop
try {
    $process = Start-Process -FilePath $exe -ArgumentList "--self-test", "`"$($report.FullName)`"" -Wait -PassThru -ErrorAction Stop
    if ($process.ExitCode -ne 0 -or -not (Select-String -LiteralPath $report.FullName -Pattern "^RESULT=PASS$" -CaseSensitive -Quiet)) {
        throw "Packaged agent self-test failed"
    }
    Copy-Item -LiteralPath $exe -Destination .\releases\AnnounceFlowAgent.exe -ErrorAction Stop
} finally {
    Remove-Item -LiteralPath $report.FullName
}
```

The Settings page serves the staged EXE from the deployment checkout. If you deploy from another machine, copy the tested EXE to the same path in its matching checkout. Use `field-update` for an installed site. If you staged an EXE, sign in to the panel and verify the download in Settings.

Enter the full installation URL and port in the agent. LAN discovery checks the expected installation ID when known and asks you to confirm a suggested address before signing in. The agent reads `agent_config.local.json` in its working directory and falls back to `agent_config.json`. Close the window to stop its sender and exit.

**Remembered credentials after upgrade.** Sign in once and select **Beni Hatırla** to save the password in the Windows keyring for that scheme, host and port. If the keyring write fails, the agent displays a warning and keeps the credentials in memory until it exits.

Logout acts on the current endpoint and leaves older credential records in place. To remove them, open **Credential Manager → Windows Credentials → Generic Credentials**. Expand the AnnounceFlowAgent entries and select **Remove** for each legacy account identified by a host or host and port without an HTTP scheme. In File Explorer, delete `%APPDATA%\AnnounceFlowAgent\credentials.json` if present. Earlier versions could store passwords in that file.

## Network trust boundary

Use AnnounceFlow on a trusted LAN only. The panel binds to every IPv4 interface by default and serves plain HTTP. Credentials and session cookies travel in cleartext on this connection. Limit inbound TCP on the panel port (default 5001) to operator and agent hosts using the device or network firewall. For a local quick start, allow loopback only. Keep the development debugger off on a shared LAN.

The stream receiver accepts unauthenticated UDP audio on its configured port (default 5800) and unauthenticated telemetry on the next port (default 5801). Allow both UDP ports only from authorized sender hosts. The public health endpoint intentionally discloses installation identity for agent discovery, including a site label or hostname. Use a neutral label. Browser writes rely on the signed session cookie with `HttpOnly` and `SameSite=Lax`. The panel sets `Secure` when the request scheme is HTTPS. Forms have no CSRF tokens. The browser loads scripts, styles and fonts from external providers. Saved audio and the Pi scheduler run locally.

## Configuration and access

Keep installation settings private in `config.json` and `.env`. When needed, the service generates a signing key and tries to save it to `config.json`. If saving fails, the key lasts for that run.

| Setting | Effect |
| --- | --- |
| `FLASK_SECRET_KEY` | Session signing key, at least 16 characters. A shorter override logs a warning and falls back to the installation key. |
| `ANNOUNCEFLOW_WEB_PORT` | Serve on this port. If the requested port is busy, startup tries 5001 when available. |
| `max_content_length` (config.json) | Maximum request body in bytes. Default 209715200 (200 MiB), including multipart overhead. Restart to apply. |
| `ANNOUNCEFLOW_STREAM_UDP_FIFO` | FFmpeg UDP buffer capacity in 188-byte units. Default 22310, about 4 MiB. Positive overrides are honored. |
| `ANNOUNCEFLOW_MEDIA_FOLDER` | Override the media directory |
| `ANNOUNCEFLOW_SCHEDULER_INTERVAL_SECONDS` | Override the scheduler tick interval |
| `ANNOUNCEFLOW_ALSA_DEVICE`, `ANNOUNCEFLOW_ALSA_CARD` | Prefer a device for playback or a card for playback and mixer control |
| `ANNOUNCEFLOW_LOG_DIR` | Directory for event and receiver output. Use `ANNOUNCEFLOW_EVENT_LOG_FILE` to override the event file. |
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

Recovery uses the normal sign-in form and opens a restricted password-change session. The admin account stays intact until the new password is saved. A successful reset disables recovery, removes its password, revokes earlier sessions and renews the initiating browser’s cookie. Provision recovery again for another use. [Login responses and limits](API.md#http-api)

**Rollback on an installed device.** Before starting an older binary, provision an installation-specific admin password, explicitly set `admin_recovery_enabled` to `false` in the retained config, and rotate the effective Flask signing key. Older versions supply their own defaults for missing keys and can accept old session cookies again. The previous panel understands the provisioned Werkzeug hash. Restore the installer expected by the previous download route if that release must serve downloads. A downgraded Windows agent reads its older settings file and may need the installation URL entered again.

## Read a field dump

From the repository root, export `PI_USER` as the device SSH account. Each completed dump contains `logs/` from the default installation directory and a consistent SQLite backup named `announceflow.db`. The top-level application logs (`announceflow.log*`) and release stamp (`release_stamp.json`) are included when present. The collector publishes a new directory for each successful run, removes incomplete local staging on error and removes the remote scratch file on exit. Collect relocated logs separately. The installed service opens `announceflow.db` in its working directory. Changing `database_path` in `config.json` has no effect. The collector excludes `config.json` and `.env`. Keep dumps private. Logs and databases may contain installation identifiers, media names and operator activity.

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
| Observation only | Leave `ANNOUNCEFLOW_XRUN_AUTO_RECOVERY_DRY_RUN=true` (default). With a live session and matching correlation ID, let one poll read `alsa_xrun=10` in `logs/receiver_xrun_status.json`, then 110 within the window at the default threshold. Expect `stream_xrun_auto_restart_dry_run` with no receiver restart. |
| Real restart | Set dry-run to `false` on staging. Establish a positive baseline, then increase it by at least `ANNOUNCEFLOW_XRUN_RESTART_THRESHOLD` (default 100) within `ANNOUNCEFLOW_XRUN_RESTART_WINDOW_SECONDS` (default 300). Success emits `stream_xrun_auto_restart`. |
| Repeated increases | A successful restart resets tracking and starts a 60-second cooldown. Establish a new positive baseline and qualifying increase. A cooldown skip consumes no budget. After cooldown a fresh qualifying increase still requires budget, capped at three successful restarts per rolling hour. |
| Concurrent stop | The [restart race test](../tests/test_xrun_auto_restart.py) places a stop between the decision and execution. It checks the aborted outcome and that the receiver stays stopped. Use this deterministic test for that ordering. |

Restart telemetry includes correlation ID, window and total counts, peaks, threshold, reason, stream state, dry-run mode and restarts this hour. The event suffix distinguishes `aborted`, `failed`, `skipped_cooldown` and `skipped_throttled` from success.

## Compare receiver priority on hardware

Use `ANNOUNCEFLOW_STREAM_RECEIVER_NICE=0` for the baseline and unset it or set `-10` for the candidate. The generated unit grants `CAP_SYS_NICE`. To refresh an older unit, set `DEPLOY_INSTALL_SYSTEMD_SERVICE=1` for a field update.

1. Restart the service after each setting change. Check health and do a stream start/stop. For the candidate, verify `stream_receiver_priority_applied`. If you see `stream_receiver_priority_failed`, the receiver continues. Check the unit before continuing the comparison.
2. Compare FFmpeg’s first-input to first-output interval across several comparable starts. Measure audible startup and announcement interruption separately on the target hardware.
3. Compare ALSA xruns per streaming hour on the same device under similar announcement and panel load. Count `SLOW_REQUEST` in application logs and rotations over the same window. Check the installed FFmpeg ALSA output options before testing a buffer change.
4. Extend the comparison if the result is ambiguous. Use the [session-specific runbook](#investigate-session-specific-xruns) for early or sustained xruns.

Capture the start before each run. For `diagnose.py`, set `MINUTES` to a lookback that reaches the start.

```bash
TS_UTC="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
# Exercise the receiver before reading its telemetry.
python3 diagnose.py "$MINUTES" --file logs/events.jsonl
python3 scripts/stream_telemetry_report.py --file logs/events.jsonl --since "$TS_UTC" --compact
```

## Investigate session-specific xruns

For early or sustained xruns, collect sender and receiver evidence for the same session. Record session duration, counts and burst timing alongside sender and receiver telemetry before assigning a cause.

1. Set `CID` to the session correlation ID. Run `python3 scripts/events_query.py --event stream_sender_health --contains "$CID"`. The first health-bearing heartbeat from the active sender starts the 60-second diagnostic window for that correlation ID. The service logs each health-bearing heartbeat from that sender during the window. Compare CPU, memory and Wi-Fi readings with the onset of xruns.
2. Within one receiver segment, subtract `stream_receiver_started.started_at` from `stream_receiver_summary.first_xrun_at` when both exist. Corroborate the onset and burst pattern in `logs/stream_receiver_ffmpeg.log` and its rotations, between that segment’s start and summary markers. `repeat+info` preserves repeated messages and timestamps.
3. The direct-start event `stream_start_api_request` records `device_id` and `device_name`. Match the sender and its Windows attempt report privately. Compare a clean and an affected session under similar conditions and record dated findings in the private field incident record.
