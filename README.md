# LaMetric Text Scheduler

A small Python/Docker service that reads a text schedule and pushes timed
notifications to a LaMetric Time device. It runs independently of the Flight
Radar container and can run beside it on the NAS.

## 1. Schedule format

Edit `data/schedule.txt`:

```text
HH:MM [N] [ICON] Notification text
```

- `HH:MM`: 24-hour local time.
- `N`: optional weekday number: Monday=1, Tuesday=2, ... Sunday=7. It can be
  written as `1` (legacy format) or `[1]`.
- If `N` is omitted, the message is sent every day.
- `ICON`: optional LaMetric icon ID in square brackets. Use `i` for a static
  icon or `a` for an animation, followed by the icon ID (for example,
  `[i8879]` or `[a1234]`). If omitted, `LAMETRIC_ICON` is used.
- Blank lines and lines starting with `#` are ignored.

Examples:

```text
13:45 The afternoon has started
08:00 1 Good morning - Monday only
10:30 [7] [a1234] Sunday reminder with an animated icon
17:00 [i8879] Daily reminder with a static icon
```

The weekday and icon tokens must appear in that order when both are present.
Existing entries using a bare weekday number continue to work.

## 2. Container environment variables

There is no `.env` file and no `env_file` dependency. Configure the values in
the container/project environment settings when creating the Docker Compose
project. The values are also listed under `environment` in `docker-compose.yml`.

| Variable | Default/example | Purpose |
|---|---:|---|
| `LAMETRIC_DEVICE_IP` | `192.168.1.100` | LaMetric Time IP address |
| `LAMETRIC_API_KEY` | `CHANGE_ME` | Local API key from LaMetric settings |
| `LAMETRIC_API_PORT` | `8080` | LaMetric local API TCP port |
| `LAMETRIC_URL` | empty | Optional full API URL override; normally leave empty |
| `NAS_HOST` | `192.168.1.10` | NAS LAN IP/hostname reachable by LaMetric |
| `TZ` | `Europe/Zurich` | Timezone used for the schedule and daily sound rotation |
| `SOUND_SERVER_PORT` | `8000` | TCP port serving MP3 files to LaMetric |
| `NOTIFICATION_INTERVAL_SECONDS` | `30` | Seconds between repeated notification pushes |
| `NOTIFICATION_REPETITIONS` | `10` | Number of notification pushes per scheduled message |
| `MESSAGE_REPETITIONS` | `3` | Number of times the message cycles within each notification |
| `FALLBACK_ALARM_ID` | `alarm1` | Built-in LaMetric alarm if custom playback fails |
| `LAMETRIC_ICON` | `i8879` | LaMetric icon ID displayed with the message |
| `POLL_SECONDS` | `1` | Scheduler clock-check interval |
| `LOG_LEVEL` | `INFO` | Python log level |

The default interval and notification repetition values produce pushes at
elapsed times 0, 30, 60, ..., 270 seconds. Each push repeats the message three
times without an added delay between message cycles, then the next push starts
at the configured interval. The sound plays once at the start of each push,
not once per message cycle.

**Port configuration note:** Docker Compose resolves the published NAS port
before the container starts. Therefore `SOUND_SERVER_PORT` is used both in the
container environment and in the `ports` mapping. When changing it, set the
Compose project variable `SOUND_SERVER_PORT` to the same value in your NAS
project/deployment settings. If your NAS interface only exposes per-container
environment variables and has no Compose project-variable field, change the
port number in the `ports` line of `docker-compose.yml` to match the
`SOUND_SERVER_PORT` container variable. The LaMetric must be able to access
`http://NAS_HOST:SOUND_SERVER_PORT/sounds/<filename>.mp3` over the LAN.

## 3. Sound behaviour

Put MP3 files in `sounds/`. Files are selected in alphabetical order. One
sound is selected for the whole calendar day; the next day advances to the
next file, then wraps to the beginning. The selected sound index and date are
persisted in `data/runtime_state.json`, so a container restart does not reset
the daily rotation.

LaMetric fetches a custom MP3 from an HTTP URL; the file is not uploaded inside
the notification request. This container serves the MP3s on
`SOUND_SERVER_PORT`. Allow inbound TCP access to that port from the local
network. The LaMetric API uses its local API port (`LAMETRIC_API_PORT`) with
Basic authentication `dev:<API key>`. Custom sound URLs require compatible
LaMetric firmware/API; a built-in alarm sound is configured as fallback.

## 4. Run with Docker Compose

From this directory:

```bash
docker compose up -d --build
docker compose logs -f
```

Stop:

```bash
docker compose down
```

Before deployment, replace the example values for `LAMETRIC_DEVICE_IP`,
`LAMETRIC_API_KEY`, and `NAS_HOST` in the Docker container environment
settings (or directly in the `environment` section of `docker-compose.yml`).
Do not put credentials in a public repository.

The container uses `restart: unless-stopped`, and the schedule, sound files,
and runtime state are bind-mounted so they survive image rebuilds.

For your NAS Docker GUI, create a project from this directory and deploy the
`docker-compose.yml`. Keep the folder structure together so the relative volume
mounts resolve.

## 5. Test

Add a schedule entry one or two minutes in the future, then watch:

```bash
docker compose logs -f lametric-text-scheduler
```

Check sound reachability from another LAN device:

```text
http://<NAS-IP>:<SOUND_SERVER_PORT>/sounds/<your-file>.mp3
```

## 6. Operational notes

- The scheduler checks the clock every second and reloads the schedule when
the file changes.
- Each schedule line is triggered at most once per local calendar day (or on
its configured weekday). Trigger records are persisted to avoid duplicate
firing after a restart.
- The scheduler uses local wall-clock time from `TZ`.
- If a notification delivery fails, it is logged and the remaining repeats
continue at their planned intervals.
- Avoid overlapping schedule entries if you do not want multiple notifications
to be active at the same time.
- Only MP3 files are served/selected.
