import contextlib
import hmac
import json
import mimetypes
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

LARGEST_POST = 64 * 1024 * 1024


def snapshot(roots):
    files = {}
    for root in roots:
        for directory, _, names in os.walk(root):
            for name in names:
                try:
                    stat = os.stat(os.path.join(directory, name))
                except OSError:
                    continue
                files[directory, name] = stat.st_mtime_ns, stat.st_size
    return files


def app_qmldir(directory):
    files = sorted(file for file in directory.glob("*.qml") if re.fullmatch(r"[A-Z]\w*", file.stem, re.ASCII))
    return "".join(f"{file.stem} {file.name}\n" for file in files)


class Server(ThreadingHTTPServer):
    def __init__(
        self, modules, address, app=None, debounce=0.2, keepalive=15, quiet=False, session=None, recording=None
    ):
        super().__init__(address, Handler)
        self.modules = sorted(modules, key=lambda module: len(module[0]), reverse=True)
        self.app = app
        self.roots = [root for _, root in self.modules] + ([app] if app else [])
        self.debounce = debounce
        self.keepalive = keepalive
        self.quiet = quiet
        self.session = session
        self.recording = recording
        self.restore = None
        self.files = snapshot(self.roots)
        self.reload_at = None
        self.boot = time.time_ns()
        self.reloads = 0
        self.changed = threading.Condition()
        self.keep_version()

    def keep_version(self):
        if self.session:
            self.session.keep_version(self.reloads, self.roots)

    def service_actions(self):
        if self.recording:
            if self.restore is not None:
                version, self.restore = self.restore, None
                self.recording.restore(version, self.roots)
                self.notify(version)
            return
        files = snapshot(self.roots)
        if files != self.files:
            self.files, self.reload_at = files, time.monotonic() + self.debounce
        elif self.reload_at and time.monotonic() >= self.reload_at:
            self.reload_at = None
            self.notify(self.reloads + 1)

    def notify(self, version):
        with self.changed:
            self.reloads = version
            self.keep_version()
            print(f"reload {self.reloads}", file=sys.stderr)
            self.changed.notify_all()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = unquote(self.path.partition("?")[0])
        if path == "/events":
            return self.events()
        if self.session_path() == "input":
            return self.controls()
        if self.server.recording and (name := self.session_path()):
            return self.get_recorded(name)
        for prefix, root in self.server.modules:
            if path.startswith(f"/{prefix}/"):
                qmldir = f"prefer :/qt/qml/{prefix}/\n"
                return self.get_file(root, PurePosixPath(path[len(prefix) + 2 :]), lambda _: qmldir)
        if self.server.app and path.startswith("/app/"):
            return self.get_file(self.server.app, PurePosixPath(path.removeprefix("/app/")), app_qmldir)
        self.reply(404)

    def controls(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        with contextlib.closing(self.server.session.controls_for_app(self.server.keepalive)) as lines:
            for line in lines:
                try:
                    self.wfile.write(line)
                except OSError:
                    return

    def get_recorded(self, name):
        recording, (kind, _, number) = self.server.recording, name.partition("/")
        if name == "replay":
            return self.reply(200, recording.script(), "application/x-ndjson")
        screen = recording.screen(int(number)) if kind == "screens" and number.isdigit() else None
        self.reply(200, screen.read_bytes(), "image/png") if screen else self.reply(404)

    def do_POST(self):
        name = self.session_path() or ""
        kind, _, number = name.partition("/")
        size = int(self.headers.get("Content-Length") or 0)
        numbered = ("screens", "versions") if self.server.recording else ("screens",)
        if name != "events" and not (kind in numbered and number.isdigit()) or size > LARGEST_POST:
            self.close_connection = True
            return self.reply(413 if size > LARGEST_POST else 404)
        body = self.rfile.read(size)
        if kind == "screens":
            self.server.session.add_screen(int(number), body)
            return self.reply(204)
        if kind == "versions":
            self.server.restore = int(number)
            return self.reply(204)
        try:
            events = [json.loads(line) for line in body.splitlines()]
            if not all(isinstance(event, dict) for event in events):
                raise ValueError
        except ValueError:
            return self.reply(400)
        self.server.session.add(*events)
        self.reply(204)

    def session_path(self):
        """What follows /session/<token>/, if the token is this session's."""
        _, _, path = self.path.partition("/session/")
        token, _, name = path.partition("/")
        session = self.server.session
        return name if session and hmac.compare_digest(token.encode(), session.token.encode()) else None

    def get_file(self, root, relative, qmldir):
        if relative.name == "qmldir":
            directory = (root / relative.parent).resolve()
            if directory.is_relative_to(root) and directory.is_dir():
                return self.reply(200, qmldir(directory).encode())
        else:
            file = (root / relative).resolve()
            if file.is_relative_to(root) and file.is_file():
                content_type = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
                return self.reply(200, file.read_bytes(), content_type)
        self.reply(404)

    def log_request(self, code="-", size="-"):
        if not self.server.quiet or int(code) >= 400:
            super().log_request(code, size)

    def events(self):
        seen, last = self.server.reloads, self.headers["Last-Event-ID"]
        missed = last and last != f"{self.server.boot}.{seen}"
        message = self.reload(seen) if missed else f"id: {self.server.boot}.{seen}\n\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        while True:
            try:
                self.wfile.write(message.encode())
            except OSError:
                return
            with self.server.changed:
                self.server.changed.wait_for(lambda: self.server.reloads != seen, self.server.keepalive)
                reloads = self.server.reloads
            message = ": ping\n\n" if reloads == seen else self.reload(reloads)
            seen = reloads

    def reload(self, number):
        return f"event: reload\nid: {self.server.boot}.{number}\ndata: {number}\n\n"

    def reply(self, code, body=b"", content_type="text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)
