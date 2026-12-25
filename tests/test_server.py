import contextlib
import http.client
import io
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from theatre import cli, server

RELOAD_1 = b"event: reload\nid: boot.1\ndata: 1\n"
RELOAD_2 = b"event: reload\nid: boot.2\ndata: 2\n"


def frame(stream):
    lines = []
    while (line := stream.readline()) not in (b"\n", b""):
        lines.append(line)
    return b"".join(lines)


def next_reload(stream):
    deadline = time.monotonic() + 5
    while (message := frame(stream)) == b": ping\n" and time.monotonic() < deadline:
        pass
    return message


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.write("app/Main.qml", "main")
        self.write("app/screens/Screen.qml", "screen")
        self.write("app/qmldir", "module On.Disk")
        self.write("outer/App/Main.qml", "outer main")
        self.write("outer/Other.qml", "other")
        self.write("secret.txt", "secret")
        names = "Main.qml", "Label.qml", "My Copy.qml", "lower.qml", "util.js", "Notes.txt", "qmldir", "parts/Part.qml"
        for name in names:
            self.write(f"qmlapp/{name}", name)
        (self.root / "app/escape").symlink_to(self.root)
        (self.root / "qmlapp/escape").symlink_to(self.root)
        self.log = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        args = cli.parser().parse_args(
            ["serve", "--host", "127.0.0.1", "--port", "0", "--app", str(self.root / "qmlapp")]
            + ["--module", f"Fixture.App={self.root / 'app'}", "--module", f"Fixture={self.root / 'outer'}"]
        )
        self.server = server.Server(args.module, (args.host, args.port), args.app, debounce=0.2, keepalive=0.05)
        self.server.boot = "boot"
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def request(self, path, headers={}):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        self.addCleanup(response.close)
        return response

    def subscribe(self, headers={}):
        stream = self.request("/events", headers)
        self.assertEqual(frame(stream), b"id: boot.0\n")
        return stream

    def get(self, path):
        response = self.request(path)
        return response.status, response.read()

    def test_serves_files_from_the_longest_matching_module(self):
        self.assertEqual(self.get("/Fixture/App/Main.qml"), (200, b"main"))
        self.assertEqual(self.get("/Fixture/App/screens/Screen.qml"), (200, b"screen"))
        self.assertEqual(self.get("/Fixture/Other.qml"), (200, b"other"))
        self.assertEqual(self.get("/Fixture/App/missing.qml")[0], 404)
        lines = self.log.getvalue().splitlines()
        self.assertEqual(len(lines), 4)
        self.assertIn('"GET /Fixture/App/Main.qml HTTP/1.1" 200', lines[0])

    def test_rejects_traversal_and_unknown_paths(self):
        for path in [
            "/Fixture/App/../secret.txt",
            "/Fixture/App/%2e%2e/secret.txt",
            "/Fixture/App/..%2fsecret.txt",
            "/Fixture/App/escape/secret.txt",
            f"/Fixture/App/{self.root}/secret.txt",
            "/Fixture/App/",
            "/Fixture/Apps/Main.qml",
            "/Unknown/Main.qml",
            "/secret.txt",
        ]:
            with self.subTest(path):
                self.assertEqual(self.get(path)[0], 404)

    def test_synthesises_qmldir_for_existing_directories_only(self):
        self.assertEqual(self.get("/Fixture/App/qmldir"), (200, b"prefer :/qt/qml/Fixture/App/\n"))
        self.assertEqual(self.get("/Fixture/App/screens/qmldir"), (200, b"prefer :/qt/qml/Fixture/App/\n"))
        self.assertEqual(self.get("/Fixture/qmldir"), (200, b"prefer :/qt/qml/Fixture/\n"))
        self.assertEqual(self.get("/Fixture/App/missing/qmldir")[0], 404)
        self.assertEqual(self.get("/Fixture/App/../qmldir")[0], 404)

    def test_serves_app_files_as_is(self):
        self.assertEqual(self.get("/app/Main.qml"), (200, b"Main.qml"))
        self.assertEqual(self.get("/app/util.js"), (200, b"util.js"))
        self.assertEqual(self.get("/app/parts/Part.qml"), (200, b"parts/Part.qml"))

    def test_lists_app_components_in_a_synthesised_qmldir(self):
        self.assertEqual(self.get("/app/qmldir"), (200, b"Label Label.qml\nMain Main.qml\n"))
        self.assertEqual(self.get("/app/parts/qmldir"), (200, b"Part Part.qml\n"))
        self.assertEqual(self.get("/app/missing/qmldir")[0], 404)

    def test_rejects_traversal_out_of_the_app(self):
        absolute = f"/app/{self.root}/secret.txt"
        for path in "/app/%2e%2e/secret.txt", "/app/escape/secret.txt", absolute, "/app/../qmldir":
            with self.subTest(path):
                self.assertEqual(self.get(path)[0], 404)

    def test_app_edit_reloads(self):
        stream = self.subscribe()
        self.write("qmlapp/parts/Part.qml", "edited")
        self.assertEqual(next_reload(stream), RELOAD_1)

    def test_idle_stream_is_uncached_and_pings(self):
        stream = self.subscribe()
        self.assertEqual(stream.getheader("Content-Type"), "text/event-stream")
        self.assertEqual(stream.getheader("Cache-Control"), "no-cache")
        self.assertEqual(frame(stream), b": ping\n")

    def test_edit_reloads_every_connected_client(self):
        first, second, closed = self.subscribe(), self.subscribe(), self.subscribe()
        closed.close()
        self.write("app/Main.qml", "edited")
        self.assertEqual(next_reload(first), RELOAD_1)
        self.assertEqual(next_reload(second), RELOAD_1)
        self.assertIn("reload 1\n", self.log.getvalue())

    def test_create_and_delete_reload_with_increasing_ids(self):
        stream = self.subscribe()
        self.write("outer/New.qml", "new")
        self.assertEqual(next_reload(stream), RELOAD_1)
        (self.root / "outer/Other.qml").unlink()
        self.assertEqual(next_reload(stream), RELOAD_2)

    def test_reconnect_reloads_only_after_a_missed_change(self):
        self.assertEqual(frame(self.subscribe({"Last-Event-ID": "boot.0"})), b": ping\n")
        stream = self.request("/events", {"Last-Event-ID": "none"})
        self.assertEqual(frame(stream), b"event: reload\nid: boot.0\ndata: 0\n")

    def test_burst_of_edits_sends_one_reload(self):
        stream = self.subscribe()
        for size in range(5):
            self.write("app/Main.qml", "x" * size)
            time.sleep(0.02)
        self.assertEqual(next_reload(stream), RELOAD_1)
        quiet_until = time.monotonic() + 0.5
        while time.monotonic() < quiet_until:
            self.assertEqual(frame(stream), b": ping\n")


