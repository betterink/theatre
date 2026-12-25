import contextlib
import io
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from theatre import build, cli, dev, project, session, tablet

NATIVE_PROJECT = """
name = "notes"
args = ["--connection", "connection.json", "--user=$USER_NAME"]
before = "echo USER_NAME=pat >> $THEATRE_ENV; echo secret > connection"
after = "echo $USER_NAME > after"
[modules]
"Notes.App" = "ui"
[env]
MODE = "$USER_NAME-mode"
[files]
"connection.json" = "connection"
[tablet]
command = "mkdir -p out && echo {theatre} > out/notes"
binary = "out/notes"
[tablet.env]
ONLY = "tablet"
"""


class ProjectCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for module in session, tablet:
            self.enterContext(mock.patch.object(module, "HOME", self.root / "home"))
        self.enterContext(mock.patch.object(tablet, "ssh_host", return_value="127.0.0.1"))
        self.enterContext(mock.patch.object(dev, "ssh_host", return_value="127.0.0.1"))
        self.enterContext(mock.patch.dict(os.environ))
        self.browser = self.enterContext(mock.patch("webbrowser.open"))
        os.environ.pop("THEATRE_TABLET", None)
        (self.root / "ui").mkdir()
        self.remote = []
        self.sent = {}
        self.active = 3
        self.on_follow = lambda: None

    def configure(self, text):
        (self.root / "theatre.toml").write_text(text)

    def runner(self, command, check, **options):
        if options.get("shell"):
            return subprocess.run(command, check=check, **options)
        self.remote.append((command[-2], command[-1]))
        if stdin := options.get("stdin"):
            self.sent[command[-1]] = stdin.read()
        if command[-1] == tablet.FOLLOW:
            self.on_follow()
        code = self.active if "is-active --quiet" in command[-1][:40] else 0
        return subprocess.CompletedProcess(command, code, "aarch64\n", "")

    def theatre(self, *argv):
        output = io.StringIO()
        with contextlib.redirect_stderr(output), contextlib.redirect_stdout(output):
            cli.main([*argv], self.runner)
        return output.getvalue()

    def commands(self):
        return [command for _, command in self.remote]


class BuildTest(ProjectCase):
    def test_runs_the_projects_own_command_and_prints_the_binary(self):
        self.configure('[modules]\nA = "ui"\n[tablet]\ncommand = "echo {theatre} > notes"\nbinary = "notes"\n')
        with contextlib.redirect_stdout(io.StringIO()) as output:
            cli.main(["build", "--project", str(self.root / "ui")])
        self.assertEqual(output.getvalue(), f"{self.root}/notes\n")
        self.assertEqual((self.root / "notes").read_text(), f"{build.NATIVE}\n")

    def test_a_cmake_project_builds_in_the_sdk_container(self):
        self.configure('[modules]\nA = "ui"\n[build]\ntarget = "a"\nbinary = "a"\n')
        calls = []

        def runner(command, **options):
            calls.append(command)
            return subprocess.CompletedProcess(command, 0)

        with self.assertRaisesRegex(SystemExit, "did not produce"):
            build.build(project.load(self.root), "tablet", runner)
        self.assertEqual(calls[1][:3], ["docker", "run", "--rm"])
        self.assertIn(f"{self.root}:/workspace:ro", calls[1])


class DevTest(ProjectCase):
    def dev(self, *extra):
        return self.theatre("dev", "--project", str(self.root / "ui"), "--tablet", "tab", "--port", "0", *extra)

    def test_dev_builds_uploads_runs_and_cleans_up(self):
        self.configure(NATIVE_PROJECT)
        url = re.search(r"serving (\S+),", self.dev())[1]
        commands = self.commands()
        self.assertEqual(commands[0], "systemctl is-active --quiet theatre")
        self.assertEqual(list(self.sent.values()), [f"{build.NATIVE}\n".encode(), b"secret\n"])
        self.assertIn("chmod 600 /home/root/theatre/notes/connection.json.new", commands[2])
        run = commands[3]
        self.assertRegex(run, r"^systemd-run .*stop xochitl.*start xochitl")
        for part in f"THEATRE_SERVER={url}", "MODE=pat-mode", "ONLY=tablet", "QT_QPA_GENERIC_PLUGINS=evdevtablet":
            self.assertIn(f"--setenv={part}", run)
        self.assertTrue(run.endswith("/home/root/theatre/notes/notes --connection connection.json --user=pat"), run)
        removed = "rm -f /home/root/theatre/notes/connection.json"
        self.assertEqual(commands[4:], [tablet.FOLLOW, "systemctl stop theatre", removed])
        self.assertEqual((self.root / "after").read_text(), "pat\n")

    def test_opens_a_browser_only_when_asked(self):
        self.configure(NATIVE_PROJECT)
        self.dev()
        self.browser.assert_not_called()
        self.dev("--open")
        self.browser.assert_called_once()

    def test_headless_leaves_the_display_alone(self):
        self.configure(NATIVE_PROJECT)
        self.dev("--headless")
        self.assertNotIn("xochitl", " ".join(self.commands()))
        self.assertIn("QT_QPA_PLATFORM=offscreen", self.commands()[3])

    def test_interrupts_and_failures_stop_the_app_and_run_after(self):
        self.configure(NATIVE_PROJECT)
        for number in signal.SIGTERM, signal.SIGHUP:
            self.addCleanup(signal.signal, number, signal.getsignal(number))
        for number in signal.SIGINT, signal.SIGTERM, signal.SIGHUP:
            with self.subTest(number):
                self.remote.clear()
                self.on_follow = lambda: (os.kill(os.getpid(), number), time.sleep(5))
                self.dev()
                self.assertIn("systemctl stop theatre", self.commands())
                (self.root / "after").unlink()

    def test_refuses_a_busy_or_unreachable_tablet_before_building(self):
        self.configure(NATIVE_PROJECT)
        for self.active, message in (0, "already active"), (255, "cannot reach"):
            with self.subTest(message), self.assertRaisesRegex(SystemExit, message):
                self.dev()
        self.assertFalse((self.root / "out").exists())


