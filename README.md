# AnnounceFlow

I built in-store audio for retail staff to run playlists, scheduled announcements and live Windows audio. The 6 October 2026 deployment record lists four locations.

Staff manage playback in a browser. Each Raspberry Pi plays saved audio with the PC offline, following configured trading hours and prayer pauses. The Windows agent streams PC audio to the same speakers.

Customer use is documented from January 2026. As sole engineer, I owned requirements, deployment and field support. Sender and receiver telemetry helped me diagnose interruptions. Field updates preserved music and schedules.

**Stack** · Python, Flask, SQLite, Linux (Raspberry Pi), Windows, UDP.

One store logged audio activity on **126 dates** from 25 July through the morning of 28 November 2026.

[Production results](#in-production) · [Architecture](#architecture) · [Field diagnostics](docs/OPERATIONS.md#read-a-field-dump) · [Case study](https://github.com/berkaybakac/announceflow-case-study)

## In production

| Store use in 2026 | What the logs show |
| --- | --- |
| Playlists | **2,719 playlist track starts**. One store logged 2,169 on 64 dates (6 July–3 October), the other 550 (25 July–28 November morning). |
| Announcements | At one store, **124 catalogued scheduled dispatches** matched player-start logs by filename within ten seconds (28 July–28 November morning). By 6 October, that store had logged **71 scheduled dispatches on 71 dates**. Its snapshot showed one daily 09:00 rule. |
| Prayer pauses | **227 playlist-state saves for prayer pauses** across two stores, 6 July–3 October and 25 July–6 October, respectively. |
| Live audio | **656.5 streaming hours across 682 sessions** reconstructed from a separate returned pilot’s application log, 13 March–24 August. |

Activity means a playlist start, catalogued announcement dispatch or grouped stream start.

[How to read the counts](docs/RELIABILITY.md#installed-data-and-field-measurements)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/operator-panel-dark.png">
  <img src="docs/images/operator-panel.png" alt="The timeline flags a noon overlap. The upcoming list shows two 12:00 announcements and a 12:15 track.">
</picture>

*With sample data, the panel flags two announcements scheduled for noon while music plays.*

## What it does

- **Media and playback.** Upload and preview audio, play selected tracks or the whole library, and control shuffle, repeat and volume. [Playlist routes](routes/playlist_routes.py#L39)
- **Scheduling and silence.** Use one-time or recurring schedules and see overlaps on day and week timelines. The Pi queues announcements for the shared speaker and applies trading hours and cached prayer times. [Queue test](tests/test_schedule_conflicts.py#L446) · [Silence policy](services/silence_policy.py#L67)
- **Live audio.** Send Windows system sound over the store LAN using WASAPI loopback. Announcements can pause the stream and the Pi can resume it after checking silence policy and whether the session is still eligible to resume. [Capture loop](agent/stream_client.py#L712) · [Interruption test](tests/test_schedule_conflicts.py#L790)

## Architecture

```mermaid
%%{init: {"flowchart": {"diagramPadding": 32}}}%%
flowchart TD
    B["Browser"] -->|HTTP controls| P["Pi service · Flask"]
    W["Windows agent · WASAPI"] <-->|HTTP control and heartbeat| P
    W -->|UDP PCM audio| R["Pi receiver · FFmpeg"]
    P -->|Receiver lifecycle| R
    P --> L["Scheduler and local player"]
    L --> S["ALSA output · Store speakers"]
    R --> S
```

| Part | Responsibility |
| --- | --- |
| Browser panel | Flask serves Jinja pages through Waitress. Playback controls load Alpine.js from a CDN. |
| Pi service | The scheduler coordinates mpg123 and live audio. SQLite stores catalog, schedules and player state. |
| Windows agent | Tkinter controls a sender that captures system output as mono 44.1 kHz, 16-bit PCM. |
| Pi receiver | FFmpeg feeds ALSA, with sender telemetry on UDP 5801 and device probing for output selection. |

## Engineering decisions

**Preserve playback intent across restarts.** I save playlist position and operator intent. A deliberate Stop survives restart. Shutdown disables track advance before stopping the audio children. When policy allows, the Pi tries the saved index among the available tracks, or the first track if the index is out of range. [Shutdown regression](tests/test_startup_playlist_restore.py#L185)

**Give competing announcements a turn.** I reject conflicting music schedules and queue overlapping announcements by due time. A prayer pause can hold an announcement until its deadline. [Prayer pause](tests/test_announcement_queue_backlog.py#L117)

**Bound live-audio recovery.** I sized the default packet for a 1,500-byte IPv4 link MTU. Recovery observes by default. Opt-in restarts have a 60-second cooldown, a three-per-hour budget and an operator Stop guard. [Sender sizing test](tests/test_stream_client_config.py#L67) · [Stop during recovery](tests/test_xrun_auto_restart.py#L546)

**Early placeholder defaults.** Early versions shipped placeholder defaults (an example admin password, a fixed session-signing key and recovery enabled); current versions generate a session-signing key when none is configured, require local admin provisioning, and leave recovery disabled by default.

## Field observability and diagnostics

I use sender and receiver telemetry to investigate interruptions. The incident report puts events, application logs and SQLite sessions on one timeline. The usage report groups receiver segments by stream ID. [Field dump procedure](docs/OPERATIONS.md#read-a-field-dump)

## Release engineering and CI

**Deploy updates while preserving store data.** Field updates preserve standard media, settings, caches and databases. Clean delivery clears designated content paths. The stamp records the checkout revision and deploy time. Tests exercise two historical database schemas. [Upgrade tests](tests/test_db_upgrade_from_old_versions.py#L33)

Run `python -m pytest -q` in the activated environment. Ubuntu CI defines Python 3.11 desktop and 3.13 Pi test jobs plus Ruff. Windows CI requires the packaged self-test to exit zero and report a pass. [Test workflow](.github/workflows/test.yml) · [Windows release workflow](.github/workflows/release-windows-agent.yml)

**How I work.** I use coding agents under repository rules, review and own each change, and turn field behavior into regression tests.

## Quick start

Use Python 3.11 and FFmpeg on macOS or Linux. Install mpg123 on Linux and `alsa-utils` on Raspberry Pi OS. macOS uses pygame from the Python requirements. For local development, restrict inbound TCP on the panel port (default 5001) to loopback with your firewall before launch. Follow the [trusted network setup](docs/OPERATIONS.md#network-trust-boundary).

From the repository root, run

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