class CliTest(unittest.TestCase):
    def test_serve_defaults_to_the_tablet_usb_address(self):
        args = cli.parser().parse_args(["serve", "--module", f"Fixture.App={Path(__file__).parent}"])
        self.assertEqual((args.host, args.port), ("10.11.99.2", 8431))

    def test_serve_rejects_a_missing_module_directory(self):
        for module in "Fixture.App=/nonexistent", "Fixture.App=", "Fixture.App":
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cli.parser().parse_args(["serve", "--module", module])

    def test_serve_requires_a_module_or_an_existing_app(self):
        here = str(Path(__file__).parent)
        for extra in [], ["--app", "/nonexistent"], ["--app", here, "--module", f"app.parts={here}"]:
            with self.subTest(extra), mock.patch.object(cli.Server, "serve_forever"):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    cli.main(["serve", "--host", "127.0.0.1", "--port", "0", *extra])

    def test_snapshot_skips_a_symlink_loop(self):
        with tempfile.TemporaryDirectory() as root:
            os.symlink("loop", os.path.join(root, "loop"))
            self.assertEqual(server.snapshot([root]), {})

    def test_run_defaults_to_the_rm_alias_and_the_display(self):
        module = f"Example={Path(__file__).parent}"
        args = cli.parser().parse_args(["run", "--binary", "example", "--module", module])
        defaults = args.ssh, args.host, args.port, args.headless, args.app_args
        self.assertEqual(defaults, ("rm", "10.11.99.2", 8431, False, []))


class EntryPointTest(unittest.TestCase):
    def test_the_script_and_the_module_start_the_same_command(self):
        root = Path(__file__).resolve().parents[1]
        for command in ["server/theatre.py"], ["-m", "theatre"]:
            with self.subTest(command):
                result = subprocess.run([sys.executable, *command, "--help"], cwd=root, capture_output=True, text=True)
                self.assertIn("usage: theatre", result.stdout)


class RunTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.binary = self.root / "example"
        self.binary.write_bytes(b"\x7fELF")
        self.calls = []
        self.active = False
        self.broken = False

    def runner(self, command, check):
        self.calls.append(command)
        if self.broken and command[-1].startswith("systemd-run"):
            raise subprocess.CalledProcessError(1, command)
        inactive = command[-1].startswith("systemctl is-active") and not self.active
        return subprocess.CompletedProcess(command, 3 if inactive else 0)

    def run_theatre(self, *extra, loop=KeyboardInterrupt):
        argv = ["run", "--binary", str(self.binary), "--module", f"Example={self.root}"]
        log = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        with mock.patch.object(cli.Server, "serve_forever", side_effect=loop):
            cli.main(argv + ["--host", "127.0.0.1", "--port", "0", *extra], self.runner)
        self.log = log.getvalue()
        return re.search(r"serving (\S+)", self.log)[1]

    def test_headless_runs_offscreen_and_leaves_xochitl_alone(self):
        url = self.run_theatre("--headless")
        self.assertEqual(
            self.calls,
            [
                ["ssh", "rm", "systemctl is-active --quiet theatre"],
                ["ssh", "rm", "mkdir -p /home/root/theatre/example"],
                ["scp", str(self.binary), "rm:/home/root/theatre/example/example"],
                [
                    "ssh",
                    "rm",
                    f"systemd-run --collect --unit=theatre --property=TimeoutStopSec=10 --setenv=THEATRE_SERVER={url}"
                    " --setenv=QML_DISABLE_DISK_CACHE=1 --setenv=HOME=/home/root --setenv=QT_QPA_PLATFORM=offscreen"
                    " /home/root/theatre/example/example",
                ],
                ["ssh", "rm", "systemctl stop theatre"],
            ],
        )
        self.assertIn("logs: ssh rm journalctl -u theatre -f", self.log)

    def test_display_takes_over_from_xochitl_and_passes_app_arguments(self):
        extra = "--ssh", "tablet", "--env", "APP_SERVER=http://mac:1/", "--", "--title", "two words"
        url = self.run_theatre(*extra, loop=None)
        self.assertEqual(
            self.calls[3:],
            [
                [
                    "ssh",
                    "tablet",
                    f"systemd-run --collect --unit=theatre --property=TimeoutStopSec=10 --setenv=THEATRE_SERVER={url}"
                    " --setenv=QML_DISABLE_DISK_CACHE=1 --setenv=HOME=/home/root --setenv=APP_SERVER=http://mac:1/"
                    " --setenv=QT_QPA_PLATFORM=epaper"
                    " --setenv=QT_QUICK_BACKEND=epaper '--property=ExecStartPre=/bin/systemctl stop xochitl'"
                    " '--property=ExecStopPost=/bin/systemctl start xochitl' --property=KillMode=control-group"
                    " /home/root/theatre/example/example --title 'two words'",
                ],
                ["ssh", "tablet", "systemctl stop theatre"],
            ],
        )

    def test_runs_an_app_without_modules(self):
        argv = ["run", "--binary", str(self.binary), "--app", str(self.root), "--host", "127.0.0.1", "--port", "0"]
        with mock.patch.object(cli.Server, "serve_forever", side_effect=KeyboardInterrupt):
            with contextlib.redirect_stderr(io.StringIO()):
                cli.main(argv, self.runner)
        self.assertRegex(self.calls[3][-1], r"^systemd-run .* /home/root/theatre/example/example$")
        self.assertEqual(self.calls[-1], ["ssh", "rm", "systemctl stop theatre"])

    def test_stops_the_unit_after_an_error_in_the_server_loop(self):
        with self.assertRaises(OSError):
            self.run_theatre("--headless", loop=OSError)
        self.assertEqual(self.calls[-1], ["ssh", "rm", "systemctl stop theatre"])

    def test_stops_the_unit_when_the_terminal_closes(self):
        for number in signal.SIGTERM, signal.SIGHUP:
            self.addCleanup(signal.signal, number, signal.getsignal(number))

            def loop(_):
                os.kill(os.getpid(), number)
                time.sleep(5)

            self.run_theatre("--headless", loop=loop)
            self.assertEqual(self.calls[-1], ["ssh", "rm", "systemctl stop theatre"])

    def test_leaves_the_unit_alone_when_it_failed_to_start(self):
        self.broken = True
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_theatre()
        self.assertTrue(self.calls[-1][-1].startswith("systemd-run"))

    def test_refuses_to_start_while_the_unit_is_active(self):
        self.active = True
        with self.assertRaises(SystemExit):
            self.run_theatre()
        self.assertEqual(self.calls, [["ssh", "rm", "systemctl is-active --quiet theatre"]])


if __name__ == "__main__":
    unittest.main()
