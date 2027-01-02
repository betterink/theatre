import _thread
import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from theatre import cli, discovery, pairing, session, tablet

HOST = ROOT / "build/host/theatre-host"
CODE = "123456"
MAIN = """import QtQuick
Item {
    Label { id: label }
    Timer { interval: 100; running: label.text === "last"; onTriggered: Qt.quit() }
    Component.onCompleted: console.log("shows", label.text)
}
"""
NATIVE = """name = "tool"
[modules]
Tool = "ui"
[files]
"connection.json" = "connection"
[tablet]
command = "true"
binary = "built"
args = ["--flag"]
[tablet.env]
MODE = "dev"
"""


@unittest.skipUnless(HOST.is_file(), "build the project first")
class PairingTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for module in tablet, session:
            self.enterContext(mock.patch.object(module, "HOME", self.root / "mac"))
        self.enterContext(mock.patch("webbrowser.open", side_effect=AssertionError))
        (self.root / "app").mkdir()
        (self.root / "theatre.toml").write_text('name = "notes"\napp = "app"\n')
        (self.root / "app/Main.qml").write_text(MAIN)
        self.label("first")
        env = {"HOME": str(self.root), "THEATRE_LISTEN": "127.0.0.1", "QT_QPA_PLATFORM": "offscreen"}
        env |= {"QT_FORCE_STDERR_LOGGING": "1", "THEATRE_TEST_CODE": CODE}
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as free:
            free.bind(("127.0.0.1", 0))
            self.mdns = "127.0.0.1", free.getsockname()[1]
        env |= {"THEATRE_MDNS_PORT": str(self.mdns[1])}
        self.enterContext(mock.patch.object(discovery, "MDNS", self.mdns))
        self.env = os.environ | env
        self.host = self.start_host()

    def start_host(self, **env):
        host = subprocess.Popen([HOST], env=self.env | env, stderr=subprocess.PIPE, text=True)
        self.addCleanup(host.stderr.close)
        self.addCleanup(host.wait)
        self.addCleanup(host.kill)
        self.until(lambda: discovery.browse(0.05))
        return host

    def until(self, done):
        deadline = time.monotonic() + 10
        while not done():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)

    def label(self, text):
        (self.root / "app/Label.qml").write_text(f'import QtQuick\nText {{ text: "{text}" }}\n')

    def pair(self, code):
        with contextlib.redirect_stdout(io.StringIO()):
            pairing.pair("127.0.0.1", lambda _: code)

    def test_five_wrong_codes_replace_the_code(self):
        for _ in range(5):
            with self.assertRaisesRegex(SystemExit, "wrong code"):
                self.pair("000000")
        with self.assertRaisesRegex(SystemExit, "wrong code"):
            self.pair(CODE)
        self.assertEqual(tablet.settings(), {})

    def test_refuses_an_unpaired_computer_and_another_version(self):
        for request, message in ({"proof": "x", "open": "http://127.0.0.1/"}, "not paired"), ({"protocol": 1}, "version 2"):
            host = pairing.Host("127.0.0.1")
            with contextlib.closing(host), self.assertRaisesRegex(SystemExit, message):
                host.ask(**request)

    def test_a_proof_opens_only_its_own_address_and_only_once(self):
        self.pair(CODE)
        host = pairing.paired_host()
        self.addCleanup(host.close)
        url = "http://127.0.0.1:9/"
        proof = pairing.proof(host.token, host.ask(challenge=True)["nonce"], url, "", "")
        for address in "http://127.0.0.2:9/", url:
            with self.assertRaisesRegex(SystemExit, "not paired"):
                host.ask(open=address, session="", app="", proof=proof)

    def test_answers_a_browse_with_its_address_and_whether_it_is_busy(self):
        self.pair(CODE)
        [found] = discovery.browse(0.3)
        self.assertEqual(found | {"name": ""}, {"id": found["id"], "name": "", "address": "127.0.0.1:8432", "busy": False})
        self.assertEqual(list(tablet.settings()["tablets"]), [found["id"]])
        self.assertRegex(found["name"], rf"^.+-{found['id'][:4]}$")
        host = pairing.paired_host()
        self.addCleanup(host.close)
        pairing.open_app(host, "http://127.0.0.1:9/", "", "")
        self.assertTrue(discovery.browse(0.3)[0]["busy"])

    def dev(self, *options, opens=1):
        """Runs theatre dev, edits the app once it shows, and interrupts after the app has closed."""
        self.label("first")
        output = io.StringIO()

        def edit():
            deadline = time.monotonic() + 10
            while "shows first" not in output.getvalue() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.label("last")
            while output.getvalue().count("shows last") < opens and time.monotonic() < deadline:
                time.sleep(0.05)
            time.sleep(0.3)
            _thread.interrupt_main()

        editor = threading.Thread(target=edit)
        editor.start()
        with contextlib.redirect_stderr(output):
            cli.main(["dev", "--project", str(self.root), "--port", "0", "--viewer-port", "0", *options])
        editor.join()
        self.assertRegex(output.getvalue(), r"(?s)opened on the paired tablet.*shows first.*shows last")
        self.until(lambda: not discovery.browse(0.05)[0]["busy"])
        return output.getvalue()

    def test_dev_lists_the_app_on_the_launcher_after_it_closes_to_be_opened_again(self):
        self.pair(CODE)
        output = self.dev()
        self.assertIn("listed on the tablet's launcher", output)
        self.assertEqual(output.count("shows last"), 1)
        self.host.kill()
        self.host.wait()
        self.start_host(THEATRE_TEST_TAP="1")
        self.assertGreater(self.dev(opens=2).count("shows last"), 1)

    def test_dev_lists_a_new_tablet_pairs_with_it_and_then_opens_without_asking(self):
        [found] = discovery.browse(0.3)
        with mock.patch("sys.stdin.isatty", return_value=True), mock.patch("builtins.input", side_effect=["1", CODE]):
            self.assertRegex(self.dev(), rf"1\. {found['name']}  127\.0\.0\.1:8432  new\n")
        self.assertEqual(tablet.settings()["tablets"][found["id"]]["host"], "127.0.0.1:8432")
        with mock.patch("builtins.input", side_effect=AssertionError):
            self.dev()
            self.dev("--device", found["name"])

    def test_finds_a_paired_tablet_at_a_new_address(self):
        self.pair(CODE)
        [(name, saved)] = tablet.settings()["tablets"].items()
        tablet.save_settings(tablets={name: saved | {"host": "127.0.0.1:9"}})
        pairing.choose().close()
        self.assertEqual(tablet.settings()["tablets"][name]["host"], "127.0.0.1:8432")

    def test_asks_nobody_without_a_terminal_and_refuses_an_unknown_device(self):
        self.assertIsNone(pairing.choose())
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(pairing.choose(read=lambda _: ""))
        with self.assertRaisesRegex(SystemExit, "no tablet other on this network"):
            pairing.choose("other")
        with self.assertRaisesRegex(SystemExit, "is not paired; run: theatre pair 127.0.0.1:8432"):
            pairing.choose(discovery.browse(0.3)[0]["id"])

    def test_dev_opens_reloads_and_ends_with_the_app(self):
        self.pair(CODE)
        self.assertEqual((self.root / "mac/settings.json").stat().st_mode & 0o777, 0o600)
        for _ in range(2):
            self.dev()
        events = max((self.root / "mac/sessions/notes").iterdir()) / "events.jsonl"
        self.assertIn("reload", [json.loads(line)["type"] for line in events.read_text().splitlines()])

    def native(self, script):
        """A project with its own binary, here a shell script, installed on the tablet."""
        project = self.root / "tool"
        (project / "ui").mkdir(parents=True)
        (project / "theatre.toml").write_text(NATIVE)
        (project / "connection").write_text("secret")
        (project / "built").write_text(script)
        installed = self.root / "theatre/apps/tool/tool"
        installed.parent.mkdir(parents=True)
        installed.write_text(script)
        installed.chmod(0o700)
        return project, installed

    def dev_tool(self, project, ran=None):
        """Runs theatre dev for the project, and interrupts once the file that its app writes is there."""

        def interrupt():
            deadline = time.monotonic() + 10
            while not ran.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            _thread.interrupt_main()

        waiting = threading.Thread(target=interrupt if ran else str)
        waiting.start()
        with contextlib.redirect_stderr(io.StringIO()):
            cli.main(["dev", "--project", str(project), "--port", "0", "--viewer-port", "0"])
        waiting.join()

    def test_dev_runs_an_installed_app_with_its_files_and_returns_to_the_launcher(self):
        self.pair(CODE)
        project, installed = self.native('#!/bin/sh\necho "$@" $MODE $THEATRE_SERVER $(cat connection.json) > ran\n')
        for _ in range(2):
            self.dev_tool(project, installed.with_name("ran"))
            self.until(lambda: not installed.with_name("connection.json").exists())
            self.assertRegex(installed.with_name("ran").read_text(), r"^--flag dev http://127\.0\.0\.1:\d+/ secret$")
            installed.with_name("ran").unlink()
            self.until(lambda: discovery.browse(0.05))

    def test_refuses_an_app_that_is_missing_or_not_this_computers_build(self):
        self.pair(CODE)
        project, installed = self.native("#!/bin/sh\n")
        installed.write_text("#!/bin/sh\n# older\n")
        with self.assertRaisesRegex(SystemExit, "tool on the tablet is not this computer's build; run: theatre deploy"):
            self.dev_tool(project)
        installed.unlink()
        with self.assertRaisesRegex(SystemExit, "tool is not installed on the tablet; run: theatre deploy"):
            self.dev_tool(project)

    def test_an_installed_app_stops_when_the_computer_goes_away(self):
        self.pair(CODE)
        script = "#!/bin/sh\ntrap 'echo stopped > stopped; exit' TERM\necho up > up\nsleep 30 &\nwait\n"
        project, installed = self.native(script)
        host = pairing.paired_host()
        pairing.open_app(host, "http://127.0.0.1:9/", "", json.dumps({"name": "tool", "native": True}))
        deadline = time.monotonic() + 10
        while not installed.with_name("up").exists():
            self.assertLess(time.monotonic(), deadline)
            self.assertFalse(host.closed(wait=0.05))
        host.close()
        while not installed.with_name("stopped").exists():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)

    def test_the_app_closes_when_the_computer_goes_away(self):
        self.pair(CODE)
        for _ in range(2):
            host = pairing.paired_host()
            pairing.open_app(host, "http://127.0.0.1:9/", "", "")
            other = pairing.paired_host()
            with contextlib.closing(other), self.assertRaisesRegex(SystemExit, "another app is open"):
                pairing.open_app(other, "http://127.0.0.1:9/", "", "")
            host.close()
            time.sleep(0.3)


if __name__ == "__main__":
    unittest.main()
