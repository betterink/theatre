import contextlib
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from theatre.build import HOME

SECRET = re.compile(r"TOKEN|KEY|SECRET|PASSWORD", re.IGNORECASE)


class Session:
    """One recorded run: details.json, events.jsonl, app.log and the QML files each reload served."""

    def __init__(self, folder, details, hidden=()):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, mode=0o700)
        (self.folder / "files").mkdir()
        (self.folder / "screens").mkdir()
        self.details = details
        self.screen = 0
        self.token = secrets.token_urlsafe(16)
        self.started = time.monotonic()
        self.hidden = sorted({value.encode() for value in hidden if len(value) >= 6}, key=len, reverse=True)
        self.write("details.json", json.dumps({"started": datetime.now().isoformat(), **details}, indent=2).encode())
        self.changed = threading.Condition()
        self.offsets = [0]
        self.window = None
        self.turned = 0
        self.listeners = []
        self.events = open(self.folder / "events.jsonl", "ab", buffering=0)
        self.log = open(self.folder / "app.log", "ab", buffering=0)

    def close(self):
        self.events.close()
        self.log.close()

    def write(self, name, data):
        (self.folder / name).write_bytes(self.redact(data))

    def redact(self, data):
        for value in self.hidden:
            data = data.replace(value, b"[hidden]")
        return data

    def clean(self, value):
        """Removes secrets from the strings of an event, which stays valid JSON."""
        if isinstance(value, str):
            return self.redact(value.encode(errors="replace")).decode()
        if isinstance(value, dict):
            return {key: self.clean(each) for key, each in value.items()}
        return [self.clean(each) for each in value] if isinstance(value, list) else value

    def add(self, *events):
        """Numbers and stores events in the order they arrive."""
        with self.changed:
            for event in events:
                numbered = {**event, "n": len(self.offsets), "at": round(time.monotonic() - self.started, 3)}
                line = json.dumps(self.clean(numbered), separators=(",", ":"), ensure_ascii=False).encode() + b"\n"
                self.events.write(line)
                self.offsets.append(self.offsets[-1] + len(line))
                if event.get("type") in ("window", "screen") and "width" in event:
                    self.window = [event.get("width"), event.get("height")]
                    self.turned = event.get("turned", self.turned)
            self.changed.notify_all()

    def control(self, events):
        """Passes input to the app. False when no app is listening."""
        with self.changed:
            for waiting in self.listeners:
                waiting += events
            self.changed.notify_all()
            return bool(self.listeners)

    def controls_for_app(self, keepalive):
        """Yields input as lines for one connected app, and an empty line when there is none for a while."""
        waiting = []
        with self.changed:
            self.listeners.append(waiting)
        try:
            yield b"\n"
            while True:
                with self.changed:
                    self.changed.wait_for(lambda: waiting, keepalive)
                    events = waiting.copy()
                    waiting.clear()
                yield b"".join(json.dumps(event).encode() + b"\n" for event in events) or b"\n"
        finally:
            with self.changed:
                self.listeners = [each for each in self.listeners if each is not waiting]

    def add_screen(self, number, png):
        (self.folder / "screens" / f"{number}.png").write_bytes(png)
        self.screen = number
        self.add({"type": "image", "screen": number, "as": number})

    def status(self):
        with self.changed:
            last = len(self.offsets) - 1
        return {**self.details, "folder": str(self.folder), "last_event": last, "screen": self.screen} | {
            "window": self.window,
            "turned": self.turned,
            "controllable": bool(self.listeners),
        }

    def since(self, number, limit=1000, wait=0):
        """Stored lines after an event number. Waits for one if there is none yet."""
        with self.changed:
            self.changed.wait_for(lambda: len(self.offsets) - 1 > number, wait)
            first = min(max(number, 0), len(self.offsets) - 1)
            last = min(first + limit, len(self.offsets) - 1)
            start, size = self.offsets[first], self.offsets[last] - self.offsets[first]
        with open(self.folder / "events.jsonl", "rb") as file:
            file.seek(start)
            return file.read(size)

    def keep_version(self, number, roots):
        """Stores what the server serves from now on, as {root: {path: hash}}."""
        version = {}
        for root in roots:
            paths = version[str(root)] = {}
            for path in Path(root).rglob("*"):
                if not path.is_file() or not path.resolve().is_relative_to(Path(root).resolve()):
                    continue
                with contextlib.suppress(OSError):
                    data = path.read_bytes()
                    name = hashlib.sha256(data).hexdigest()
                    if not (self.folder / "files" / name).exists():
                        (self.folder / "files" / name).write_bytes(data)
                    paths[str(path.relative_to(root))] = name
        (self.folder / f"version-{number}.json").write_text(json.dumps(version, indent=2))

    def print_log(self, seen, wait):
        """Prints log events after an event number, for an app whose output cannot be read. Returns the last number."""
        for line in self.since(seen, wait=wait).splitlines():
            event = json.loads(line)
            seen = event["n"]
            if event.get("type") == "log":
                text = f"{event.get('level')}: {event.get('text')}\n"
                self.log.write(text.encode())
                sys.stderr.write(text)
        return seen

    @contextlib.contextmanager
    def output(self):
        """A file to write the app's output to. Copies it to the terminal and app.log."""
        reader, writer = os.pipe()

        def copy():
            with open(reader, "rb", buffering=0) as source:
                while data := source.readline():
                    data = self.redact(data)
                    self.log.write(data)
                    sys.stderr.write(data.decode(errors="replace"))

        thread = threading.Thread(target=copy, daemon=True)
        thread.start()
        try:
            yield writer
        finally:
            os.close(writer)
            thread.join(2)


def git(root, *command):
    result = subprocess.run(["git", "-C", str(root), *command], capture_output=True)
    return result.stdout if result.returncode == 0 else b""


def create(project, on, headless, binary, env, recording=None):
    folder = HOME / "sessions" / project.name / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    details = {
        "project": project.name,
        "on": on,
        "headless": headless,
        "commit": git(project.root, "rev-parse", "HEAD").decode().strip(),
        "binary": hashlib.sha256(Path(binary).read_bytes()).hexdigest() if binary else "paired host",
        "args": [*project.args, *getattr(project, on).args],
        "replays": str(recording.folder) if recording else "",
        "env": sorted(env),
    }
    session = Session(folder, details, [value for name, value in env.items() if SECRET.search(name)])
    session.write("uncommitted.diff", git(project.root, "diff", "HEAD"))
    return session
