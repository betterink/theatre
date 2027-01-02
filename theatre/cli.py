import argparse
import contextlib
import os
import signal
import subprocess
import sys
from pathlib import Path

from theatre import build, dev, pairing, project, replay
from theatre.server import Server
from theatre.tablet import Tablet, choose, destination, save_settings, tablet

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
    start = commands.add_parser("dev", help="build and run this project with live reload")
    make = commands.add_parser("build", help="build this project")
    deploy = commands.add_parser("deploy", help="build this project, install it on the tablet and start it")
    deploy.add_argument("--no-start", action="store_true", help="install only")
    commands.add_parser("start", help="start this project's installed app on the tablet")
    commands.add_parser("stop", help="stop the running app and give the display back")
    commands.add_parser("logs", help="follow the log of the running app")
    connect = commands.add_parser("connect", help="check and remember the tablet's address")
    connect.add_argument("address", help="IP address, IP:PORT, USER@HOST or ssh alias")
    host = commands.add_parser("host", help="start the app on the tablet that opens QML-only projects")
    host.add_argument("--wifi", action="store_true", help="accept computers on Wi-Fi, not only over USB")
    pair = commands.add_parser("pair", help="pair with the theatre host on the tablet")
    pair.add_argument("address", nargs="?", help="IP or IP:PORT shown on the tablet; default: a tablet found on the network, or the USB address")
    again = commands.add_parser("replay", help="repeat a recorded session and compare its screens")
    again.add_argument("session", nargs="?", help="session folder or name; default: the latest one")
    again.add_argument("--on", choices=["tablet", "mac"], help="default: where it was recorded")
    again.set_defaults(no_record=False)
    for command in start, make, again, deploy, commands.choices["start"]:
        command.add_argument("--project", default=".", metavar="DIR", help="folder of theatre.toml or below it")
    for command in start, make, host:
        command.add_argument("--on", choices=["tablet", "mac"], default="tablet")
    for name in "dev", "replay", "deploy", "host", "start", "stop", "logs":
        commands.choices[name].add_argument("--tablet", metavar="ADDRESS", help="default: the remembered tablet")
    for command in start, again:
        command.add_argument("--headless", action="store_true", help="run offscreen and leave the display alone")
        command.add_argument("--viewer-port", type=int, default=8430, help="port of the live viewer on this computer")
        command.add_argument("--open", action="store_true", help="open the viewer in a browser")
        command.add_argument("--host", help="address of this computer that the tablet can reach; found by default")
        command.add_argument("--port", type=int, default=8431)
    start.add_argument("--no-record", action="store_true", help="do not record input, events and logs")
    start.add_argument("--device", metavar="NAME", help="name or id of a tablet found on the network")
    return parser


def interrupt(*_):
    raise KeyboardInterrupt


def serve(args, runner):
    with Server(args.module, (args.host, args.port), args.app) as server:
        url = f"http://{args.host}:{server.server_port}/"
        print(f"serving {url}", file=sys.stderr)
        with tablet(args, url, runner) if args.command == "run" else contextlib.nullcontext():
            with contextlib.suppress(KeyboardInterrupt):
                server.serve_forever(POLL)


def connect(address, runner):
    result = Tablet(destination(address), runner).run("uname", "-m", check=False, capture_output=True, text=True)
    if result.returncode or result.stdout.strip() != "aarch64":
        sys.exit(f"no tablet at {address}: {result.stderr.strip() or result.stdout.strip()}")
    save_settings(tablet=address)
    print(f"remembered {address}")


def main(argv=None, runner=subprocess.run):
    cli = parser()
    args = cli.parse_args(argv)
    for number in signal.SIGTERM, signal.SIGHUP:
        signal.signal(number, interrupt)
    try:
        if args.command in ("serve", "run"):
            if not (args.module or args.app):
                cli.error("one of --module or --app is required")
            if args.app and any(f"{prefix}/".startswith("app/") for prefix, _ in args.module):
                cli.error("a module under URI app cannot be served together with --app")
            serve(args, runner)
        elif args.command == "connect":
            connect(args.address, runner)
        elif args.command in ("stop", "logs"):
            device = Tablet(choose(args.tablet), runner)
            device.stop() if args.command == "stop" else device.follow()
        elif args.command == "pair":
            pairing.pair(args.address)
        elif args.command == "host":
            dev.host(args, runner)
        elif args.command == "replay":
            replay.replay(project.load(args.project), args, runner)
        elif args.command == "build":
            print(build.build(project.load(args.project), args.on, runner))
        else:
            getattr(dev, args.command)(project.load(args.project), args, runner)
    except KeyboardInterrupt:
        sys.exit(130)
    except subprocess.CalledProcessError as error:
        if os.environ.get("THEATRE_DEBUG"):
            raise
        command = error.cmd if isinstance(error.cmd, str) else " ".join(error.cmd[:2])
        sys.exit(f"{command} failed with exit code {error.returncode}")
