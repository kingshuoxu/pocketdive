"""Opt-in diagnostics for the disposable PocketDive Android fixture, not user screens."""
import json
from pathlib import Path
import time


class FixtureTrace:
    def __init__(self, path):
        self.path = Path(path)
        self.path.mkdir(mode=0o700, parents=True, exist_ok=False)
        self.start = time.monotonic_ns()
        self.events = []
        self.frames = {}

    def mark(self, event, **fields):
        self.events.append({"event": event, "host_ms": round((time.monotonic_ns() - self.start) / 1e6, 2), **fields})

    def frame(self, label, frame):
        self.frames[label] = frame
        self.mark(label, width=frame.width, height=frame.height)

    def flush(self):
        for label, frame in self.frames.items():
            (self.path / (label + ".png")).write_bytes(frame.png())
        a = self.frames.get("native-before")
        b = self.frames.get("native-after")
        if a and b:
            self.mark("native-frame-diff", **pixel_diff(a, b))
        (self.path / "timeline.json").write_text(json.dumps(self.events, indent=2) + "\n")


def pixel_diff(a, b):
    if (a.width, a.height) != (b.width, b.height):
        return {"dimensions_changed": True}
    if a.rgb == b.rgb:
        return {"changed_pixels": 0, "bbox": None, "max_channel_delta": 0}
    x0, y0, x1, y1, pixels, peak = a.width, a.height, -1, -1, 0, 0
    for i in range(0, len(a.rgb), 3):
        if a.rgb[i:i+3] == b.rgb[i:i+3]:
            continue
        y, x = divmod(i // 3, a.width)
        x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
        pixels += 1
        peak = max(peak, *(abs(a.rgb[i+j] - b.rgb[i+j]) for j in range(3)))
    return {"changed_pixels": pixels, "bbox": [x0, y0, x1, y1], "max_channel_delta": peak}
