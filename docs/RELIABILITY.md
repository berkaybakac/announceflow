# Reliability notes

## What survives a restart

SQLite stores the track list, index, loop setting and the operator’s intent to keep playing. A successful track start saves its index. A manual stop records the playlist as inactive. During graceful shutdown, the service disables advancement in memory before stopping the audio child and preserves the saved intent. A temporary policy pause can likewise leave a playlist eligible for restoration.

At startup the Pi drops missing files, checks the index and evaluates working hours and cached prayer times without a network call. If playback is allowed, it resumes at the beginning of the saved track. Otherwise it hands the list to the scheduler for a later restore. Tests exercise both operator stop and service shutdown, including the child exiting while the service is stopping. [Startup restore tests](../tests/test_startup_playlist_restore.py) · [Shutdown tests](../tests/test_main_shutdown.py)

## Schedules and silence

- **Two clocks.** Wall time determines which schedules are due. A recurring minute can be missed if a scheduler tick stalls. A pending one-time job is eligible up to 120 seconds late, stays pending beyond that through 600 seconds, and can then be cancelled. The gap between announcements uses a monotonic clock. [Simulated day](../tests/test_scheduler_simulated_day.py) · [Clock adjustment tests](../tests/test_scheduler_ntp_skew.py)
- **One speaker.** Conflicting music schedules are rejected. Announcements can overlap on the calendar. The in-memory queue deduplicates by source, schedule ID and due UTC minute and orders by due time, then insertion order. The default gap after an announcement is 10 seconds and the default maximum queue delay is 900 seconds. An announcement can interrupt a live stream. Scheduled music is skipped during a stream. [Conflict tests](../tests/test_schedule_conflicts.py) · [Queue tests](../tests/test_announcement_queue_backlog.py)
- **Business hours.** Outside the configured window the scheduler stops playback and retains an active playlist for reopening. The operator’s saved volume is preserved. New announcements are suppressed. A manual playlist stop cancels the pending playlist resume.
- **Prayer windows.** Prayer silence can hold an eligible announcement until the window ends or the entry ages out. Times are cached locally. On a cache miss, an eligible network refresh tries EzanVakti at eMushaf, then AlAdhan using the Turkey/Diyanet method, then CollectAPI if a key is configured. With prayer automation enabled and times unavailable, set `prayer_times_fail_safe_on_unknown` to `true` to keep playback silent. Its default is `false`. [Silence policy](../services/silence_policy.py) · [Prayer pause and resume tests](../tests/test_prayer_pause_resume.py)
- **Volume during an interruption.** An announcement can temporarily play at the last nonzero volume while saved volume is muted. An explicit volume command cancels the override. After a live-stream interruption the resume worker rechecks silence policy, and a successful resume renews the heartbeat timer. [Volume contract](../tests/test_volume_state_contract.py) · [Heartbeat on resume](../tests/test_stream_service_heartbeat_resume.py)

## Media and the analog output

Uploads are probed for an audio stream and converted to verified MP3 when required. On Linux the mpg123 playback path also probes older files named `.mp3`. If it detects another codec, such as AAC in a renamed MP4, it converts to a temporary file, verifies the MP3 and replaces the original. Failed conversions attempt to remove partial output. [Upload tests](../tests/test_media_upload.py) · [Player](../player.py)

For local music, mpg123 tries the configured ALSA device and card, then `plughw:2,0`, `plughw:0,0`, `default`, and finally its own output choice. The live receiver has a separate selection path that detects and probes cards when no override is supplied. Check which card drives the analog jack on the target Pi. Card 0 can be HDMI. On Linux, UI volume 0–9 requests hardware mute and 10–100 maps to a request for 70–100% hardware volume on the Pi analog calibration curve. The resulting level depends on the selected card. [Receiver device tests](../tests/test_stream_receiver_device_resolution.py) · [Volume calibration tests](../tests/test_volume_calibration.py)

## Live audio and receiver recovery

The Windows sender’s default audio payload is 735 mono 16-bit frames, or 1,470 bytes. It can resample a device with a different capture rate to the receiver’s 44.1 kHz format. The Pi passes `ANNOUNCEFLOW_STREAM_UDP_FIFO` directly to FFmpeg’s UDP `fifo_size`. The application default, 22,310 units of 188 bytes, represents about 4 MiB of FIFO capacity. Check the option’s unit on the installed build with `ffmpeg -hide_banner -h protocol=udp`.

The receiver inherits the stream correlation ID or generates `local-{pid}-{epoch_ms}`. Each receiver summary includes duration, ALSA xruns (buffer underruns or overruns), UDP overruns, demux and connection errors, and a flag for a timeout draining FFmpeg stderr. The alert panel evaluates selected receiver death, exit, drain-timeout, ALSA, UDP and recovery dry-run events. Detecting an unexpected receiver death clears ownership and reports an error. [Receiver](../_stream_receiver.py) · [Alert rules](../services/audio_alert_service.py)

Recovery observes counter increases for the active session. By default it reports a qualifying increase and leaves the receiver running. When automatic restarts are enabled, an operator stop can cancel a pending restart. A successful restart consumes one unit of the hourly budget and starts a cooldown. [Restart regressions](../tests/test_xrun_auto_restart.py) · [Staging procedure](OPERATIONS.md#validate-receiver-recovery)

## Installed data and field measurements

A field update preserves the installed database files during transfer. Startup can migrate their schema and backfill media durations. Two test fixtures, from v1.0.0 and v2.2.0, go through initialization twice. The suite compares tables and columns with a fresh install and checks that media, schedules, playlist intent and volume survive. SQLite connections use WAL, foreign keys and a busy timeout for concurrent access by the panel and scheduler. [Historical schema tests](../tests/test_db_upgrade_from_old_versions.py) · [Deployment profile tests](../tests/test_deploy_profiles.py)

The player and stream service record elapsed sessions in SQLite at their stop paths, so those records survive log rotation. Usage reports group receiver segments sharing a correlation ID and add their durations. A daily scheduler summary counts music triggers and queued announcement starts separately. An absent source event can make a diagnostic metric unsupported. This distinction matters when reading dumps from earlier releases. [Usage report tests](../tests/test_usage_report.py) · [Diagnostic coverage tests](../tests/test_diagnose_unsupported_metrics.py)

The [production figures](../README.md#in-production) come from dated deployment records and audio logs. Playlist counts represent logged track starts. For scheduled dispatches matched to the player, the measurement pairs each dispatch with a start for the same catalogued announcement within ten seconds.

The application log rotates at 5 MB with five backups, structured events at 5 MB with ten backups, and the FFmpeg log at 2 MB with five backups by default. The parent rotates the event log and the receiver follows the active file. Before launching mpg123 the player attempts to terminate the child it still tracks. The receiver drains FFmpeg stderr on a separate thread, and the installed systemd unit uses control-group cleanup. [Field diagnostics](OPERATIONS.md#read-a-field-dump)
