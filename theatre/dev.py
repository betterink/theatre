import base64
import contextlib
import functools
import hashlib
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

from theatre import build, pairing, session as sessions
from theatre.project import expand
from theatre.server import Server
from theatre.tablet import ROOT, USB, Tablet, choose, mac_address, ssh_host
from theatre.viewer import Viewer

POLL = 0.1
# Between looks for a host whose launcher is not up.
AWAY = 2
COMPUTER = socket.gethostname().partition(".")[0]
# Pen input, and no xovi in the app.
TABLET_ENV = {"QT_QPA_GENERIC_PLUGINS": "evdevtablet", "LD_PRELOAD": ""}


@contextlib.contextmanager
def uninterrupted():
    """Lets cleanup finish when Ctrl-C is pressed again."""
    previous = {number: signal.signal(number, signal.SIG_IGN) for number in (signal.SIGINT, signal.SIGTERM)}
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


@contextlib.contextmanager
def hooks(project, on, host, runner):
    """Runs the project's before and after commands. Lines before writes to $THEATRE_ENV become variables.

    $THEATRE_HOST is the address the app reaches this computer at.
    """
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "env"
        file.touch()
        variables = {"THEATRE_ENV": str(file), "THEATRE_ON": on, "THEATRE_HOST": host}

        def hook(command):
            runner(command, check=True, shell=True, cwd=project.root, env=os.environ | variables)

        try:
            if project.before:
                hook(project.before)
                variables |= dict(line.split("=", 1) for line in file.read_text().splitlines() if "=" in line)
            yield variables
        finally:
            if project.after:
                with uninterrupted():
                    hook(project.after)


def environment(project, on, variables):
    env = project.env | getattr(project, on).env
    return {key: expand(value, variables) for key, value in env.items()}


def arguments(project, on, variables):
    return [expand(arg, variables) for arg in [*project.args, *getattr(project, on).args]]


@contextlib.contextmanager
def serving(project, host, port, session, recording=None):
    modules = [(uri.replace(".", "/"), folder) for uri, folder in zip(project.modules, project.served())]
    app = project.served()[0] if project.app else None
    if recording:
        modules, app = recording.serve(modules, app)
    with Server(modules, (host, port), app, quiet=True, session=session, recording=recording) as server:
        thread = threading.Thread(target=server.serve_forever, args=(POLL,), daemon=True)
        thread.start()
        try:
            yield f"http://{host}:{server.server_port}/"
        finally:
            server.shutdown()


def run_on_mac(project, binary, connection, headless, variables, runner, output):
    with tempfile.TemporaryDirectory() as folder:
        for name, source in project.files.items():
            (Path(folder) / name).symlink_to((project.root / expand(source, variables)).resolve())
        env = os.environ | connection | {"QML_DISABLE_DISK_CACHE": "1", "QT_FORCE_STDERR_LOGGING": "1"}
        env |= {"QT_QPA_PLATFORM": "offscreen"} if headless else {}
        env |= environment(project, "mac", variables)
        args = arguments(project, "mac", variables)
        runner([str(binary), *args], check=False, cwd=folder, env=env, stdout=output, stderr=output)


def run_on_tablet(project, device, binary, connection, headless, variables, output):
    folder = f"{ROOT}/{project.name}"
    files = {f"{folder}/{name}": project.root / expand(source, variables) for name, source in project.files.items()}
    device.put(binary, f"{folder}/{binary.name}", "700")
    sent = []
    try:
        for remote, source in files.items():
            device.put(source, remote)
            sent.append(remote)
        env = connection | ({} if headless else TABLET_ENV) | environment(project, "tablet", variables)
        args = arguments(project, "tablet", variables)
        with device.running(f"{folder}/{binary.name}", env, args, headless):
            device.hold(output)
    finally:
        if sent:
            with uninterrupted():
                device.run("rm", "-f", *sent, check=False)


def manifest(project, variables):
    """Describes the project to the host, which runs the installed binary of a project with its own C++."""
    if project.app:
        return json.dumps({"name": project.name, "computer": COMPUTER, "native": False})
    built = build.binary_path(project, "tablet")
    files = {name: project.root / expand(source, variables) for name, source in project.files.items()}
    app = {
        "name": project.name,
        "computer": COMPUTER,
        "native": True,
        "binary": hashlib.sha256(built.read_bytes()).hexdigest() if built.is_file() else "",
        "args": arguments(project, "tablet", variables),
        "env": environment(project, "tablet", variables),
        "files": {name: base64.b64encode(file.read_bytes()).decode() for name, file in files.items()},
    }
    return json.dumps(app)


