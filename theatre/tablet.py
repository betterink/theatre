import contextlib
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading

from theatre.build import HOME

OPTIONS = "ConnectTimeout=8", "ConnectionAttempts=1", "ServerAliveInterval=10", "ServerAliveCountMax=3"
SSH = ["ssh", *(part for option in OPTIONS for part in ("-o", option))]
UNIT = "theatre"
ROOT = "/home/root/theatre"
USB = "10.11.99.1"
DISPLAY = [
    "--setenv=QT_QPA_PLATFORM=epaper",
    "--setenv=QT_QUICK_BACKEND=epaper",
    "--property=ExecStartPre=/bin/systemctl stop xochitl",
    "--property=ExecStopPost=/bin/systemctl start xochitl",
    "--property=KillMode=control-group",
]
# The journal of the current run, until the unit ends.
FOLLOW = f"""run=$(systemctl show -p InvocationID --value {UNIT})
[ -n "$run" ] || {{ journalctl -u {UNIT} -n 50 -o cat; exit; }}
journalctl -f -n all -o cat _SYSTEMD_INVOCATION_ID=$run + UNIT={UNIT}.service INVOCATION_ID=$run & journal=$!
while systemctl is-active --quiet {UNIT}; do %s; done
sleep 1; kill $journal"""
WATCH = FOLLOW % "sleep 1"
# Stops the app when the Mac has been silent for a minute, so the display always comes back.
HOLD = FOLLOW % f"read -t 60 beat || systemctl stop {UNIT}"


def settings():
    file = HOME / "settings.json"
    return json.loads(file.read_text()) if file.is_file() else {}


def save_settings(**values):
    HOME.mkdir(mode=0o700, exist_ok=True)
    values = settings() | values
    file = HOME / "settings.json"
    file.touch(mode=0o600)
    file.write_text(json.dumps(values, indent=2) + "\n")


def destination(address):
    """An ssh destination for an alias, a host name or an IP address, with an optional port."""
    if "://" in address:
        return address
    user, _, host = address.rpartition("@")
    if ":" in host:
        return f"ssh://{user or 'root'}@{host}"
    return f"root@{host}" if not user and re.fullmatch(r"[\d.]+", host) else address


def ssh_host(address):
    result = subprocess.run(["ssh", "-G", address], capture_output=True, text=True, check=True)
    return re.search(r"^hostname (.*)$", result.stdout, re.MULTILINE)[1]


def choose(address=None):
    address = address or os.environ.get("THEATRE_TABLET") or settings().get("tablet")
    if not address:
        address = "rm" if ssh_host("rm") != "rm" else USB
    return destination(address)


def mac_address(host):
    """This computer's address on the route to the tablet."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect((host, 9))
        return probe.getsockname()[0]


class Tablet:
    def __init__(self, address, runner=subprocess.run):
        self.address = address
        self.runner = runner

    def run(self, *command, check=True, **options):
        return self.runner([*SSH, self.address, shlex.join(command)], check=check, **options)

    def check_free(self):
        code = self.run("systemctl", "is-active", "--quiet", UNIT, check=False).returncode
        if code == 255:
            sys.exit(f"cannot reach the tablet at {self.address}. Connect it, or name it: theatre connect ADDRESS")
        if code == 0:
            sys.exit(f"{UNIT} is already active on the tablet; stop it with: theatre stop --tablet {self.address}")

    def put(self, file, remote, mode="600"):
        folder, new = shlex.quote(os.path.dirname(remote)), shlex.quote(remote + ".new")
        script = f"umask 077; mkdir -p {folder} && cat > {new} && chmod {mode} {new} && mv {new} {shlex.quote(remote)}"
        with open(file, "rb") as source:
            self.runner([*SSH, "-C", self.address, script], check=True, stdin=source)

    def put_folder(self, folder, remote):
        old, new = shlex.quote(remote), shlex.quote(remote + ".new")
        script = f"rm -rf {new} && mkdir -p {new} && tar -xf - -C {new} && rm -rf {old} && mv {new} {old}"
        with tempfile.TemporaryFile() as archive:
            with tarfile.open(fileobj=archive, mode="w") as tar:
                tar.add(folder, arcname=".")
            archive.seek(0)
            self.runner([*SSH, "-C", self.address, script], check=True, stdin=archive)

    def start(self, binary, env, args=(), headless=False):
        command = ["systemd-run", "--collect", f"--unit={UNIT}", "--property=TimeoutStopSec=10"]
        command += [f"--property=WorkingDirectory={os.path.dirname(binary)}"]
        command += ["--setenv=QML_DISABLE_DISK_CACHE=1", "--setenv=HOME=/home/root"]
        command += ["--setenv=QT_QPA_PLATFORM=offscreen"] if headless else DISPLAY
        command += [f"--setenv={key}={value}" for key, value in env.items()]
        self.run(*command, binary, *args)

    def stop(self):
        self.run("systemctl", "stop", UNIT, check=False)

    def follow(self):
        self.runner([*SSH, self.address, WATCH], check=False)

    def hold(self, output=None):
        """Follows the app's log and keeps the app running until this process ends."""
        reader, writer = os.pipe()
        ended = threading.Event()

        def beat():
            with contextlib.suppress(OSError):
                while not ended.wait(1):
                    os.write(writer, b"\n")

        thread = threading.Thread(target=beat, daemon=True)
        thread.start()
        try:
            self.runner([*SSH, self.address, HOLD], check=False, stdin=reader, stdout=output, stderr=output)
        finally:
            ended.set()
            os.close(reader)
            thread.join()
            os.close(writer)

    @contextlib.contextmanager
    def running(self, binary, env, args=(), headless=False):
        """Runs the app, and stops it only if this call started it."""
        try:
            self.start(binary, env, args, headless)
        except subprocess.CalledProcessError:
            raise
        except BaseException:
            self.stop()
            raise
        try:
            yield
        finally:
            self.stop()

    def install(self, folder, names):
        """Swaps in the names staged in folder/.next. A failure restores the old ones."""
        script = f"""cd {shlex.quote(folder)} && rm -rf .previous && mkdir .previous || exit 1
restore() {{ for name in {shlex.join(names)}; do
[ ! -e ".previous/$name" ] || {{ rm -rf "$name"; mv ".previous/$name" "$name"; }}; done; exit 1; }}
for name in {shlex.join(names)}; do
[ ! -e "$name" ] || mv "$name" .previous/ || restore
mv ".next/$name" "$name" || restore; done"""
        self.runner([*SSH, self.address, script], check=True)


@contextlib.contextmanager
def tablet(args, url, runner):
    device = Tablet(destination(args.ssh), runner)
    binary = f"{ROOT}/{args.binary.name}/{args.binary.name}"
    device.check_free()
    device.put(args.binary, binary, "700")
    env = dict(variable.split("=", 1) for variable in args.env)
    holding = threading.Thread(target=device.hold, args=(subprocess.DEVNULL,), daemon=True)
    try:
        with device.running(binary, {"THEATRE_SERVER": url} | env, args.app_args, args.headless):
            holding.start()
            print(f"logs: theatre logs --tablet {args.ssh}", file=sys.stderr)
            yield
    finally:
        if holding.ident:
            holding.join()
