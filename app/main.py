#!/usr/bin/env python3
"""Schedule text notifications on a LaMetric Time device."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

APP_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", APP_DIR / "data"))
SCHEDULE_FILE = Path(os.getenv("SCHEDULE_FILE", DATA_DIR / "schedule.txt"))
SOUNDS_DIR = Path(os.getenv("SOUNDS_DIR", APP_DIR / "sounds"))
STATE_FILE = DATA_DIR / "runtime_state.json"

LAMETRIC_DEVICE_IP = os.getenv("LAMETRIC_DEVICE_IP", "").strip()
LAMETRIC_API_KEY = os.getenv("LAMETRIC_API_KEY", "").strip()
LAMETRIC_API_PORT = int(os.getenv("LAMETRIC_API_PORT", "8080"))
LAMETRIC_URL = os.getenv("LAMETRIC_URL", "").strip() or (
    f"http://{LAMETRIC_DEVICE_IP}:{LAMETRIC_API_PORT}/api/v2/device/notifications"
)
NAS_HOST = os.getenv("NAS_HOST", "").strip()
SOUND_SERVER_PORT = int(os.getenv("SOUND_SERVER_PORT", "8000"))
TIMEZONE_NAME = os.getenv("TZ", "Europe/Zurich")
POLL_SECONDS = max(1, int(os.getenv("POLL_SECONDS", "1")))
NOTIFICATION_INTERVAL_SECONDS = int(os.getenv("NOTIFICATION_INTERVAL_SECONDS", "30"))
NOTIFICATION_REPETITIONS = int(os.getenv("NOTIFICATION_REPETITIONS", "10"))
MESSAGE_REPETITIONS = int(os.getenv("MESSAGE_REPETITIONS", "3"))
FALLBACK_ALARM_ID = os.getenv("FALLBACK_ALARM_ID", "alarm1")
ICON_ID = os.getenv("LAMETRIC_ICON", "i8879")

if not 1 <= SOUND_SERVER_PORT <= 65535:
    raise ValueError("SOUND_SERVER_PORT must be between 1 and 65535")
if not 1 <= LAMETRIC_API_PORT <= 65535:
    raise ValueError("LAMETRIC_API_PORT must be between 1 and 65535")
if NOTIFICATION_INTERVAL_SECONDS < 1:
    raise ValueError("NOTIFICATION_INTERVAL_SECONDS must be at least 1")
if NOTIFICATION_REPETITIONS < 1:
    raise ValueError("NOTIFICATION_REPETITIONS must be at least 1")
if MESSAGE_REPETITIONS < 1:
    raise ValueError("MESSAGE_REPETITIONS must be at least 1")

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("lametric-scheduler")

# HH:MM [N] [ICON] text; N is 1=Monday ... 7=Sunday. Both N and ICON are optional.
# Weekdays accept the legacy bare form (e.g. "1") and the bracketed form ("[1]").
# Per-entry icons use LaMetric IDs in brackets, e.g. [i1234] or [a1234].
LINE_RE = re.compile(
    r"^(?P<hour>[01]\d|2[0-3]):(?P<minute>[0-5]\d)\s+"
    r"(?:(?:\[(?P<day_bracketed>[1-7])\]|(?P<day>[1-7]))\s+)?"
    r"(?:(?P<icon>\[[ia]\d+\])\s+)?"
    r"(?P<message>.+?)\s*$"
)


@dataclass(frozen=True)
class ScheduleEntry:
    line_number: int
    hour: int
    minute: int
    weekday: Optional[int]
    message: str
    icon: Optional[str] = None

    @property
    def identity(self) -> str:
        base = f"{self.line_number}:{self.hour:02d}:{self.minute:02d}:{self.weekday or 0}:{self.message}"
        return f"{base}:{self.icon}" if self.icon else base


def load_schedule() -> list[ScheduleEntry]:
    if not SCHEDULE_FILE.exists():
        log.warning("Schedule file %s does not exist; no messages scheduled", SCHEDULE_FILE)
        return []
    entries: list[ScheduleEntry] = []
    for line_number, raw in enumerate(SCHEDULE_FILE.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = LINE_RE.match(line)
        if not match:
            log.error("Invalid schedule line %s: %r (expected HH:MM [N] [ICON] message)", line_number, raw)
            continue
        day_value = match.group("day_bracketed") or match.group("day")
        weekday = int(day_value) if day_value else None
        icon_token = match.group("icon")
        entries.append(ScheduleEntry(
            line_number=line_number,
            hour=int(match.group("hour")),
            minute=int(match.group("minute")),
            weekday=weekday,
            message=match.group("message"),
            icon=icon_token[1:-1] if icon_token else None,
        ))
    return entries


def read_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def write_state(state: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temporary = STATE_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
    temporary.replace(STATE_FILE)


def sorted_sound_files() -> list[Path]:
    if not SOUNDS_DIR.exists():
        return []
    return sorted(
        p for p in SOUNDS_DIR.iterdir()
        if p.is_file() and p.suffix.lower() == ".mp3"
    )


def sound_for_today(now_date: date) -> Optional[Path]:
    """Advance once per calendar day; preserve the index across restarts."""
    sounds = sorted_sound_files()
    if not sounds:
        return None

    state = read_state()
    today = now_date.isoformat()
    last_date = state.get("sound_date")
    index = int(state.get("sound_index", 0)) % len(sounds)

    if last_date is None:
        index = 0
    else:
        try:
            days_elapsed = (now_date - date.fromisoformat(last_date)).days
            if days_elapsed > 0:
                index = (index + days_elapsed) % len(sounds)
        except (ValueError, TypeError):
            index = 0

    state["sound_date"] = today
    state["sound_index"] = index
    write_state(state)
    return sounds[index]


def sound_url(path: Path) -> str:
    if not NAS_HOST:
        raise RuntimeError("NAS_HOST must be set to a hostname/IP reachable by the LaMetric")
    return f"http://{NAS_HOST}:{SOUND_SERVER_PORT}/sounds/{quote(path.name)}"


def send_notification(message: str, sound: Optional[Path] = None, icon: Optional[str] = None) -> None:
    if not LAMETRIC_DEVICE_IP or not LAMETRIC_API_KEY:
        raise RuntimeError("Set LAMETRIC_DEVICE_IP and LAMETRIC_API_KEY in the container environment")
    model: dict = {
        "cycles": MESSAGE_REPETITIONS,
        "frames": [{"icon": icon or ICON_ID, "text": message[:256]}],
    }
    if sound is not None:
        model["sound"] = {
            "url": sound_url(sound),
            "type": "mp3",
            "fallback": {"category": "alarms", "id": FALLBACK_ALARM_ID},
        }

    payload = {
        "priority": "critical",
        "icon_type": "alert",
        "lifetime": NOTIFICATION_INTERVAL_SECONDS * 1000,
        "model": model,
    }
    request = Request(
        LAMETRIC_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    import base64
    token = base64.b64encode(f"dev:{LAMETRIC_API_KEY}".encode()).decode("ascii")
    request.add_header("Authorization", f"Basic {token}")
    try:
        with urlopen(request, timeout=10) as response:
            response.read()
            log.info("Sent LaMetric notification: %s", message)
    except HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"LaMetric returned HTTP {exc.code}: {body}") from exc
    except URLError as exc:
        raise RuntimeError(f"Could not reach LaMetric at {LAMETRIC_URL}: {exc}") from exc


def start_sound_server() -> ThreadingHTTPServer:
    # Serve the mounted sounds directory at /sounds/<filename>.
    class SoundHandler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(APP_DIR), **kwargs)

        def log_message(self, fmt, *args):
            log.debug("Sound server: " + fmt, *args)

    server = ThreadingHTTPServer(("0.0.0.0", SOUND_SERVER_PORT), SoundHandler)
    thread = threading.Thread(target=server.serve_forever, name="sound-http", daemon=True)
    thread.start()
    log.info("Sound files served on port %s", SOUND_SERVER_PORT)
    return server


def already_fired(today: str, identity: str) -> bool:
    state = read_state()
    if state.get("fired_date") != today:
        return False
    return identity in state.get("fired_entries", [])


def mark_fired(today: str, identity: str) -> None:
    state = read_state()
    if state.get("fired_date") != today:
        state["fired_date"] = today
        state["fired_entries"] = []
    fired = state.setdefault("fired_entries", [])
    if identity not in fired:
        fired.append(identity)
    write_state(state)


def run_entry(entry: ScheduleEntry, now: datetime, sound: Optional[Path]) -> None:
    log.info("Starting scheduled message from line %s", entry.line_number)
    for delivery in range(NOTIFICATION_REPETITIONS):
        if delivery:
            time.sleep(NOTIFICATION_INTERVAL_SECONDS)
        try:
            send_notification(entry.message, sound, icon=entry.icon)
        except Exception:
            log.exception("Delivery %s/%s failed for %r", delivery + 1, NOTIFICATION_REPETITIONS, entry.message)


def main() -> None:
    try:
        timezone = ZoneInfo(TIMEZONE_NAME)
    except Exception as exc:
        raise SystemExit(f"Invalid TZ value {TIMEZONE_NAME!r}: {exc}")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    server = start_sound_server()
    log.info(
        "Scheduler started; timezone=%s schedule=%s sound_port=%s interval=%ss repetitions=%s",
        TIMEZONE_NAME, SCHEDULE_FILE, SOUND_SERVER_PORT,
        NOTIFICATION_INTERVAL_SECONDS, NOTIFICATION_REPETITIONS,
    )
    current_schedule = load_schedule()
    schedule_mtime = SCHEDULE_FILE.stat().st_mtime if SCHEDULE_FILE.exists() else None
    active_threads: set[threading.Thread] = set()

    try:
        while True:
            if SCHEDULE_FILE.exists():
                mtime = SCHEDULE_FILE.stat().st_mtime
                if mtime != schedule_mtime:
                    current_schedule = load_schedule()
                    schedule_mtime = mtime
                    log.info("Schedule reloaded: %s entries", len(current_schedule))

            now = datetime.now(timezone)
            today = now.date().isoformat()
            weekday = now.isoweekday()
            for entry in current_schedule:
                if entry.weekday is not None and entry.weekday != weekday:
                    continue
                if (entry.hour, entry.minute) != (now.hour, now.minute):
                    continue
                if already_fired(today, entry.identity):
                    continue

                # Persist before starting so a restart cannot fire it twice.
                mark_fired(today, entry.identity)
                sound = sound_for_today(now.date())
                worker = threading.Thread(
                    target=run_entry, args=(entry, now, sound),
                    name=f"notification-{entry.line_number}", daemon=True
                )
                worker.start()
                active_threads.add(worker)

            active_threads = {t for t in active_threads if t.is_alive()}
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        log.info("Shutdown requested")
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
