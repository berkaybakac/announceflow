# HTTP API

The Pi serves the panel and API on one origin. Public `GET /api/health` identifies the installation before login and can expose the site label, device name or hostname. Use a trusted installation network and a neutral label. Other API routes and the agent download require a signed session. They redirect unauthenticated clients to login and restricted sessions to password change.

`POST /login` accepts form fields `username` and `password`. A successful admin login redirects to `/`. A separately provisioned recovery login redirects to `/change-password` and grants access only to password change and logout among the protected operations. Rejected credentials on a provisioned panel render the login form with HTTP 401. If local provisioning is required, the POST renders the login form with HTTP 409 and displays the provisioning command. After ten attempts in a 60-second window, further attempts from the same peer address return HTTP 429 with a retry interval. Success clears the counter. The panel requires installation-specific credentials. Recovery is disabled by default. Credential changes invalidate existing browser and agent cookies. The initiating browser receives a fresh cookie after a successful change. A completed recovery reset consumes the recovery credential. New passwords require at least eight characters. [Provisioning and rollback](OPERATIONS.md#configuration-and-access)

Playback and batch actions that take a body use JSON. Schedule creation and settings take form fields and usually redirect back to a panel page. Upload uses multipart form data. Braces in paths stand for integer IDs.

## Playback and diagnostics

| Method | Path | Request and result |
| --- | --- | --- |
| GET | `/api/health` | Returns `status`, player backend and volume, `scheduler.running`, installation identity and timestamp. Inspect the scheduler flag separately from `status`. |
| GET | `/api/now-playing` | Returns player state, saved and effective volume, and the local silence-policy decision. |
| GET | `/api/upcoming-schedules` | Lists pending one-time schedules with local display times. |
| GET | `/api/diagnose` | Summarizes the default event log. `minutes` defaults to 60. Missing source events mark metrics unsupported. An unreadable or missing log returns 404. |
| POST | `/api/play` | Play the catalog item identified by `media_id`. Set `library_preview` to true for a library preview. |
| POST | `/api/stop` | Stop playback, restore any volume override and clear the preview context. |
| POST | `/api/stop-preview` | Send `media_id`. Only the matching active preview stops. An obsolete stop returns `ignored: true`. |
| POST | `/api/volume` | Send one of `{"volume": 40}` (range 0–100) or `{"muted": true}` (boolean). Sending both or neither is invalid. Unmuting restores the last nonzero volume. |

An announcement may temporarily use the last nonzero volume while the saved volume is muted. A new operator volume command cancels that override.

Routes that parse JSON require an object. Malformed JSON, arrays, scalars and JSON null return 400. An empty request without a JSON content type returns 415 on `/api/play` and `/api/playlist/set`. Stream start, stream stop and playlist start-all accept an empty request.

## Playlists and media

| Method | Path | Request and result |
| --- | --- | --- |
| POST | `/api/playlist/set` | Set the track list from `media_ids`. Optional `loop` defaults to true and `shuffle` to false. |
| POST | `/api/playlist/play` | Start the selected list from the beginning. |
| POST | `/api/playlist/next` | Advance an active playlist. An inactive list stays stopped. |
| POST | `/api/playlist/stop` | Stop the playlist, clear the runtime list and save the stopped state. |
| POST | `/api/playlist/start-all` | Loop all music in the library. Accepts optional `shuffle`. A concurrent start-all request can return `reason: busy`. |
| GET | `/api/media/music` | Return the music catalog as `files` and `count`. |
| POST | `/api/media/upload` | Multipart `file` and `media_type` (`music` by default, or `announcement`). Accepts MP3, WAV, OGG, AIFF/AIF, FLAC, M4A, WMA, MP2 and Opus. The default request limit is 200 MiB including multipart overhead (413). Local audio is probed before cataloguing. Output names are reserved uniquely and failed catalog writes discard the output. The 15-second duplicate guard matches filename, type and byte count. Use `X-Requested-With: XMLHttpRequest` for handler JSON responses. The form redirects to the library. |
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

For specific times, send comma-separated `specific_times` in HH:MM. The default `schedule_type` is `specific`. For `schedule_type=interval`, the defaults are `start_time=09:00`, `end_time=18:00` and `interval_minutes=60`. The minimum interval is one minute.

## Live stream

| Method | Path | Request and result |
| --- | --- | --- |
| POST | `/api/stream/start` | With `X-Stream-Device-Id` or `X-Stream-Correlation-Id`, requests receiver start directly. Otherwise queues a panel command, optionally addressed by JSON `target_device_id`. |
| POST | `/api/stream/stop` | With `X-Stream-Device-Id`, requests receiver stop directly. Otherwise queues a panel command, also accepting `target_device_id`. |
| GET | `/api/stream/status` | Read stream state and ownership. |
| POST | `/api/stream/heartbeat` | Report sender state and command acknowledgements through headers. Returns `accepted`, `reason`, `status`, `owner_device_id` and pending control information. |
| GET | `/api/stream/alerts` | Evaluate selected recent audio events. Optional `window_minutes` selects the lookback. |

Device-ID starts assign an owner and arm the 15-second heartbeat timeout. Correlation-only starts have no owner. An accepted heartbeat arms or refreshes the timer. Agent presence expires after 20 seconds and panel commands after 45. The owner’s first health-bearing heartbeat starts a 60-second window per correlation ID. The service logs each such heartbeat during that window. Audio travels over UDP.

## Settings and distribution

| Method | Path | Request and result |
| --- | --- | --- |
| POST | `/api/settings/credentials` | Update `username` or supply a new `password` and matching `password_confirm` in the form. |
| POST | `/api/settings/working-hours` | Save `working_hours_start` and `working_hours_end` (HH:MM). Include the `working_hours_enabled` checkbox to enable. |
| GET | `/api/prayer-times/districts` | Look up districts for the `city` query parameter. An empty city returns an empty list. |
| POST | `/api/settings/prayer-times` | Save `prayer_times_city` and `prayer_times_district`. Include `prayer_times_enabled` to enable. A selected city requires a district. |
| GET | `/downloads/agent/latest` | Downloads `agent/releases/AnnounceFlowAgent.exe` as an attachment. If the executable is absent, redirects to Settings. |
