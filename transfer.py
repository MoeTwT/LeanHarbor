"""Live progress from Elan's terminal output and Mathlib's cache client."""
from collections import deque
import re
import time

_SIZE = r"(\d{1,14}(?:\.\d{1,4})?)\s*([KMGT]?i?B)"
_KNOWN = re.compile(_SIZE + r"\s*/\s*" + _SIZE + r"\s*\(\s*\d+\s*%\s*\)")
_UNKNOWN = re.compile(r"Total:\s*" + _SIZE + r"\s+Speed:")
_SPEED = re.compile(_SIZE + r"/s")
_BATCH = re.compile(r"Attempting to download (\d{1,10}) file")
_ATTEMPT = re.compile(r"Downloaded:\s*(\d{1,10})\s*file.*?attempted\s+(\d{1,10})/(\d{1,10})")
_ANSI = re.compile(r"\x1b(?:\[[0-9;]*[a-zA-Z]|\(B)")


def to_bytes(number, unit):
    return round(float(number) * 1024 ** "BKMGT".index(unit[0]))


class Transfer:
    """Parse bounded partial lines too: both tools overwrite a single line with CR."""

    def __init__(self, stage, publish, clock=time.monotonic):
        self.kind = "lean" if stage == "toolchain" else "mathlib"
        self.publish = publish
        self.clock = clock
        self.phase = "waiting"
        self.current = self.total = self.success = self.rate = None
        self.line = ""
        self.samples = deque(maxlen=12)
        self.changed = self.clock()
        self.last_write = None
        self.previous = None

    def reset(self, phase, total=None):
        self.phase = phase
        self.samples.clear()
        self.current = self.success = self.rate = None
        self.total = total
        self.changed = self.clock()

    def update(self, count, total, speed=None, success=None):
        now = self.clock()
        if self.phase != "downloading" or self.total != total or (
                self.current is not None and count < self.current):
            self.reset("downloading", total)
        if count != self.current:
            self.changed = now
            self.current = count
            if not self.samples or now - self.samples[-1][0] >= 0.5:
                self.samples.append((now, count))
        self.success = success
        if speed:
            self.rate = speed
        elif self.samples and now - self.samples[0][0] >= 1:
            start, initial = self.samples[0]
            self.rate = (count - initial) / (now - start)

    def parse(self, line):
        if self.kind == "lean":
            if "info: downloading " in line:
                self.reset("downloading")
            elif "info: installing " in line or "info: extracting " in line:
                self.reset("extracting")
            elif match := _KNOWN.search(line):
                rate = _SPEED.search(line, match.end())
                self.update(to_bytes(*match.groups()[:2]), to_bytes(*match.groups()[2:]) or None,
                            to_bytes(*rate.groups()) if rate else None)
            elif match := _UNKNOWN.search(line):
                rate = _SPEED.search(line, match.end())
                self.update(to_bytes(*match.groups()), None, to_bytes(*rate.groups()) if rate else None)
        elif match := _BATCH.search(line):
            self.reset("downloading", int(match[1]) or None)
        elif match := _ATTEMPT.search(line):
            success, count, total = map(int, match.groups())
            if 0 <= success <= count <= total and total:
                self.update(count, total, success=success)
        elif "decompressing " in line.lower() or line.startswith("Decompressed "):
            self.reset("extracting")

    def feed(self, text):
        if text:
            lines = re.split(r"[\r\n]", self.line + text)
            self.line = lines[-1][-512:]
            for line in lines:
                if line.strip():
                    self.parse(_ANSI.sub("", line[-512:]))
        self.tick()

    def tick(self):
        now = self.clock()
        stalled = self.phase == "downloading" and now - self.changed >= 60
        # A stalled transfer has no useful ETA, even if Elan's last rate was high.
        rate = self.rate if not stalled and self.phase == "downloading" else None
        eta = None
        if rate and self.total and self.current is not None:
            eta = max(0, round((self.total - self.current) / rate))
        data = dict(kind=self.kind, phase=self.phase, current=self.current, total=self.total,
                    unit="bytes" if self.kind == "lean" else "files", success=self.success,
                    speed=round(rate, 2) if rate else None, eta=eta, stalled=stalled)
        if data == self.previous:
            return
        if (self.previous and self.phase == self.previous["phase"]
                and (self.current is None or self.previous["current"] is not None)
                and not (self.total and self.current == self.total)
                and self.last_write is not None and now - self.last_write < 0.5):
            return
        self.publish(data)
        self.previous, self.last_write = data, now
