import platform
import subprocess
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
NATIVE = PACKAGE / "native" if (PACKAGE / "native").is_dir() else PACKAGE.parent
HOME = Path.home() / ".theatre"
SDK = "3.28.0.172/remarkable-production-image-5.8.203-ferrari-public"
IMAGE = "theatre-sdk:3.28.0.172"
HOST_OPTIONS = ["-DTHEATRE_BUILD_TESTS=OFF", "-DTHEATRE_BUILD_HOST=ON"]


def sdk_image(runner):
    if runner(["docker", "image", "inspect", IMAGE], check=False, capture_output=True).returncode == 0:
        return
    architecture = "aarch64" if platform.machine() == "arm64" else "x86_64"
    url = f"https://storage.googleapis.com/remarkable-codex-toolchain/{SDK}-{architecture}-toolchain.sh"
    runner(["docker", "build", "--build-arg", f"SDK_URL={url}", "-t", IMAGE, str(PACKAGE / "sdk")], check=True)


def cmake(source, folder, target, options, on, runner):
    folder.mkdir(parents=True, exist_ok=True)
    options = ["--no-warn-unused-cli", "-DCMAKE_BUILD_TYPE=Release", *options]
    if on == "mac":
        qt = subprocess.run(["brew", "--prefix", "qt"], capture_output=True, text=True, check=True).stdout.strip()
        options += [f"-DCMAKE_PREFIX_PATH={qt}", f"-DTHEATRE_DIR={NATIVE}"]
        runner(["cmake", "-S", str(source), "-B", str(folder), *options], check=True)
        runner(["cmake", "--build", str(folder), "--parallel", "--target", target], check=True)
        return
    sdk_image(runner)
    script = '. /opt/rm-sdk/environment-setup-*; target=$1; shift; cmake -B /build "$@" && '
    script += 'cmake --build /build --parallel --target "$target"'
    mounts = ["-v", f"{source}:/workspace:ro", "-v", f"{NATIVE}:/theatre:ro", "-v", f"{folder}:/build"]
    command = ["docker", "run", "--rm", *mounts, IMAGE, "sh", "-c", script, "sh", target]
    # The SDK replaces the certificate store that downloads need.
    options.append("-DCMAKE_TLS_CAINFO=/etc/ssl/certs/ca-certificates.crt")
    runner([*command, "-S", "/workspace", "-DTHEATRE_DIR=/theatre", *options], check=True)


def host(on, runner=subprocess.run):
    folder = HOME / "host" / on
    cmake(NATIVE, folder, "theatre-host", HOST_OPTIONS, on, runner)
    return folder / "host/theatre-host"


def binary_path(project, on):
    """Where a build puts the binary of a project that has its own C++."""
    target = getattr(project, on)
    if target.command:
        return project.root / target.binary
    return project.root / "build" / f"theatre-{on}" / (target.binary or project.build.binary)


def build(project, on, runner=subprocess.run):
    """Builds the project for the Mac or the tablet and returns its binary."""
    if project.app:
        return host(on, runner)
    target = getattr(project, on)
    if target.command:
        runner(target.command.replace("{theatre}", str(NATIVE)), check=True, shell=True, cwd=project.root)
    else:
        folder = project.root / "build" / f"theatre-{on}"
        options = [*project.build.options, *target.options]
        cmake((project.root / project.build.source).resolve(), folder, project.build.target, options, on, runner)
    binary = binary_path(project, on)
    if not binary.is_file():
        sys.exit(f"the build did not produce {binary}")
    # ELF header: 64-bit little-endian for machine 183, AArch64.
    header = binary.read_bytes()[:20]
    if on == "tablet" and (header[:6] != b"\x7fELF\x02\x01" or header[18:20] != b"\xb7\x00"):
        sys.exit(f"{binary} is not built for the tablet")
    return binary
