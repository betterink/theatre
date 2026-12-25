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

from theatre.build import HOME

SSH = ["ssh", "-o", "ConnectTimeout=8"]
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
while systemctl is-active --quiet {UNIT}; do sleep 1; done
sleep 1; kill $journal"""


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

    def follow(self, output=None):
        self.runner([*SSH, self.address, FOLLOW], check=False, stdout=output, stderr=output)


@contextlib.contextmanager
def tablet(args, url, runner):
    device = Tablet(destination(args.ssh), runner)
    binary = f"{ROOT}/{args.binary.name}/{args.binary.name}"
    device.check_free()
    device.put(args.binary, binary, "700")
    env = dict(variable.split("=", 1) for variable in args.env)
    device.start(binary, {"THEATRE_SERVER": url} | env, args.app_args, args.headless)
    print(f"logs: theatre logs --tablet {args.ssh}", file=sys.stderr)
    try:
        yield
    finally:
        device.stop()
