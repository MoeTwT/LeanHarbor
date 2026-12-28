"""Best-effort Linux resource samples for a Lean inspector or leanchecker invocation."""

import os
import time
from collections.abc import Callable
from pathlib import Path


def _number(path: Path) -> int | None:
    try:
        value = int(path.read_bytes())
        return value if value >= 0 else None
    except (OSError, ValueError):
        return None  # Includes cgroup v2's "max".


def _memory_files(proc: Path, root: Path) -> tuple[Path, Path]:
    """Resolve our own cgroup, preferring v1 memory on hybrid systems."""
    groups = (proc / "self/cgroup").read_text().splitlines()
    v1 = v2 = None
    for line in groups:
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        _, controllers, group = parts
        if not group.startswith("/") or ".." in Path(group).parts:
            continue
        if "memory" in controllers.split(","):
            v1 = Path(group)
        elif not controllers:
            v2 = Path(group)
    if v1:
        base, group = root / "memory", v1
        usage, limit = "memory.usage_in_bytes", "memory.limit_in_bytes"
    elif v2:
        base, group = root, v2
        usage, limit = "memory.current", "memory.max"
    else:
        raise ValueError("No accessible memory controller")
    directory = base / group.relative_to("/")
    if group != Path("/") and not (directory / usage).exists():
        # Docker may mount only a subtree of the controller. Never substitute
        # host-wide counters merely because the expected child is inaccessible.
        for line in (proc / "self/mountinfo").read_text().splitlines():
            fields = line.split()
            if len(fields) >= 5 and fields[4] == str(base):
                directory = base / group.relative_to(fields[3])
                break
    return directory / usage, directory / limit


def container_memory(proc=Path("/proc"), root=Path("/sys/fs/cgroup")):
    """Read this process's cgroup without depending on a running Lean job."""
    usage = limit = None
    status = "unknown"
    try:
        current, maximum = _memory_files(proc, root)
        usage = _number(current)
        raw = maximum.read_bytes().strip()
        if raw == b"max" or int(raw) >= 1 << 60:
            status = "unlimited"
        elif int(raw) > 0:
            limit = int(raw)
            status = "limited"
    except (OSError, ValueError):
        pass
    return dict(memory_bytes=usage, memory_limit_bytes=limit, limit_status=status)


def _checker(directory: Path, pgid: int, name: bytes) -> tuple[tuple[str, int], int, int, int] | None:
    # After the final ')' the first field is state (proc_pid_stat field 3).
    head, _, fields = (directory / "stat").read_bytes().rpartition(b") ")
    if head.partition(b" (")[2] not in ((b"lean", b"lh-inspect") if name == b"lean" else (name,)):
        return None
    fields = fields.split()
    if fields[0] in (b"Z", b"X", b"x") or int(fields[2]) != pgid:
        return None
    key = (directory.name, int(fields[19]))  # PID and start ticks, for PID reuse.
    ticks = int(fields[11]) + int(fields[12])
    rss = int(fields[21]) * os.sysconf("SC_PAGE_SIZE")
    high = 0
    try:
        for line in (directory / "status").read_bytes().splitlines():
            if line.startswith(b"VmHWM:"):
                high = int(line.split()[1]) * 1024
            elif line.startswith(b"VmRSS:"):
                rss = int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass  # stat still supplies current resident pages.
    return key, ticks, rss, high


class ReplayStats:
    """Sample checker processes in the new session, excluding Lake and helpers.

    CPU is 100% per core. The first sample and changes in group membership
    have no comparable CPU baseline. A missing process clears live fields
    and sampled_at, but peaks survive for this invocation.
    """

    def __init__(self, pid: int, *, inspector: bool = False, proc: Path = Path("/proc"),
                 cgroup: Path = Path("/sys/fs/cgroup"), clock: Callable[[], float] = time.monotonic):
        self.pgid = pid
        self.name = b"lean" if inspector else b"leanchecker"
        self.peak_maps: int | None = None
        self.proc = proc
        self.clock = clock
        self.previous: dict[tuple[str, int], int] = {}
        self.last: float | None = None
        self.peak_cpu: float | None = None
        self.peak_rss: int | None = None
        try:
            self.usage, self.limit = _memory_files(proc, cgroup)
        except (OSError, ValueError):
            self.usage = self.limit = None

    def sample(self) -> dict[str, float | int | None]:
        ticks: dict[tuple[str, int], int] = {}
        rss = high = 0
        maps = []
        try:
            for directory in self.proc.iterdir():
                if not directory.name.isdigit():
                    continue
                try:
                    row = _checker(directory, self.pgid, self.name)
                except (OSError, ValueError, IndexError, AttributeError):
                    continue  # Process exited, procfs restricted or data incomplete.
                if row:
                    key, used, resident, hwm = row
                    # vm.max_map_count applies to one process, never the sum
                    # across the group. Stream procfs and retain no addresses.
                    try:
                        with (directory / "maps").open("rb") as stream:
                            count = sum(chunk.count(b"\n") for chunk in iter(lambda: stream.read(65536), b""))
                        if count:
                            maps.append(count)
                    except OSError:
                        pass
                    ticks[key] = used
                    rss += resident
                    high = max(high, hwm)
        except OSError:
            ticks.clear()

        now = self.clock()
        cpu = None
        if ticks:
            # Peaks of separate processes need not occur simultaneously.
            self.peak_rss = max(self.peak_rss or 0, rss, high)
            if ticks.keys() == self.previous.keys() and self.last is not None and now > self.last:
                delta = sum(ticks.values()) - sum(self.previous.values())
                try:
                    hz = os.sysconf("SC_CLK_TCK")
                    if hz > 0 and delta >= 0:
                        cpu = round(100 * delta / hz / (now - self.last), 1)
                        self.peak_cpu = max(self.peak_cpu or 0, cpu)
                except (OSError, ValueError, AttributeError):
                    pass
        count = max(maps) if maps and ticks else None
        if count is not None:
            self.peak_maps = max(self.peak_maps or 0, count)
        self.previous, self.last = ticks, now
        usage = _number(self.usage) if self.usage else None
        limit = _number(self.limit) if self.limit else None
        if limit is not None and limit >= 1 << 60:
            limit = None  # v1 uses a page-aligned LONG_MAX for unlimited memory.
        return {
            "map_count": count, "peak_map_count": self.peak_maps,
            "max_map_count": _number(self.proc / "sys/vm/max_map_count"),
            "cpu_percent": cpu, "rss_bytes": rss if ticks else None,
            "peak_rss_bytes": self.peak_rss, "peak_cpu_percent": self.peak_cpu,
            "memory_bytes": usage, "memory_limit_bytes": limit,
            "sampled_at": int(time.time()) if ticks else None,
        }
