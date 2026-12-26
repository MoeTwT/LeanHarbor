"""Per-branch admission checks. They never suspend an active verification."""
from datetime import datetime, timezone
from pathlib import Path
import re
import threading
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


_LIMITS = {
    "day_build_threads": 64, "day_replay_threads": 64,
    "night_build_threads": 64, "night_replay_threads": 64,
    "max_cpu_percent": 100, "min_memory_mib": 1048576,
}
DEFAULTS = dict(schedule_timezone="UTC", schedule_start="", schedule_end="",
                **dict.fromkeys(_LIMITS, ""))
_HHMM = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")


def _zone(name):
    if name == "UTC":
        return timezone.utc
    if not re.fullmatch(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*", name):
        raise ValueError("Invalid schedule timezone")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, OSError, ValueError) as exc:
        raise ValueError("Invalid schedule timezone") from exc


def normalize(project):
    """Validate persisted values without accepting implicit zeroes or booleans."""
    values = {key: project.get(key, default) for key, default in DEFAULTS.items()}
    if any(not isinstance(v, str) or len(v) > 128 for v in values.values()):
        raise ValueError("Invalid schedule setting")
    _zone(values["schedule_timezone"])
    start, end = values["schedule_start"], values["schedule_end"]
    if (start or end) and (not _HHMM.fullmatch(start) or not _HHMM.fullmatch(end) or start == end):
        raise ValueError("Enter two different schedule times in HH:MM format")
    for key, maximum in _LIMITS.items():
        value = values[key]
        if value and (not re.fullmatch("[0-9]{1,7}", value) or not 1 <= int(value) <= maximum):
            raise ValueError(f"Invalid {key} (1–{maximum})")
        if value:
            values[key] = str(int(value))
    return values


class HostResources:
    """Host counters shared by all branches in this process, without sleeping."""

    def __init__(self, proc=Path("/proc"), clock=time.monotonic):
        self.proc = proc
        self.clock = clock
        self.lock = threading.Lock()
        self.previous = None
        self.percent = None

    def cpu(self):
        with self.lock:
            now = self.clock()
            previous = self.previous
            # Consecutive branches in one scheduler pass need the same result.
            if previous and 0 <= now - previous[0] < 1:
                return self.percent
            self.previous = self.percent = None
            try:
                with (self.proc / "stat").open() as data:
                    fields = data.readline().split()
                if len(fields) < 9 or fields[0] != "cpu":
                    return None
                # Linux includes guest times in user/nice. Don't count them twice.
                counters = list(map(int, fields[1:9]))
                if min(counters) < 0:
                    return None
            except (OSError, ValueError):
                return None
            total = sum(counters)
            busy = total - counters[3] - counters[4]
            self.previous = now, total, busy
            # Do not average over a long job, suspend or a counter reset.
            if previous and 1 <= now - previous[0] <= 30:
                ticks, active = total - previous[1], busy - previous[2]
                if ticks > 0 and 0 <= active <= ticks:
                    self.percent = 100 * active / ticks
            return self.percent

    def available(self):
        # Host headroom is distinct from the verify container's hard cgroup cap.
        try:
            with (self.proc / "meminfo").open() as data:
                for line in data:
                    if line.startswith("MemAvailable:"):
                        _, amount, unit = line.split()
                        if amount.isdecimal() and unit == "kB":
                            return int(amount) * 1024
                        break
        except (OSError, ValueError):
            pass
        return None


_HOST = HostResources()


def decide(project, *, now=None, resources=None):
    """A JSON-ready admission decision at one instant, with optional thread overrides."""
    result = dict(allowed=False, reason="invalid", timezone=None, local_time=None,
                  period=None, lean_num_threads=None, replay_threads=None,
                  cpu_percent=None, available_memory_bytes=None)
    try:
        cfg = normalize(project)
    except ValueError:
        return result
    zone = _zone(cfg["schedule_timezone"])
    local = datetime.now(zone) if now is None else now.astimezone(zone)
    clock = local.strftime("%H:%M")
    period = "day" if "08:00" <= clock < "20:00" else "night"
    result.update(timezone=cfg["schedule_timezone"], local_time=clock, period=period,
                  lean_num_threads=int(cfg[period + "_build_threads"] or 0) or None,
                  replay_threads=int(cfg[period + "_replay_threads"] or 0) or None)
    start, end = cfg["schedule_start"], cfg["schedule_end"]
    if start:
        inside = start <= clock < end if start < end else clock >= start or clock < end
        if not inside:
            result["reason"] = "window"
            return result

    host = _HOST if resources is None else resources
    if cfg["max_cpu_percent"]:
        cpu = result["cpu_percent"] = host.cpu()
        if cpu is None or cpu > int(cfg["max_cpu_percent"]):
            result["reason"] = "cpu_unknown" if cpu is None else "cpu"
            return result
    if cfg["min_memory_mib"]:
        available = result["available_memory_bytes"] = host.available()
        if available is None or available < int(cfg["min_memory_mib"]) * 1024**2:
            result["reason"] = "memory_unknown" if available is None else "memory"
            return result
    result.update(allowed=True, reason="ready")
    return result
