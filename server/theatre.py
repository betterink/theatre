import argparse
import mimetypes
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

POLL = 0.1


def snapshot(roots):
    files = {}
    for root in roots:
        for directory, _, names in os.walk(root):
            for name in names:
                try:
                    stat = os.stat(os.path.join(directory, name))
                except FileNotFoundError:
                    continue
                files[directory, name] = stat.st_mtime_ns, stat.st_size
    return files


class Server(ThreadingHTTPServer):
    def __init__(self, modules, address, debounce=0.2, keepalive=15):
        super().__init__(address, Handler)
        self.modules = sorted(modules, key=lambda module: len(module[0]), reverse=True)
        self.debounce = debounce
        self.keepalive = keepalive
        self.files = snapshot(root for _, root in self.modules)
        self.reload_at = None
        self.reloads = 0
        self.changed = threading.Condition()

    def service_actions(self):
        files = snapshot(root for _, root in self.modules)
        if files != self.files:
            self.files, self.reload_at = files, time.monotonic() + self.debounce
        elif self.reload_at and time.monotonic() >= self.reload_at:
            self.reload_at = None
            with self.changed:
                self.reloads += 1
                print(f"reload {self.reloads}", file=sys.stderr)
                self.changed.notify_all()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = unquote(self.path.partition("?")[0])
        if path == "/events":
            return self.events()
        for prefix, root in self.server.modules:
            if path.startswith(f"/{prefix}/"):
                return self.get_module(prefix, root, PurePosixPath(path[len(prefix) + 2 :]))
        self.reply(404)

    def get_module(self, prefix, root, relative):
        if relative.name == "qmldir":
            directory = (root / relative.parent).resolve()
            if directory.is_relative_to(root) and directory.is_dir():
                return self.reply(200, f"prefer :/qt/qml/{prefix}/\n".encode())
        else:
            file = (root / relative).resolve()
            if file.is_relative_to(root) and file.is_file():
                content_type = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
                return self.reply(200, file.read_bytes(), content_type)
        self.reply(404)

    def events(self):
        seen = self.server.reloads
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        while True:
            with self.server.changed:
                self.server.changed.wait_for(lambda: self.server.reloads != seen, self.server.keepalive)
                reloads = self.server.reloads
            message = ": ping\n\n" if reloads == seen else f"event: reload\ndata: {reloads}\n\n"
            seen = reloads
            try:
                self.wfile.write(message.encode())
            except OSError:
                return

    def reply(self, code, body=b"", content_type="text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)


def parse_module(arg):
    uri, separator, directory = arg.partition("=")
    if not (uri and separator and Path(directory).is_dir()):
        raise argparse.ArgumentTypeError(f"expected URI=DIR with an existing DIR, got {arg!r}")
    return uri.replace(".", "/"), Path(directory).resolve()


def parser():
    parser = argparse.ArgumentParser(prog="theatre")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="serve QML modules and reload events to the dev client")
    serve.add_argument("--module", type=parse_module, action="append", required=True, metavar="URI=DIR")
    serve.add_argument("--host", default="10.11.99.2")
    serve.add_argument("--port", type=int, default=8431)
    return parser


def main():
    args = parser().parse_args()
    with Server(args.module, (args.host, args.port)) as server:
        print(f"serving http://{args.host}:{server.server_port}/", file=sys.stderr)
        try:
            server.serve_forever(POLL)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
