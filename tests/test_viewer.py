import contextlib
import http.client
import io
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from theatre import server, session, viewer
from theatre.activity import Activity


def pen(event, x, y, t, **extra):
    return {"type": "input", "input": "pen", "tool": 4, "event": event, "x": x, "y": y, "t": t, **extra}


class ActivityTest(unittest.TestCase):
    def lines(self, *events):
        activity = Activity()
        done = [activity.add({"n": n, "at": 0, "t": 0, **event}) for n, event in enumerate(events, 1)]
        return [(line["n"], line["text"]) for line in done if line]

    def test_a_stroke_is_one_line_when_it_ends(self):
        stroke = pen(92, 10, 10, 0), pen(87, 60, 10, 20), pen(93, 110, 40, 45)
        self.assertEqual(self.lines(*stroke), [(3, "pen from 10,10 to 110,40, 3 points in 45 ms")])
        self.assertEqual(self.lines(*stroke[:2]), [])

    def test_taps_ignore_their_synthesized_mouse_events(self):
        def touch(event):
            return {"type": "input", "input": "touch", "event": event, "points": [{"x": 5, "y": 6}]}

        mouse = {"type": "input", "input": "mouse", "event": 2, "x": 5, "y": 6, "synthesized": True}
        self.assertEqual(self.lines(touch(194), mouse, touch(196)), [(3, "finger tap at 5,6")])

    def test_a_hovering_pen_says_nothing_and_an_eraser_says_so(self):
        self.assertEqual(self.lines(pen(87, 1, 1, 0)), [])
        self.assertEqual(self.lines(pen(92, 1, 1, 0, tool=8), pen(93, 1, 1, 0, tool=8)), [(2, "eraser tap at 1,1")])

    def test_app_events_reloads_and_unchanged_screens(self):
        events = {"type": "app", "name": "saved", "data": {"id": 1}}, {"type": "reload", "version": 2}
        unchanged = {"type": "image", "screen": 3, "as": 2}
        self.assertEqual(self.lines(*events, unchanged), [(1, "saved {'id': 1}"), (2, "reload 2")])


class ViewerTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.session = session.Session(root / "run", {"project": "notes"})
        self.addCleanup(self.session.close)
        self.viewer = viewer.Viewer(self.session, 0)
        self.server = server.Server([], ("127.0.0.1", 0), session=self.session)
        for each in self.viewer, self.server:
            self.addCleanup(each.server_close)
            threading.Thread(target=each.serve_forever, args=(0.01,), daemon=True).start()
            self.addCleanup(each.shutdown)

    def request(self, path, target=None, method="GET", body=None, headers={}):
        connection = http.client.HTTPConnection("127.0.0.1", (target or self.viewer).server_port, timeout=5)
        self.addCleanup(connection.close)
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        return response.status, response.read(), response.headers

    def test_an_agent_sees_the_latest_screen_and_what_the_user_did(self):
        self.assertEqual(self.request("/screen.png")[0], 404)
        for number in b"1", b"2":
            path = f"/session/{self.session.token}/screens/{number.decode()}"
            self.assertEqual(self.request(path, self.server, "POST", b"png" + number)[0], 204)
        self.session.add(pen(92, 1, 1, 0), pen(93, 1, 1, 5))
        status, body, headers = self.request("/screen.png")
        self.assertEqual((status, body, headers["X-Theatre-Screen"]), (200, b"png2", "2"))
        self.assertEqual(self.request("/screens/1.png")[1], b"png1")
        details = json.loads(self.request("/status")[1])
        self.assertEqual((details["project"], details["last_event"], details["screen"]), ("notes", 4, 2))
        self.assertEqual(len(self.request("/events?since=1&limit=2")[1].splitlines()), 2)
        line = json.loads(self.request("/activity?since=2&wait=5")[1])
        self.assertEqual((line["n"], line["text"]), (4, "pen tap at 1,1"))

    def test_waits_for_new_activity(self):
        threading.Timer(0.1, self.session.add, [{"type": "app", "name": "late"}]).start()
        started = time.monotonic()
        self.assertIn(b"late", self.request("/activity?wait=5")[1])
        self.assertLess(time.monotonic() - started, 2)

    def test_log_continues_from_an_offset(self):
        self.session.log.write(b"first\nsecond\n")
        _, body, headers = self.request("/log?since=6")
        self.assertEqual((body, headers["X-Theatre-Next"]), (b"second\n", "13"))

    def test_refuses_other_hosts_bad_queries_and_unknown_paths(self):
        self.assertEqual(self.request("/status", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.request("/events?since=x")[0], 400)
        for path in "/nothing", "/screens/9.png", "/screens/../details.json":
            status, body, _ = self.request(path)
            self.assertEqual(status, 404)
            self.assertIn(b"GET /activity", body)


if __name__ == "__main__":
    unittest.main()
