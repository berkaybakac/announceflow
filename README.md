# AnnounceFlow

AnnounceFlow is the in-store audio system I built so retail stores can run music and announcements locally. Its 6 October 2026 deployment record listed four locations.

Staff manage playlists and schedule announcements in a browser. Each store’s Raspberry Pi handles opening hours, prayer-time silences and playback with saved audio and schedules, even when the Windows PC is offline. For live audio, a Windows agent sends the PC’s sound straight to the store speakers without saving a recording on the Pi.

From the first documented customer use in January 2026, I owned the software, deployment and field support. Device telemetry helped me diagnose interruptions, and remote updates preserved each store’s music and schedules.

## In production

| What ran in stores | What the records show |
| --- | --- |
| Live audio | I reconstructed **656.5 streaming hours across 682 sessions** from one returned pilot’s application log for 13 March to 24 August 2026. |
| Playlists | Two sites logged **2,719 playlist track starts**, through 6 October and the morning of 28 November 2026, respectively. |
| Scheduled announcements | From 28 July to the morning of 28 November 2026, one site logged **124 dispatches matched to player starts** for the same announcement within ten seconds. |
| Daily schedule | One site logged **71 scheduled announcement dispatches on 71 distinct days** from 25 July through 6 October 2026. Its 6 October snapshot contained one daily 09:00 rule. |
| Prayer-time automation | Two installations logged **227 playlist pauses for prayer times** from 6 July to 3 October and from 25 July to 6 October 2026, respectively. |
| Audio activity | A field analysis found **126 local dates with audio activity** on one Pi, from 25 July through the morning of 28 November 2026. An activity date had a playlist start, a catalogued scheduled announcement dispatch or the start of a grouped live stream. |

**Stack** · Python, Flask, Waitress, Jinja, SQLite (WAL), Tkinter, FFmpeg, mpg123, ALSA and systemd.

![Operator panel: day timeline with announcements, the player and upcoming schedules](docs/images/operator-panel.png)

*The operator panel with synthetic data shows two announcements scheduled for noon, alongside the player and upcoming plans.*

## What it does

- **Store-local operation across sites.** Each Pi keeps its own library, schedules and playback state. [Local startup test](tests/test_startup_playlist_restore.py#L70)
- **Media library and playlists.** Upload and preview media, then play selected tracks or the whole library with shuffle and loop controls. [Playlist routes](routes/playlist_routes.py#L35)
- **Scheduling and speaker arbitration.** One-time and recurring jobs share the speakers. Due announcements queue and can interrupt a live stream. [Queue test](tests/test_announcement_queue_backlog.py#L322)
- **Prayer times and trading hours.** Apply local silence windows and opening hours before starting or resuming audio. [Silence policy](services/silence_policy.py#L67)
- **Live Windows audio.** Capture system sound with WASAPI loopback and send it over the store LAN without a media copy on the Pi. [Capture loop](agent/stream_client.py#L713)
- **Two operator interfaces.** Use the browser for timelines and settings and the Windows agent for live audio and playback controls. [Desktop controls](agent/agent.py#L1652)
- **Telemetry, diagnosis and recovery.** Trace interruptions across event, application and playback records, with bounded receiver recovery. [Incident timeline](tests/test_incident_report.py#L134)
- **Provisioning and releases.** Set up per-installation access and choose a deployment profile for staging, field updates or clean delivery. [Deployment profiles](deploy.sh#L26)

## Architecture

```mermaid
flowchart TD
    browser["Browser panel"] -->|HTTP commands| flask["Flask on the Pi"]
    agent["Windows agent"] <-->|HTTP commands and heartbeats| flask
    flask --> local["Player and scheduler"]
    agent --> capture["WASAPI loopback capture"]
    capture -->|UDP 5800| receiver["FFmpeg on the Pi"]
    local --> output["Shared ALSA output to store speakers"]
    receiver --> output
```

| Part | Responsibility |
| --- | --- |
| Browser panel | Jinja pages served by Flask and Waitress. |
| Pi service | The scheduler coordinates mpg123 and live audio. SQLite stores catalog, schedules and player state. |
| Windows agent | Tkinter controls a sender that captures system output as mono 44.1 kHz, 16-bit PCM. |
| Pi receiver | FFmpeg feeds ALSA, with sender telemetry on UDP 5801 and device probing for output selection. |

## Engineering decisions

**Preserve playback intent across restarts.** I persist playlist position and intent separately from the audio process. A deliberate stop stays stopped. The shutdown handler disables track advance before it stops its own audio children, and boot checks silence policy before restoring the saved track. [Shutdown regression](tests/test_startup_playlist_restore.py#L185)

**Give competing announcements a turn at the speaker.** I reject conflicting music schedules and queue overlapping announcements in due-time order. The queue can hold entries through prayer silence until their deadline. [Prayer pause](tests/test_announcement_queue_backlog.py#L148)

**Bound packet size and receiver recovery.** I sized the default audio payload to fit a 1,500-byte link MTU with IPv4 and UDP headers. Receiver recovery defaults to observation. Opt-in restarts have a 60-second cooldown, a three-restart hourly budget and an operator stop guard. [Sender sizing test](tests/test_stream_client_config.py#L67) · [Stop during recovery](tests/test_xrun_auto_restart.py#L546)

**Count the session the operator started.** A scheduled interruption can split one live stream across two receiver processes. In one October field dump, grouping by correlation ID reconciled 96 receiver segments to 82 streams while preserving total logged duration. [Session count test](tests/test_usage_report.py#L97)

## Field observability and diagnostics

From a field dump, I can trace what the scheduler and player did around a sender disconnect. The incident report joins UTC events, application logs and SQLite sessions. The usage report totals playback and buffer faults. [Field dump procedure](docs/OPERATIONS.md#read-a-field-dump)

## Release engineering and CI

**Deploy updates while preserving store data.** SSH and rsync updates preserve media, configuration, caches and databases. Clean delivery clears store content. Deployment stamps record the revision and time, and tests exercise upgrades from historical database fixtures. [Upgrade tests](tests/test_db_upgrade_from_old_versions.py#L33)

Run `python -m pytest -q` in the activated environment. Ubuntu CI exercises the Python 3.11 desktop and 3.13 Pi dependency profiles and runs Ruff. Windows releases require the packaged executable to exit successfully and report a passing self-test. [Test workflow](.github/workflows/test.yml) · [Windows release workflow](.github/workflows/release-windows-agent.yml)

**How I work.** I use coding agents under repository rules, review and own each change, and turn field behavior into regression tests.

## Quick start

For development, use Python 3.11, FFmpeg and mpg123. On Raspberry Pi OS also install `alsa-utils`. The Windows agent uses Tk.

From the repository root on macOS or Linux, run

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r requirements-dev.txt
python scripts/reset_admin_password.py --username '<panel-user>'
python main.py
```

Open the panel at `http://localhost:5001` by default. It serves plain HTTP on the LAN: see the [network trust boundary](docs/OPERATIONS.md#network-trust-boundary). [Configuration and access](docs/OPERATIONS.md#configuration-and-access)

## Reference

- [Operations guide](docs/OPERATIONS.md)
- [API reference](docs/API.md)
- [Reliability notes](docs/RELIABILITY.md)

AnnounceFlow ran independently in each store. Its successor added headquarters control across branches. [Kadans case study](https://github.com/berkaybakac/kadans-case-study) · [Contribution policy](CONTRIBUTING.md)

[AnnounceFlow case study](https://github.com/berkaybakac/announceflow-case-study)
