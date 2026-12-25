"""Turns what a browser or an agent sends into input for the app."""

import math
import time

GAP = 100
DOWN, MOVE, UP = "down", "move", "up"
PEN = {DOWN: 92, MOVE: 87, UP: 93}
TOUCH = {DOWN: 194, MOVE: 195, UP: 196}
STATE = {DOWN: 1, MOVE: 2, UP: 8}
POINTER = {"pen": 4, "eraser": 8}
LEFT = 1
# Qt::Key
KEYS = {"Escape": 0x01000000, "Tab": 0x01000001, "Backspace": 0x01000003, "Enter": 0x01000004}
KEYS |= {"Delete": 0x01000007, "Home": 0x01000010, "End": 0x01000011, "ArrowLeft": 0x01000012}
KEYS |= {"ArrowUp": 0x01000013, "ArrowRight": 0x01000014, "ArrowDown": 0x01000015}
KEYS |= {"PageUp": 0x01000016, "PageDown": 0x01000017}
TEXTS = {"Enter": "\r", "Tab": "\t", "Backspace": "\b"}


def number(value, low=-math.inf, high=math.inf):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError(f"expected a number, got {value!r}")
    return value


def point(tool, phase, x, y, at, pressure=0.5):
    x, y, at, pressure = number(x, -1e5, 1e5), number(y, -1e5, 1e5), number(at, 0, 2**53), number(pressure, 0, 1)
    if phase not in STATE:
        raise ValueError(f"phase is down, move or up, got {phase!r}")
    if tool == "finger":
        touch = {"id": 0, "state": STATE[phase], "x": x, "y": y, "pressure": 1}
        return {"input": "touch", "event": TOUCH[phase], "time": at, "points": [touch]}
    if tool not in POINTER:
        raise ValueError(f"tool is finger, pen or eraser, got {tool!r}")
    held = {"button": 0 if phase == MOVE else LEFT, "buttons": 0 if phase == UP else LEFT}
    event = {"input": "pen", "event": PEN[phase], "time": at, "x": x, "y": y, "tool": POINTER[tool], **held}
    return event | {"pressure": 0 if phase == UP else pressure, "tiltX": 0, "tiltY": 0, "rotation": 0}


def key(code, text, at):
    event = {"input": "key", "key": code, "text": text, "modifiers": 0, "repeat": False, "time": at}
    return [event | {"event": 6}, event | {"event": 7}]


def translate(message, now):
    """The events of one message sent at now. Raises ValueError for a message that makes no sense."""
    if not isinstance(message, dict):
        raise ValueError("expected an object")
    tool = message.get("tool", "finger")
    if "tap" in message:
        x, y = message["tap"]
        return [point(tool, DOWN, x, y, now), point(tool, UP, x, y, now + 60)]
    if "stroke" in message:
        points = [(x, y) for x, y in message["stroke"]]
        phases = [DOWN, *[MOVE] * (len(points) - 1), UP]
        points.append(points[-1])
        return [point(tool, phase, x, y, now + 10 * i) for i, (phase, (x, y)) in enumerate(zip(phases, points))]
    if "text" in message:
        # Qt names letters and digits by their upper-case code.
        return [event for each in str(message["text"]) for event in key(ord(each.upper()[0]), each, now)]
    if "key" in message:
        if message["key"] not in KEYS:
            raise ValueError(f"key is one of {', '.join(KEYS)}")
        return key(KEYS[message["key"]], TEXTS.get(message["key"], ""), now)
    pressure = message.get("pressure", 0.5)
    return [point(tool, message.get("phase"), message.get("x"), message.get("y"), message.get("time", now), pressure)]


def translate_all(messages):
    """The events of messages sent together, one after the other."""
    now, events = round(time.monotonic() * 1000), []
    for message in messages:
        events += translate(message, now)
        if events and "phase" not in message:
            now = events[-1]["time"] + GAP
    return events
