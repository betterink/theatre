import argparse
import contextlib
import signal
import subprocess
import sys
from pathlib import Path

from theatre import build, project
from theatre.server import Server
from theatre.tablet import tablet

POLL = 0.1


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
    make = commands.add_parser("build", help="build this project")
    make.add_argument("--project", default=".", metavar="DIR", help="folder of theatre.toml or below it")
    make.add_argument("--on", choices=["tablet", "mac"], default="tablet")
    return parser


def interrupt(*_):
    raise KeyboardInterrupt


def main(argv=None, runner=subprocess.run):
    cli = parser()
    args = cli.parse_args(argv)
    if args.command == "build":
        return print(build.build(project.load(args.project), args.on, runner))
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