class DeployTest(ProjectCase):
    def test_deploys_a_qml_app_with_the_host(self):
        self.configure('name = "notes"\napp = "ui"\n')
        (self.root / "host").write_bytes(b"host")
        with mock.patch.object(build, "host", return_value=self.root / "host"):
            self.theatre("deploy", "--project", str(self.root), "--tablet", "tab")
        run = self.commands()[-1]
        self.assertIn("--setenv=THEATRE_APP=/home/root/theatre/apps/notes/app", run)
        self.assertNotIn("THEATRE_SERVER", run)
        self.assertTrue(run.endswith("/home/root/theatre/apps/notes/notes"))


class ConfigurationTest(ProjectCase):
    def test_rejects_mistakes_by_name(self):
        for text, message in {
            "": r"set either \[modules\] or app",
            'app = "missing"': "missing is not a folder",
            'app = "ui"\nmodule = 1': "unknown key module",
            'app = "ui"\n[tablet]\nroot = "/"': "unknown key tablet.root",
            'app = "ui"\nargs = "--x"': "args must be a list",
            'app = "ui"\nname = "../up"': "name must be",
            '[modules]\nA = "ui"': "needs the binary",
            "app = ": "Invalid value",
        }.items():
            self.configure(text)
            with self.subTest(text), self.assertRaisesRegex(SystemExit, message):
                project.load(self.root)

    def test_missing_file_shows_a_minimal_one(self):
        with self.assertRaisesRegex(SystemExit, "A minimal one"):
            project.load(self.root)

    def test_the_example_project_is_valid(self):
        self.assertEqual(project.load(Path(__file__).parent).name, "example")


class AddressTest(ProjectCase):
    def test_destinations(self):
        for address, expected in {
            "rm": "rm",
            "10.11.99.1": "root@10.11.99.1",
            "192.168.1.5:2222": "ssh://root@192.168.1.5:2222",
            "me@tablet.local": "me@tablet.local",
            "me@tablet.local:22": "ssh://me@tablet.local:22",
        }.items():
            self.assertEqual(tablet.destination(address), expected)

    def test_connect_remembers_the_address(self):
        self.theatre("connect", "192.168.1.5")
        self.assertEqual(tablet.choose(), "root@192.168.1.5")
        self.theatre("stop")
        self.assertEqual(self.remote[-1], ("root@192.168.1.5", "systemctl stop theatre"))


class RunTest(ProjectCase):
    def run_binary(self, *extra, loop=KeyboardInterrupt):
        (self.root / "example").write_bytes(b"\x7fELF")
        argv = ["run", "--binary", str(self.root / "example"), "--host", "127.0.0.1", "--port", "0"]
        with mock.patch.object(cli.Server, "serve_forever", side_effect=loop):
            return self.theatre(*argv, *(extra or ["--module", f"Example={self.root}"]))

    def test_runs_a_binary_until_interrupted(self):
        app = "--app", str(self.root), "--ssh", "tab", "--env", "A=b=c", "--", "--title", "two words"
        url = re.search(r"serving (\S+)", self.run_binary(*app))[1]
        run = self.commands()[2]
        self.assertIn(f"--setenv=THEATRE_SERVER={url} --setenv=A=b=c", run)
        self.assertTrue(run.endswith("/home/root/theatre/example/example --title 'two words'"))
        self.assertEqual(self.remote[-1], ("tab", "systemctl stop theatre"))

    def test_stops_the_unit_after_an_error_in_the_server_loop(self):
        with self.assertRaises(OSError):
            self.run_binary(loop=OSError)
        self.assertEqual(self.commands()[-1], "systemctl stop theatre")

    def test_leaves_the_unit_alone_when_it_failed_to_start(self):
        fake = self.runner

        def failing(command, check, **options):
            if command[-1].startswith("systemd-run"):
                raise subprocess.CalledProcessError(1, command)
            return fake(command, check, **options)

        self.runner = failing
        with self.assertRaisesRegex(SystemExit, "failed with exit code 1"):
            self.run_binary()
        self.assertNotIn("systemctl stop theatre", self.commands())


if __name__ == "__main__":
    unittest.main()
