import contextlib
import os
import signal
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from theatre import build
from theatre.project import expand
from theatre.server import Server
from theatre.tablet import ROOT, Tablet, choose, mac_address, ssh_host

POLL = 0.1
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
def hooks(project, on, runner):
    """Runs the project's before and after commands. Lines before writes to $THEATRE_ENV become variables."""
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "env"
        file.touch()
        variables = {"THEATRE_ENV": str(file), "THEATRE_ON": on}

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


@contextlib.contextmanager
def serving(project, host, port):
    modules = [(uri.replace(".", "/"), folder) for uri, folder in zip(project.modules, project.served())]
    app = project.served()[0] if project.app else None
    with Server(modules, (host, port), app, quiet=True) as server:
        thread = threading.Thread(target=server.serve_forever, args=(POLL,), daemon=True)
        thread.start()
        try:
            yield f"http://{host}:{server.server_port}/"
        finally:
            server.shutdown()


def run_on_mac(project, binary, url, headless, variables, runner):
    with tempfile.TemporaryDirectory() as folder:
        for name, source in project.files.items():
            (Path(folder) / name).symlink_to((project.root / expand(source, variables)).resolve())
        env = os.environ | {"THEATRE_SERVER": url, "QML_DISABLE_DISK_CACHE": "1", "QT_FORCE_STDERR_LOGGING": "1"}
        env |= {"QT_QPA_PLATFORM": "offscreen"} if headless else {}
        env |= environment(project, "mac", variables)
        args = [expand(arg, variables) for arg in project.args]
        runner([str(binary), *args], check=False, cwd=folder, env=env)


def run_on_tablet(project, device, binary, url, headless, variables):
    folder = f"{ROOT}/{project.name}"
    files = {f"{folder}/{name}": project.root / expand(source, variables) for name, source in project.files.items()}
    device.put(binary, f"{folder}/{binary.name}", "700")
    try:
        for remote, source in files.items():
            device.put(source, remote)
        env = {"THEATRE_SERVER": url} | ({} if headless else TABLET_ENV) | environment(project, "tablet", variables)
        device.start(f"{folder}/{binary.name}", env, [expand(arg, variables) for arg in project.args], headless)
        device.follow()
    finally:
        with uninterrupted():
            device.stop()
            if files:
                device.run("rm", "-f", *files, check=False)


def dev(project, args, runner):
    on_tablet = args.on == "tablet"
    host = args.host or "127.0.0.1"
    if on_tablet:
        device = Tablet(choose(args.tablet), runner)
        device.check_free()
        host = args.host or mac_address(ssh_host(device.address))
    binary = build.build(project, args.on, runner)
    with contextlib.suppress(KeyboardInterrupt), hooks(project, args.on, runner) as variables:
        with serving(project, host, args.port) as url:
            print(f"{project.name}: serving {url}, Ctrl-C to stop", file=sys.stderr)
            if on_tablet:
                run_on_tablet(project, device, binary, url, args.headless, variables)
            else:
                run_on_mac(project, binary, url, args.headless, variables, runner)


def deploy(project, args, runner):
    device = Tablet(choose(args.tablet), runner)
    if not args.no_start:
        device.check_free()
    binary = build.build(project, "tablet", runner)
    folder = f"{ROOT}/apps/{project.name}"
    device.put(binary, f"{folder}/{project.name}", "700")
    if project.app:
        device.put_folder(project.served()[0], f"{folder}/app")
    print(f"installed {folder} on {device.address}")
    if not args.no_start:
        launch(project, device)


def launch(project, device):
    folder = f"{ROOT}/apps/{project.name}"
    env = TABLET_ENV | ({"THEATRE_APP": f"{folder}/app"} if project.app else {}) | environment(project, "tablet", {})
    device.start(f"{folder}/{project.name}", env, [expand(arg, {}) for arg in project.args])
    print(f"started {project.name}; stop it with: theatre stop")


def start(project, args, runner):
    device = Tablet(choose(args.tablet), runner)
    device.check_free()
    launch(project, device)
