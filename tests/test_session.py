import contextlib
import http.client
import io
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from theatre import server, session


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        (self.root / "app").mkdir()
        (self.root / "app/Main.qml").write_text("one")
        self.session = session.Session(self.root / "run", {"project": "notes"}, ["hunter22"])
        self.addCleanup(self.session.close)
        self.server = server.Server([], ("127.0.0.1", 0), self.root / "app", debounce=0.05, session=self.session)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def post(self, path, body, headers={}):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(connection.close)
        connection.request("POST", path, body, headers)
        return connection.getresponse().status

    def stored(self, *args, **options):
        return [json.loads(line) for line in self.session.since(*args, **options).splitlines()]

    def test_stores_posted_events_in_order_with_numbers(self):
        path = f"/session/{self.session.token}/events"
        self.assertEqual(self.post(path, b'{"type":"input","x":1}\n{"type":"input","x":2}\n'), 204)
        self.assertEqual(self.post(path, b'{"type":"log","text":"key hunter22"}\n'), 204)
        self.assertEqual([(e["n"], e.get("x")) for e in self.stored(0)], [(1, 1), (2, 2), (3, None)])
        self.assertEqual([e["n"] for e in self.stored(1, limit=1)], [2])
        self.assertEqual(self.stored(2)[0]["text"], "key [hidden]")
        self.assertEqual(self.stored(9), [])

    def test_events_stay_valid_json_with_the_servers_numbers(self):
        run = session.Session(self.root / "other", {}, ["123456"])
        self.addCleanup(run.close)
        run.add({"type": "x", "n": 0, "at": -1, "v": 1234567, "deep": [{"text": "a 123456"}]})
        event = json.loads(run.since(0))
        self.assertEqual((event["n"], event["v"], event["deep"]), (1, 1234567, [{"text": "a [hidden]"}]))
        self.assertGreaterEqual(event["at"], 0)

    def test_the_captured_screen_sets_the_size(self):
        self.session.add({"type": "window", "width": 640, "height": 480})
        self.session.add({"type": "screen", "screen": 1, "width": 1620, "height": 2160})
        self.assertEqual(self.session.status()["window"], [1620, 2160])

    def test_the_captured_screen_says_how_far_the_content_is_turned(self):
        self.assertEqual(self.session.status()["turned"], 0)
        self.session.add({"type": "screen", "screen": 1, "width": 1620, "height": 2160, "turned": 90})
        self.session.add({"type": "window", "width": 1620, "height": 2160})
        self.assertEqual(self.session.status()["turned"], 90)
        self.session.add({"type": "screen", "screen": 2, "width": 1620, "height": 2160, "turned": 0})
        self.assertEqual(self.session.status()["turned"], 0)

    def test_leaves_out_files_from_outside_the_folder(self):
        (self.root / "private").write_text("private")
        (self.root / "app/link").symlink_to(self.root / "private")
        self.session.keep_version(7, [self.root / "app"])
        self.assertNotIn("link", (self.root / "run/version-7.json").read_text())

    def test_stores_screens_by_number(self):
        self.assertEqual(self.post(f"/session/{self.session.token}/screens/3", b"png"), 204)
        self.assertEqual((self.root / "run/screens/3.png").read_bytes(), b"png")
        self.assertEqual(self.stored(0)[0]["screen"], 3)
        self.assertEqual(self.post(f"/session/{self.session.token}/screens/../3", b"png"), 404)

    def test_waits_for_the_next_event(self):
        threading.Timer(0.05, self.session.add, [{"type": "late"}]).start()
        self.assertEqual(self.stored(0, wait=5)[0]["type"], "late")

    def test_rejects_a_wrong_token_bad_data_and_large_posts(self):
        good = f"/session/{self.session.token}/events"
        for path, body, headers, status in [
            ("/session/wrong/events", b"{}", {}, 404),
            ("/session//events", b"{}", {}, 404),
            (f"/session/{self.session.token}/other", b"{}", {}, 404),
            (good, b"not json", {}, 400),
            (good, b"[1]", {}, 400),
            (good, b"", {"Content-Length": str(server.LARGEST_POST + 1)}, 413),
        ]:
            with self.subTest(path=path, body=body):
                self.assertEqual(self.post(path, body, headers), status)
        self.assertEqual(self.stored(0), [])

    def test_keeps_the_files_of_every_version(self):
        (self.root / "app/Main.qml").write_text("two!")
        with self.server.changed:
            self.assertTrue(self.server.changed.wait_for(lambda: self.server.reloads == 1, 5))
        contents = []
        for number in 0, 1:
            version = json.loads((self.root / f"run/version-{number}.json").read_text())
            contents.append((self.root / "run/files" / version[str(self.root / "app")]["Main.qml"]).read_text())
        self.assertEqual(contents, ["one", "two!"])

    def test_copies_output_to_the_log_without_secrets(self):
        with self.session.output() as output:
            open(output, "wb", closefd=False).write(b"token=hunter22\n")
        self.assertEqual((self.root / "run/app.log").read_text(), "token=[hidden]\n")
        self.assertEqual((self.root / "run").stat().st_mode & 0o777, 0o700)


if __name__ == "__main__":
    unittest.main()
