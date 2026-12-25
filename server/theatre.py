import argparse
import contextlib
import mimetypes
import os
import re
import shlex
import signal
import subprocess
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
                except OSError:
                    continue
                files[directory, name] = stat.st_mtime_ns, stat.st_size
    return files


def app_qmldir(directory):
    files = sorted(file for file in directory.glob("*.qml") if re.fullmatch(r"[A-Z]\w*", file.stem, re.ASCII))
    return "".join(f"{file.stem} {file.name}\n" for file in files)


class Server(ThreadingHTTPServer):
    def __init__(self, modules, address, app=None, debounce=0.2, keepalive=15):
        super().__init__(address, Handler)
        self.modules = sorted(modules, key=lambda module: len(module[0]), reverse=True)
        self.app = app
        self.roots = [root for _, root in self.modules] + ([app] if app else [])
        self.debounce = debounce
        self.keepalive = keepalive
        self.files = snapshot(self.roots)
        self.reload_at = None
        self.boot = time.time_ns()
        self.reloads = 0
        self.changed = threading.Condition()

    def service_actions(self):
        files = snapshot(self.roots)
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
                qmldir = f"prefer :/qt/qml/{prefix}/\n"
                return self.get_file(root, PurePosixPath(path[len(prefix) + 2 :]), lambda _: qmldir)
        if self.server.app and path.startswith("/app/"):
            return self.get_file(self.server.app, PurePosixPath(path.removeprefix("/app/")), app_qmldir)
        self.reply(404)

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


def parse_module(arg):
    uri, _, directory = arg.partition("=")
    if not (uri and directory and Path(directory).is_dir()):
        raise argparse.ArgumentTypeError(f"expected URI=DIR with an existing DIR, got {arg!r}")
    return uri.replace(".", "/"), Path(directory).resolve()


def parse_app(arg):
    if not Path(arg).is_dir():
        raise argparse.ArgumentTypeError(f"expected an existing DIR, got {arg!r}")
    return Path(arg).resolve()


def parser():
    parser = argparse.ArgumentParser(prog="theatre")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="serve QML modules and reload events to the dev client")
    run = commands.add_parser("run", help="serve, and run a binary on the tablet until interrupted")
    run.add_argument("--binary", type=Path, required=True)
    run.add_argument("--ssh", default="rm", help="ssh destination of the tablet")
    run.add_argument("--env", action="append", default=[], metavar="KEY=VALUE", help="environment for the binary")
    run.add_argument("--headless", action="store_true", help="run offscreen and leave xochitl running")
    run.add_argument("app_args", nargs="*", metavar="-- ARG", help="arguments for the binary")
    for command in serve, run:
        command.add_argument("--module", type=parse_module, action="append", default=[], metavar="URI=DIR")
        command.add_argument("--app", type=parse_app, metavar="DIR", help="QML-only app for theatre-host")
        command.add_argument("--host", default="10.11.99.2")
        command.add_argument("--port", type=int, default=8431)
    return parser


@contextlib.contextmanager
def tablet(args, url, runner):
    name = args.binary.name
    unit = "theatre"
    directory = f"/home/root/theatre/{name}"

    def remote(*command, check=True):
        return runner(["ssh", args.ssh, shlex.join(command)], check=check)

    if remote("systemctl", "is-active", "--quiet", unit, check=False).returncode == 0:
        sys.exit(f"{unit} is already active; stop it with: ssh {args.ssh} systemctl stop {unit}")
    remote("mkdir", "-p", directory)
    runner(["scp", str(args.binary), f"{args.ssh}:{directory}/{name}"], check=True)
    command = ["systemd-run", "--collect", f"--unit={unit}", "--property=TimeoutStopSec=10"]
    command += [f"--setenv=THEATRE_SERVER={url}", "--setenv=QML_DISABLE_DISK_CACHE=1", "--setenv=HOME=/home/root"]
    command += [f"--setenv={variable}" for variable in args.env]
    if args.headless:
        command += ["--setenv=QT_QPA_PLATFORM=offscreen"]
    else:
        command += ["--setenv=QT_QPA_PLATFORM=epaper", "--setenv=QT_QUICK_BACKEND=epaper"]
        command += ["--property=ExecStartPre=/bin/systemctl stop xochitl"]
        command += ["--property=ExecStopPost=/bin/systemctl start xochitl", "--property=KillMode=control-group"]
    remote(*command, f"{directory}/{name}", *args.app_args)
    print(f"logs: ssh {args.ssh} journalctl -u {unit} -f", file=sys.stderr)
    try:
        yield
    finally:
        remote("systemctl", "stop", unit, check=False)


def interrupt(*_):
    raise KeyboardInterrupt


def main(argv=None, runner=subprocess.run):
    cli = parser()
    args = cli.parse_args(argv)
    if not (args.module or args.app):
        cli.error("one of --module or --app is required")
    if args.app and any(f"{prefix}/".startswith("app/") for prefix, _ in args.module):
        cli.error("a module under URI app cannot be served together with --app")
    for number in signal.SIGTERM, signal.SIGHUP:
        signal.signal(number, interrupt)
    with Server(args.module, (args.host, args.port), args.app) as server:
        url = f"http://{args.host}:{server.server_port}/"
        print(f"serving {url}", file=sys.stderr)
        with tablet(args, url, runner) if args.command == "run" else contextlib.nullcontext():
            try:
                server.serve_forever(POLL)
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
