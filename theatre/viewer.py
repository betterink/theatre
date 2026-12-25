import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from theatre import control
from theatre.activity import Activity

LARGEST_INPUT = 1024 * 1024
PAGE = Path(__file__).with_name("viewer.html")
HELP = """GET /status                     run details, last event number, latest screen number
GET /screen.png                 latest screen; X-Theatre-Screen names its number
GET /screens/<number>.png       an earlier screen
GET /activity?since=N&wait=S    what the user and the app did, one JSON line each
GET /events?since=N&wait=S      every raw event, one JSON line each; at most limit=1000
GET /log?since=BYTES            the app's own output; X-Theatre-Next is the next since
POST /input                     act on the tablet, one JSON object per line:
    {"tap": [x, y]}                          tool is finger (default), pen or eraser
    {"stroke": [[x, y], ...], "tool": "pen"}
    {"tool": "finger", "phase": "down"|"move"|"up", "x": x, "y": y, "time": ms}
    {"text": "hello"} or {"key": "Enter"}
Coordinates are window pixels; /status names the window's size.
since is the n of the last line you have; wait holds the reply up to 30 s until there is more.
"""


class Viewer(ThreadingHTTPServer):
    """Shows a session to the browser and to agents on this computer only."""

    daemon_threads = True

    def __init__(self, session, port):
        try:
            super().__init__(("127.0.0.1", port), Handler)
        except OSError:
            super().__init__(("127.0.0.1", 0), Handler)
        self.session = session
        self.url = f"http://127.0.0.1:{self.server_port}/"
        self.activity = Activity()
        self.lines = []
        self.changed = threading.Condition()
        threading.Thread(target=self.follow, daemon=True).start()

    def follow(self):
        seen = 0
        while True:
            for line in self.session.since(seen, wait=30).splitlines():
                event = json.loads(line)
                seen = event["n"]
                if done := self.activity.add(event):
                    with self.changed:
                        self.lines.append(done)
                        self.changed.notify_all()

    def activity_since(self, number, wait):
        with self.changed:
            self.changed.wait_for(lambda: self.lines and self.lines[-1]["n"] > number, wait)
            return [line for line in self.lines if line["n"] > number]


class Handler(BaseHTTPRequestHandler):
    def is_local(self):
        """Another site's page must not read or control the session, by its own request or a name that resolves here."""
        hosts = [f"{name}:{self.server.server_port}" for name in ("127.0.0.1", "localhost")]
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and origin in [None, *(f"http://{host}" for host in hosts)]

    def do_POST(self):
        self.close_connection = True
        size = int(self.headers.get("Content-Length") or 0)
        if not self.is_local():
            return self.reply(403, b"")
        if self.path != "/input" or size > LARGEST_INPUT:
            return self.reply(404 if self.path != "/input" else 413, HELP.encode())
        try:
            lines = self.rfile.read(size).splitlines()
            events = [event for line in lines for event in control.translate(json.loads(line))]
        except (ValueError, TypeError, IndexError) as error:
            return self.reply(400, f"{error}\n\n{HELP}".encode())
        if not self.server.session.control(events):
            return self.reply(409, b"no app is listening for input\n")
        self.reply(204, b"")

    def do_GET(self):
        if not self.is_local():
            return self.reply(403, b"")
        url = urlsplit(self.path)
        session = self.server.session
        try:
            query = {key: int(value) for key, value in parse_qsl(url.query)}
        except ValueError:
            return self.reply(400, HELP.encode())
        since, wait = max(query.get("since", 0), 0), min(max(query.get("wait", 0), 0), 30)
        number = url.path.removeprefix("/screens/").removesuffix(".png")
        if url.path == "/":
            self.reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif url.path == "/status":
            self.reply(200, json.dumps(session.status()).encode(), "application/json")
        elif url.path == "/events":
            body = session.since(since, max(query.get("limit", 1000), 1), wait)
            self.reply(200, body, "application/x-ndjson")
        elif url.path == "/activity":
            lines = self.server.activity_since(since, wait)
            self.reply(200, "".join(json.dumps(line) + "\n" for line in lines).encode(), "application/x-ndjson")
        elif url.path == "/log":
            body = (session.folder / "app.log").read_bytes()[since:]
            self.reply(200, body, "text/plain; charset=utf-8", {"X-Theatre-Next": since + len(body)})
        elif url.path == "/screen.png" and session.screen:
            self.screen(session.screen)
        elif url.path.startswith("/screens/") and number.isdigit():
            self.screen(int(number))
        else:
            self.reply(404, HELP.encode())

    def screen(self, number):
        try:
            data = (self.server.session.folder / "screens" / f"{number}.png").read_bytes()
        except OSError:
            return self.reply(404, HELP.encode())
        self.reply(200, data, "image/png", {"X-Theatre-Screen": number})

    def reply(self, code, body, content_type="text/plain; charset=utf-8", headers={}):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in headers.items():
            self.send_header(name, str(value))
        self.end_headers()
        self.wfile.write(body)

    def log_request(self, *_):
        pass
