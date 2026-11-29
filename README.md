# AnnounceFlow

AnnounceFlow gives retail staff one panel to play store music, schedule announcements and send live audio from a Windows PC to the speakers.
In use since January 2026, AnnounceFlow grew from three customer locations in the 8 September deployment snapshot to four in the 6 October 2026 snapshot.
One returned pilot logged 656.5 streaming hours across 682 sessions.

## In production

I owned AnnounceFlow end to end, from requirements and implementation to deployment and field support.

| What ran in stores | What the records show |
| --- | --- |
| Live audio | **656.5 streaming hours across 682 sessions** on one returned pilot. I reconstructed those sessions from its application log covering 13 March–24 August 2026, reviewed on 2 September. |
| Playlists | **2,719 playlist starts across two sites**, through 6 October at one and the morning of 28 November 2026 at the other. |
| Scheduled announcements | **124 scheduled announcements matched to player starts** at one site from 28 July to the morning of 28 November 2026, using the same catalogued announcement and a ten-second window after dispatch. |

**Stack** · Python, Flask, Waitress, Jinja, SQLite (WAL), Tkinter, FFmpeg, mpg123, ALSA and systemd.

![Operator panel: day timeline with announcements, the player and upcoming schedules](docs/images/operator-panel.png)

*The operator panel with synthetic data shows two announcements scheduled for noon, alongside the player and upcoming plans.*

## Architecture

Each store runs a Linux service on a Raspberry Pi. The Pi keeps playback and scheduling local, so stores can run saved music and announcements when the Windows sender goes offline. Staff can upload a recording and use the day or week timeline to see overlaps.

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
| Browser panel | Renders Jinja pages with CSS, JavaScript, Alpine.js and Flatpickr. Some assets load from external hosts. The Pi needs no Node build. |
| Pi service | Waitress serves Flask. The scheduler coordinates mpg123 playback and live-stream interruptions. SQLite stores the media catalog, schedules, playlist position and volume. |
| Windows agent | A Tkinter desktop window captures system output and sends mono 44.1 kHz, 16-bit PCM. Closing the window stops its sender and exits. |
| Pi receiver | Runs FFmpeg as a child process, feeds ALSA and collects sender telemetry on UDP 5801. The receiver probes ALSA devices so the analog output can be selected on each Pi. |

## Engineering decisions

**Remember what the operator wanted across a restart.** Both a deliberate stop and a service restart terminate the audio process. I persist the playlist, track index, loop setting and playback intent in SQLite. Shutdown disables track advance before child teardown while preserving that intent. On boot, the Pi checks local silence policy before restarting the saved track. A regression simulates mpg123 exiting during shutdown and checks that the index stays put. [Shutdown regression](tests/test_startup_playlist_restore.py#L185)

**Give competing announcements a turn at the speaker.** I reject conflicting music schedules and allow announcements to share a due time. The queue deduplicates by source, schedule and due minute, then orders entries by due time and insertion order. An announcement can interrupt a live stream. Prayer silence can hold a queued entry until its deadline, and closing time suppresses new entries. Tests hold an entry through an eight-minute prayer pause and dispatch a backlog in due-time order. [Prayer pause](tests/test_announcement_queue_backlog.py#L148) · [Dispatch order](tests/test_announcement_queue_backlog.py#L322)

**Size the audio packet and bound the cost of recovery.** I use 735 mono frames per packet by default. The 1,470-byte payload fits a 1,500-byte link MTU with ordinary IPv4 and UDP headers. On the Pi, repeated audio buffer underruns can trigger a receiver restart when recovery is enabled. A 60-second cooldown and a three-restart hourly budget limit disruption. A regression stops the stream between the restart decision and execution and checks that it stays stopped. [Sender sizing test](tests/test_stream_client_config.py#L67) · [Stop during recovery](tests/test_xrun_auto_restart.py#L546)

**Count the session the operator started.** A scheduled interruption can split one live stream across two receiver processes. In one October field dump, grouping by correlation ID reconciled 96 receiver segments to 82 streams while preserving total logged duration. [Session count test](tests/test_usage_report.py#L97)

## Field observability and diagnostics

From a field dump, I can trace what the scheduler and player did around a sender disconnect. The incident report joins UTC events, application logs and SQLite usage sessions in time order. Receiver summaries carry a correlation ID across interruptions, and the usage report totals playback and buffer faults. [Three-source timeline test](tests/test_incident_report.py#L134) · [Field dump procedure](docs/OPERATIONS.md#read-a-field-dump)

## Release engineering and CI

**Deploy updates while preserving store data.** I use SSH and rsync to update installed Pis while preserving media, configuration, caches and SQLite files. A separate `clean-delivery` profile clears media, logs, runtime contents and top-level database files. Deployment stamps record the revision and deploy time. I test in-place upgrades from the v1.0.0 and v2.2.0 database fixtures. [Upgrade tests](tests/test_db_upgrade_from_old_versions.py#L33)

Run `python -m pytest -q` in the activated environment. CI tests playback, scheduling, media and stream control on Python 3.11 with desktop dependencies and Python 3.13 with the Pi dependency profile. Ruff checks for undefined names and syntax errors. Windows releases require the packaged executable to pass its self-test. [Test workflow](.github/workflows/test.yml) · [Windows release workflow](.github/workflows/release-windows-agent.yml)

**How I work.** I use coding agents under repository rules, review and own each change, and turn field behavior into regression tests.

## Quick start

For development, use Python 3.11 with FFmpeg and mpg123. On Raspberry Pi OS install `ffmpeg`, `mpg123` and `alsa-utils`. The desktop agent uses Tk. Set the admin identity in a local `.env` or `config.json` before starting the panel. [Configuration and access](docs/OPERATIONS.md#configuration-and-access)

From the repository root on macOS or Linux, run

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r requirements-dev.txt
python main.py
```

Open the panel at `http://localhost:5001` by default.

## Reference

- [Operations guide](docs/OPERATIONS.md) — deploy an installed site with `field-update`, distribute the tagged Windows release and interpret a field dump.
- [API reference](docs/API.md) — endpoints, request formats and session requirements.
- [Reliability notes](docs/RELIABILITY.md) — timing windows, audio device selection, durable state and schema upgrades.

The source is shared for portfolio review, and Kadans has since succeeded AnnounceFlow. [Contribution policy](CONTRIBUTING.md)
