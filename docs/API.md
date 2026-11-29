# HTTP API

The Pi serves the panel and the Flask blueprint paths below on the same origin. `GET /api/health` is public so the agent can identify an installation before login. Its identity response can expose a configured site label, device name or hostname. Keep the endpoint on the trusted installation network and configure a neutral site label. All other API endpoints and the agent download require a signed panel session. Protected requests redirect to login if unauthenticated, or to the password-change page when the session requires it.

`POST /login` accepts form fields `username` and `password`. A successful admin login redirects to `/`. A separately provisioned recovery login redirects to `/change-password` and grants access only to password change and logout among the protected operations. An incorrect login renders the login page with HTTP 200. After ten attempts in a 60-second window, further attempts from the same peer address return HTTP 429 with a retry interval. Success clears the counter. The panel requires installation-specific credentials and displays the local provisioning command until they are set. Recovery is disabled by default. Credential changes invalidate existing browser and agent cookies. The initiating browser receives a fresh cookie after a successful change. A completed recovery reset consumes the recovery credential. New passwords require at least eight characters. [Provisioning and rollback](OPERATIONS.md#configuration-and-access)

Playback and batch actions that take a body use JSON. Schedule creation and settings take form fields and usually redirect back to a panel page. Upload uses multipart form data. Braces in paths stand for integer IDs.

## Playback and diagnostics

| Method | Path | Request and result |
| --- | --- | --- |
| GET | `/api/health` | Returns `status`, player backend and volume, `scheduler.running`, installation identity and timestamp. Inspect the scheduler flag separately from `status`. |
| GET | `/api/now-playing` | Returns player state, saved and effective volume, and the local silence-policy decision. |
| GET | `/api/upcoming-schedules` | Lists pending one-time schedules with local display times. |
| GET | `/api/diagnose` | Summarizes the default event log. Optional query parameter `minutes` defaults to 60. Missing source events appear as unsupported metrics. |
| POST | `/api/play` | Play the catalog item identified by `media_id`. Set `library_preview` to true for a library preview. |
| POST | `/api/stop` | Stop playback, restore any volume override and clear the preview context. |
| POST | `/api/stop-preview` | Send `media_id`. Only the matching active preview stops. An obsolete stop returns `ignored: true`. |
| POST | `/api/volume` | Send one of `{"volume": 40}` (range 0–100) or `{"muted": true}` (boolean). Sending both or neither is invalid. Unmuting restores the last nonzero volume. |

An announcement may temporarily use the last nonzero volume while the saved volume is muted. A new operator volume command cancels that override.

JSON request bodies must be objects. Arrays, scalars, JSON null and malformed JSON return HTTP 400. Stream commands and playlist start-all still accept an empty request.

## Playlists and media

| Method | Path | Request and result |
| --- | --- | --- |
| POST | `/api/playlist/set` | Set the track list from `media_ids`. Optional `loop` defaults to true and `shuffle` to false. |
| POST | `/api/playlist/play` | Start the selected list from the beginning. |
| POST | `/api/playlist/next` | Advance an active playlist. An inactive list stays stopped. |
| POST | `/api/playlist/stop` | Stop the playlist, clear the runtime list and save the stopped state. |
| POST | `/api/playlist/start-all` | Loop all music in the library. Accepts optional `shuffle`. A concurrent start-all request can return `reason: busy`. |
| GET | `/api/media/music` | Return the music catalog as `files` and `count`. |
| POST | `/api/media/upload` | Multipart `file` and `media_type` (`music` by default, or `announcement`). The request limit defaults to 200 MiB including multipart overhead (HTTP 413). Audio probes and conversion use local files only. Concurrent names get unique paths and failed catalog writes discard the output. Duplicate submissions are guarded for 15 seconds. The panel redirects to the library. Send `X-Requested-With: XMLHttpRequest` for JSON. |
| POST or DELETE | `/api/media/{media_id}/delete` | Remove the media file and catalog entry. A stored path resolving outside the media root returns HTTP 400 and retains the entry. |
| POST | `/api/media/delete-batch` | Remove selected media using a JSON array in the `ids` field. |

## Scheduling

The panel uses local dates and 24-hour times. Schedule conversion uses `ANNOUNCEFLOW_TIMEZONE`, default `Europe/Istanbul`. Conflicting music schedules are rejected. Announcements can share a time and enter the dispatch queue. The day and week views mark overlaps, highlight related slots on hover and support zoom up to 500%. [Queue timing and silence policy](RELIABILITY.md#schedules-and-silence)

| Method | Path | Request and result |
| --- | --- | --- |
| POST | `/api/schedules/one-time` | Form fields `media_id`, `date`, `time` and optional `reason`. Creates a future one-time schedule. |
| POST | `/api/schedules/one-time/{schedule_id}/cancel` | Mark the schedule cancelled, keeping its record. |
| POST or DELETE | `/api/schedules/one-time/{schedule_id}/delete` | Delete the one-time schedule. |
| POST | `/api/schedules/one-time/delete-batch` | Delete one-time schedules using JSON `ids`. |
| POST | `/api/schedules/recurring` | Form fields `media_id`, `days_of_week` (nonempty JSON array of integers, Monday = 0 through Sunday = 6), optional `reason`, and the timing fields below. |
| POST | `/api/schedules/recurring/{schedule_id}/toggle` | Switch the recurring schedule between enabled and disabled, checking conflicts when enabling it. Redirects to the recurring schedule page. |
| POST or DELETE | `/api/schedules/recurring/{schedule_id}/delete` | Delete the recurring schedule. |
| POST | `/api/schedules/recurring/delete-batch` | Delete recurring schedules using JSON `ids`. |
| POST | `/api/schedules/recurring/delete-all-announcements` | Delete all recurring announcement schedules and redirect to the panel. |
| GET | `/api/schedules/day-slots` | Occupied slots for the supplied `date` (YYYY-MM-DD), defaulting to today. |
| GET | `/api/schedules/week-slots` | Occupied slots for the week containing the optional `date`. |

For specific times, send `schedule_type=specific` and comma-separated `specific_times`, such as `09:00,13:00`. For an interval, send `schedule_type=interval`, `start_time`, `end_time` and `interval_minutes`.

## Live stream

| Method | Path | Request and result |
| --- | --- | --- |
| POST | `/api/stream/start` | With `X-Stream-Device-Id` or `X-Stream-Correlation-Id`, requests receiver start directly. Otherwise queues a panel command, optionally addressed by JSON `target_device_id`. |
| POST | `/api/stream/stop` | With `X-Stream-Device-Id`, requests receiver stop directly. Otherwise queues a panel command, also accepting `target_device_id`. |
| GET | `/api/stream/status` | Read stream state and ownership. |
| POST | `/api/stream/heartbeat` | Report sender state and command acknowledgements through headers. Returns `accepted`, `reason`, `status`, `owner_device_id` and pending control information. |
| GET | `/api/stream/alerts` | Evaluate selected recent audio events. Optional `window_minutes` selects the lookback. |

One sender owns a live session. After the first accepted heartbeat, 15 seconds of silence can stop the live stream. Agent presence expires after 20 seconds and panel commands after 45 seconds. The first heartbeat carrying health data from the active owner starts a 60-second burst for that correlation ID. During the burst the service logs each health-bearing heartbeat from that owner. Audio samples travel over UDP.

## Settings and distribution

| Method | Path | Request and result |
| --- | --- | --- |
| POST | `/api/settings/credentials` | Update `username` or supply a new `password` and matching `password_confirm` in the form. |
| POST | `/api/settings/working-hours` | Save `working_hours_start` and `working_hours_end` (HH:MM). Include the `working_hours_enabled` checkbox to enable. |
| GET | `/api/prayer-times/districts` | Look up districts for the `city` query parameter. An empty city returns an empty list. |
| POST | `/api/settings/prayer-times` | Save `prayer_times_city` and `prayer_times_district`. Include `prayer_times_enabled` to enable. A selected city requires a district. |
| GET | `/downloads/agent/latest` | Downloads `agent/releases/AnnounceFlowAgent.exe` as an attachment. If the executable is absent, redirects to Settings. |
