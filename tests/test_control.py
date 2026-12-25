import contextlib
import http.client
import io
import json
import re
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
from theatre import build, cli, control, session, tablet, viewer

EXAMPLE = ROOT / "build/example/example"


class TranslateTest(unittest.TestCase):
    def test_a_stroke_goes_down_moves_and_lifts(self):
        events = control.translate({"tool": "pen", "stroke": [[1, 2], [3, 4]]}, 0)
        self.assertEqual([(e["event"], e["x"], e["buttons"]) for e in events], [(92, 1, 1), (87, 3, 1), (93, 3, 0)])
        self.assertEqual({e["tool"] for e in events}, {4})

    def test_text_uses_upper_case_key_codes(self):
        press, release = control.translate({"text": "a"}, 0)
        self.assertEqual((press["key"], press["text"], press["event"], release["event"]), (65, "a", 6, 7))

    def test_rejects_messages_that_make_no_sense(self):
        good = {"tool": "pen", "phase": "down", "x": 1, "y": 1}
        for bad in [], {}, {"tap": [1]}, {"tap": ["a", 1]}, {"key": "F1"}, {"stroke": []}, *(
            good | change for change in ({"x": 1e9}, {"y": None}, {"phase": "held"}, {"tool": "nose"}, {"pressure": 2})
        ):
            with self.subTest(bad), self.assertRaises((ValueError, TypeError, IndexError)):
                control.translate(bad, 0)


    def test_messages_sent_together_follow_each_other(self):
        tap = {"tap": [1, 1]}
        times = [event["time"] for event in control.translate_all([tap, tap, {"text": "a"}])]
        self.assertEqual(times, sorted(times))
        self.assertGreater(times[2], times[1])


class ControlTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch("webbrowser.open", side_effect=AssertionError))

    def request(self, method, path, body=None, headers={}):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        with contextlib.closing(connection):
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            return response.status, response.read()

    def test_refuses_other_sites_bad_input_and_a_missing_app(self):
        run = session.Session(self.home / "run", {})
        self.addCleanup(run.close)
        server = viewer.Viewer(run, 0)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.port = server.server_port
        tap = json.dumps({"tap": [1, 1]})
        self.assertEqual(self.request("POST", "/input", tap, {"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.request("POST", "/input", tap, {"Host": "evil.example"})[0], 403)
        self.assertEqual(self.request("POST", "/input", '{"tap": 1}')[0], 400)
        self.assertEqual(self.request("POST", "/other", tap)[0], 404)
        self.assertEqual(self.request("POST", "/input", tap)[0], 409)

    @unittest.skipUnless(EXAMPLE.is_file(), "build the project first")
    def test_taps_draws_and_types_in_the_running_app(self):
        for module in tablet, session:
            self.enterContext(mock.patch.object(module, "HOME", self.home))
        self.enterContext(mock.patch.object(build, "build", return_value=EXAMPLE))
        viewers = []

        class Watched(viewer.Viewer):
            def __init__(self, *args):
                super().__init__(*args)
                viewers.append(self)

        self.enterContext(mock.patch("theatre.dev.Viewer", Watched))
        self.enterContext(mock.patch("signal.signal"))
        process = []

        def runner(command, check, **options):
            process.append(subprocess.Popen(command, **options))
            return process[0].wait()

        argv = ["dev", "--on", "mac", "--headless", "--port", "0", "--viewer-port", "0", "--project", str(ROOT)]
        with contextlib.redirect_stderr(io.StringIO()):
            app = threading.Thread(target=cli.main, args=(argv, runner), daemon=True)
            app.start()
            self.wait(lambda: viewers)
            self.port = viewers[0].server_port
            self.wait(lambda: self.status()["controllable"] and self.status()["window"])
            self.assertEqual(self.status()["window"], [640, 480])
            self.wait(lambda: self.status()["screen"])
            before = self.status()["screen"]
            stroke = {"tool": "pen", "stroke": [[100, 100], [140, 100], [180, 100]]}
            body = "\n".join(json.dumps(each) for each in ({"tap": [50, 60]}, stroke, {"text": "a"}))
            self.assertEqual(self.request("POST", "/input", body)[0], 204)
            self.wait(lambda: "key a" in self.activity())
            for line in "finger tap at 50,60", "tapped {'taps': 1}", "pen from 100,100 to 180,100, 4 points":
                self.assertRegex(self.activity(), re.escape(line))
            self.wait(lambda: self.status()["screen"] > before)
            process[0].terminate()
            app.join(10)

    def wait(self, done):
        deadline = time.monotonic() + 10
        while not done():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)

    def status(self):
        return json.loads(self.request("GET", "/status")[1])

    def activity(self):
        return "\n".join(json.loads(line)["text"] for line in self.request("GET", "/activity")[1].splitlines())


if __name__ == "__main__":
    unittest.main()
