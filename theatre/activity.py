"""Turns raw events into lines that say what the user and the app did."""

import math

PRESS, MOVE, RELEASE = range(3)
# QEvent::Type
PHASES = {2: PRESS, 4: PRESS, 5: MOVE, 3: RELEASE, 92: PRESS, 87: MOVE, 93: RELEASE}
PHASES |= {194: PRESS, 195: MOVE, 196: RELEASE, 209: RELEASE}
TAP = 12
ERASER = 8


def gesture(points):
    first, last = points[0], points[-1]
    kind = first["input"]
    name = "eraser" if first.get("tool") == ERASER else {"touch": "finger", "mouse": "mouse"}.get(kind, kind)
    (x1, y1), (x2, y2) = ((round(p["x"]), round(p["y"])) for p in (first, last))
    if all(math.dist((first["x"], first["y"]), (p["x"], p["y"])) <= TAP for p in points):
        return f"{name} tap at {x1},{y1}"
    duration = round(last["t"] - first["t"])
    return f"{name} from {x1},{y1} to {x2},{y2}, {len(points)} points in {duration} ms"


def describe(event):
    match event.get("type"):
        case "app":
            return f"{event.get('name')} {event['data']}" if event.get("data") else str(event.get("name"))
        case "log":
            return f"{event.get('level')}: {event.get('text')}"
        case "loaded":
            return "app loaded" if event.get("ok") else "app failed to load"
        case "reload":
            return f"reload {event.get('version')}"
        case "start":
            return f"started, Qt {event.get('qt')}, screen {event.get('width')}x{event.get('height')}"
        case "window":
            return f"window {event.get('width')}x{event.get('height')}"
        case "image":
            return f"screen {event.get('screen')}" if event.get("screen") == event.get("as") else None
        case "lost":
            return f"lost {event.get('bytes')} bytes of events"


class Activity:
    """Feeds on events in order; a gesture becomes one line when it ends."""

    def __init__(self):
        self.open = {}

    def add(self, event):
        text = self.input(event) if event.get("type") == "input" else describe(event)
        return {"n": event["n"], "at": event["at"], "type": event["type"], "text": text} if text else None

    def input(self, event):
        kind = event.get("input")
        if kind == "key":
            return f"key {event.get('text') or event.get('key')}" if event.get("event") == 6 else None
        if kind == "wheel":
            return f"wheel {event.get('dx')},{event.get('dy')}"
        if event.get("synthesized"):
            return None
        if kind == "touch":
            if not event.get("points"):
                self.open.pop(kind, None)
                return None
            event = {**event, **event["points"][0], "t": event["t"]}
        phase = PHASES.get(event.get("event"))
        if phase == PRESS:
            self.open[kind] = [event]
        elif kind in self.open:
            self.open[kind].append(event)
            if phase == RELEASE:
                return gesture(self.open.pop(kind))
