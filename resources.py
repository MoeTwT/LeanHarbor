"""Read-only Linux worker sizing. The plan may change concurrency, never proof scope."""
import os
from pathlib import Path

from replay_stats import _memory_files, _number
from scheduling import HostResources

_GIB = 1 << 30


def _ancestors(directory, root):
    """Visible ancestor limits also constrain a nested worker."""
    while directory == root or root in directory.parents:
        yield directory
        if directory == root:
            break
        directory = directory.parent


def _cpu_group(proc, root):
    unified = None
    for line in (proc / "self/cgroup").read_text().splitlines():
        fields = line.split(":", 2)
        if len(fields) != 3:
            continue
        _, controllers, group = fields
        if not group.startswith("/") or ".." in Path(group).parts:
            continue
        if "cpu" in controllers.split(","):
            for name in ("cpu", "cpu,cpuacct", "cpuacct,cpu"):
                if (root / name).is_dir():
                    return root / name, Path(group), False
        elif not controllers:
            unified = Path(group)
    if unified is None:
        raise ValueError("No CPU controller")
    return root, unified, True


def _cpu_count(proc, root):
    try:
        count = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        count = os.cpu_count() or 1
    try:
        base, group, unified = _cpu_group(proc, root)
        directory = base / group.relative_to("/")
        if not directory.is_dir():
            for line in (proc / "self/mountinfo").read_text().splitlines():
                fields = line.split()
                if len(fields) >= 5 and fields[4] == str(base):
                    directory = base / group.relative_to(fields[3])
                    break
    except (OSError, ValueError):
        return max(1, count)
    for path in _ancestors(directory, base):
        try:
            if unified:
                quota, period = map(int, (path / "cpu.max").read_bytes().split())
            else:
                quota = int((path / "cpu.cfs_quota_us").read_bytes())
                period = int((path / "cpu.cfs_period_us").read_bytes())
            if quota > 0 and period > 0:
                count = min(count, quota // period)
        except (OSError, ValueError):
            continue  # Includes v2 "max". A parent may still impose a quota.
    return max(1, count)


def _inactive(directory, unified):
    # Only discount inactive file pages, never anonymous or all cached pages.
    fields = {}
    try:
        with (directory / "memory.stat").open() as stream:
            for line in stream:
                name, value = line.split()
                if name in ("total_inactive_file", "inactive_file"):
                    fields[name] = max(0, int(value))
    except (OSError, ValueError):
        return 0
    if not unified and "total_inactive_file" in fields:
        return fields["total_inactive_file"]
    return fields.get("inactive_file", 0)


def _memory(proc, root):
    available = HostResources(proc).available()
    try:
        current, maximum = _memory_files(proc, root)
    except (OSError, ValueError):
        return None, available, True
    unified = current.name == "memory.current"
    base = root if unified else root / "memory"
    limits = []
    unknown = False
    for directory in _ancestors(current.parent, base):
        try:
            raw = (directory / maximum.name).read_bytes().strip()
            if raw == b"max" or int(raw) >= 1 << 60:
                continue
            limit = int(raw)
            if limit < 0:
                raise ValueError("Invalid memory limit")
        except (OSError, ValueError):
            # The unified host root normally has no memory.max.
            if directory == current.parent:
                unknown = True
            continue
        limits.append(limit)
        used = _number(directory / current.name)
        if used is None:
            unknown = True
            continue
        inactive = _inactive(directory, unified)
        # Counters are read separately. Ignore impossible data rather than
        # treating the entire working set as reclaimable.
        working = used - inactive if inactive <= used else used
        remaining = max(0, limit - working)
        available = remaining if available is None else min(available, remaining)
    return min(limits, default=None), available, unknown or available is None


def plan(limits, *, proc=Path("/proc"), cgroup=Path("/sys/fs/cgroup")):
    """Snapshot after schedule overrides. Explicit thread counts are upper bounds."""
    cpu = _cpu_count(proc, cgroup)
    limit, available, unknown = _memory(proc, cgroup)
    configured_build = limits.get("lean_num_threads")
    configured_replay = limits.get("replay_threads")
    build, replay = max(1, configured_build or 64), max(1, configured_replay or 64)
    reasons = []
    if max(build, replay) > cpu:
        reasons.append("cpu_limit")
    build, replay = min(build, cpu, 64), min(replay, cpu, 64)
    # Reserve a GiB for shared overhead. The per-thread estimates are sizing
    # heuristics, not bounds on the memory required to check a single proof.
    if unknown:
        reasons.append("memory_unknown")
        build = replay = 1
    elif available is not None:
        budget = max(0, available - _GIB)
        build_cap, replay_cap = max(1, budget // (2 * _GIB)), max(1, budget // (4 * _GIB))
        if build > build_cap or replay > replay_cap:
            reasons.append("memory_limit")
        build, replay = min(build, build_cap), min(replay, replay_cap)
    if available is not None and available < 3 * _GIB:
        reasons.append("low_memory")
    return {
        "configured_build_threads": configured_build,
        "configured_replay_threads": configured_replay,
        "build_threads": build,
        "replay_threads": replay,
        "cpu_count": cpu,
        "memory_limit_bytes": limit,
        "available_memory_bytes": available,
        "max_map_count": _number(proc / "sys/vm/max_map_count") or None,
        "reasons": reasons,
    }


def audit_batch_size(plan, setting="auto"):
    """Limit direct roots per process. Transitive Lean imports remain mandatory."""
    if setting not in ("", "auto"):
        if not setting.isascii() or not setting.isdecimal() or len(setting) > 5 or not 1 <= int(setting) <= 65535:
            raise ValueError("AUDIT_BATCH_SIZE must be auto or 1..65535")
        return int(setting)
    limit = plan.get("max_map_count") or 65530
    return 512 if limit <= 65536 else 1024 if limit <= 131072 else 2048
