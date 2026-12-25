import contextlib
import shlex
import sys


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