def run_on_host(host, find, url, session, app):
    """Opens the app on the host. Each time it closes, the launcher lists it to be opened again."""
    seen, offer = 0, False
    try:
        while True:
            with contextlib.closing(host):
                pairing.open_app(host, url, session.token if session else "", app, offer)
                print("listed on the tablet's launcher" if offer else "opened on the paired tablet", file=sys.stderr)
                while not host.closed(wait=0.2):
                    seen = session.print_log(seen, wait=1) if session else time.sleep(1)
            offer = True
            while not (host := find()):
                time.sleep(AWAY)
    finally:
        if session:
            session.print_log(seen, wait=0)


def dev(project, args, runner, recording=None):
    on_tablet = args.on == "tablet"
    pairable = on_tablet and not (args.tablet or args.headless or recording)
    paired = pairing.choose(args.device, input if sys.stdin.isatty() else None) if pairable else None
    host = args.host or (paired.address if paired else "127.0.0.1")
    if on_tablet and not paired:
        device = Tablet(choose(args.tablet), runner)
        device.check_free()
        host = args.host or mac_address(ssh_host(device.address))
    binary = None if paired else build.build(project, args.on, runner)
    with contextlib.suppress(KeyboardInterrupt), hooks(project, args.on, host, runner) as variables:
        env = environment(project, args.on, variables)
        session = None if args.no_record else sessions.create(project, args.on, args.headless, binary, env, recording)
        with output_of(session) as output, serving(project, host, args.port, session, recording) as url:
            print(f"{project.name}: serving {url}, Ctrl-C to stop", file=sys.stderr)
            if session:
                viewer = Viewer(session, args.viewer_port)
                threading.Thread(target=viewer.serve_forever, daemon=True).start()
                print(f"viewer {viewer.url}, recording to {session.folder}", file=sys.stderr)
                if args.open:
                    webbrowser.open(viewer.url)
            connection = {"THEATRE_SERVER": url} | ({"THEATRE_SESSION": session.token} if session else {})
            connection |= {"THEATRE_REPLAY": "1"} if recording else {}
            if paired:
                again = functools.partial(pairing.choose, args.device)
                run_on_host(paired, again, url, session, manifest(project, variables))
            elif on_tablet:
                run_on_tablet(project, device, binary, connection, args.headless, variables, output)
            else:
                run_on_mac(project, binary, connection, args.headless, variables, runner, output)
        return session


@contextlib.contextmanager
def output_of(session):
    if not session:
        yield None
        return
    with contextlib.closing(session), session.output() as output:
        yield output


def deploy(project, args, runner):
    device = Tablet(choose(args.tablet), runner)
    if not args.no_start:
        device.check_free()
    binary = build.build(project, "tablet", runner)
    folder = f"{ROOT}/apps/{project.name}"
    device.put(binary, f"{folder}/.next/{project.name}", "700")
    if project.app:
        device.put_folder(project.served()[0], f"{folder}/.next/app")
    device.install(folder, [project.name, *(["app"] if project.app else [])])
    print(f"installed {folder} on {device.address}")
    if not args.no_start:
        launch(project, device)


def host(args, runner):
    """Runs the host with its launcher, which waits for a paired computer."""
    if args.on == "mac":
        binary = build.host("mac", runner)
        with contextlib.suppress(KeyboardInterrupt):
            runner([str(binary)], check=False, env=os.environ | {"THEATRE_LISTEN": "127.0.0.1"})
        return
    device = Tablet(choose(args.tablet), runner)
    device.check_free()
    remote = f"{ROOT}/host/theatre-host"
    device.put(build.host("tablet", runner), remote, "700")
    if args.wifi:
        print("anyone on the Wi-Fi network can read the traffic; use a network you trust", file=sys.stderr)
    device.start(remote, TABLET_ENV | {"THEATRE_LISTEN": "0.0.0.0" if args.wifi else USB})
    print("the tablet shows a code; run: theatre pair")


def launch(project, device):
    folder = f"{ROOT}/apps/{project.name}"
    env = TABLET_ENV | ({"THEATRE_APP": f"{folder}/app"} if project.app else {}) | environment(project, "tablet", {})
    device.start(f"{folder}/{project.name}", env, arguments(project, "tablet", {}))
    print(f"started {project.name}; stop it with: theatre stop")


def start(project, args, runner):
    device = Tablet(choose(args.tablet), runner)
    device.check_free()
    launch(project, device)
