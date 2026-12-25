import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from theatre import build, cli, dev, project, replay, session, tablet

EXAMPLE = ROOT / "build/example/example"


def touch(event, state, t):
    return {"type": "input", "input": "touch", "event": event, "time": 1000 + t, "t": t} | {
        "points": [{"id": 0, "state": state, "x": 50, "y": 60, "pressure": 1}]
    }


def pen(event, x, t):
    buttons = {"button": 0 if event == 87 else 1, "buttons": 0 if event == 93 else 1}
    return {"type": "input", "input": "pen", "event": event, "x": x, "y": 100, "pressure": 0.5, "tool": 4} | {
        "tiltX": 0,
        "tiltY": 0,
        "rotation": 0,
        "time": 1000 + t,
        "t": t,
        **buttons,
    }


def screen(number, t):
    return [{"type": "screen", "screen": number, "t": t}, {"type": "image", "screen": number, "as": number, "t": t}]


STEPS = [
    {"type": "loaded", "ok": True, "t": 100},
    *(touch(194, 1, 150), touch(196, 8, 200)),
    *screen(1, 400),
    {"type": "reload", "version": 1, "t": 500},
    {"type": "loaded", "ok": True, "t": 520},
    *(pen(92, 100, 600), pen(87, 140, 610), pen(87, 180, 620), pen(93, 180, 630)),
    *screen(2, 900),
]


@unittest.skipUnless(EXAMPLE.is_file(), "build the project first")
class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for module in tablet, session:
            self.enterContext(mock.patch.object(module, "HOME", self.home))
        self.enterContext(mock.patch.object(build, "build", return_value=EXAMPLE))
        self.enterContext(mock.patch("webbrowser.open", side_effect=AssertionError))
        self.sessions = self.home / "sessions/example"
        first = self.sessions / "scripted"
        (first / "files").mkdir(parents=True)
        for number in 0, 1:
            self.version(first, number, lambda text: text.replace("hello", "edited") if number else text)
        details = {"on": "mac", "headless": True}
        (first / "details.json").write_text(json.dumps(details))
        (first / "events.jsonl").write_text("".join(json.dumps(step) + "\n" for step in STEPS))

    def version(self, folder, number, edit):
        files = {}
        for path in "Main.qml", "parts/Greeting.qml":
            data = edit((ROOT / "example" / path).read_text()).encode()
            files[path] = hashlib.sha256(data).hexdigest()
            (folder / "files" / files[path]).write_bytes(data)
        (folder / f"version-{number}.json").write_text(json.dumps({"example": files}))

    def replay(self, name):
        """The exit code, the output and the session the replay recorded."""
        before = set(self.sessions.iterdir())
        output, code = io.StringIO(), 0
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            try:
                cli.main(["replay", name, "--project", str(ROOT), "--port", "0", "--viewer-port", "0"])
            except SystemExit as end:
                code = end.code
        (folder,) = set(self.sessions.iterdir()) - before
        return code, output.getvalue(), folder

    def test_repeats_input_and_reload_and_compares_screens(self):
        code, output, first = self.replay("scripted")
        self.assertEqual(code, 1, output)
        self.assertIn("screen 1: no recorded screen", output)
        events = [json.loads(line) for line in (first / "events.jsonl").read_text().splitlines()]
        app = [event["data"] for event in events if event["type"] == "app"]
        self.assertEqual(app, [{"taps": 1}])
        logs = [event["text"] for event in events if event["type"] == "log" and event["category"] == "qml"]
        self.assertEqual(logs, ["example: hello 1", "example: edited 2"])
        self.assertEqual(sum(event["type"] == "input" and event["input"] == "pen" for event in events), 4)
        taps = [event["points"][0] for event in events if event.get("input") == "touch"]
        self.assertEqual([(point["x"], point["y"]) for point in taps], [(50, 60)] * 2)

        code, output, second = self.replay(first.name)
        self.assertEqual(code, 0, output)
        self.assertIn("2 screens compared, 0 differ", output)
        self.assertNotEqual((second / "screens/1.png").read_bytes(), (second / "screens/2.png").read_bytes())

        self.version(first, 1, lambda text: text.replace("hello", "changed"))
        code, output, _ = self.replay(first.name)
        self.assertEqual(code, 1, output)
        self.assertRegex(output, r"screen 2: \d+ pixels differ within")
        self.assertIn("2 screens compared, 1 differ", output)

    def test_the_latest_recording_is_not_a_replay(self):
        shutil.copytree(self.sessions / "scripted", self.sessions / "zz-replay")
        (self.sessions / "zz-replay/details.json").write_text(json.dumps({"replays": "scripted"}))
        self.assertEqual(replay.find(project.load(ROOT), None).name, "scripted")

    def test_refuses_a_project_whose_backend_has_no_stand_in(self):
        folder = self.home / "project"
        (folder / "ui").mkdir(parents=True)
        (folder / "theatre.toml").write_text('name = "example"\napp = "ui"\nbefore = "touch started"\n')
        with self.assertRaisesRegex(SystemExit, "may start paid services"):
            cli.main(["replay", "--project", str(folder)])
        self.assertFalse(os.path.exists(folder / "started"))


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_fails_when_a_screen_was_never_compared(self):
        run = session.Session(self.root / "run", {}, [])
        self.addCleanup(run.close)
        run.add({"type": "replayed", "steps": 2, "problem": ""})
        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as ended:
            replay.report(mock.Mock(images={1: None}), run)
        self.assertEqual(ended.exception.code, 1)
        self.assertIn("not compared: screens 1", output.getvalue())

    def test_the_stand_in_wins_over_every_target(self):
        (self.root / "ui").mkdir()
        (self.root / "theatre.toml").write_text(
            'name = "notes"\napp = "ui"\n[env]\nURL = "live"\n[tablet.env]\nURL = "live"\n'
            '[mac.env]\nURL = "live"\n[replay.env]\nURL = "stand-in"\n'
        )
        (self.root / "run").mkdir()
        (self.root / "run/details.json").write_text(json.dumps({"on": "mac", "headless": True}))
        (self.root / "run/events.jsonl").touch()
        for on in "tablet", "mac":
            with mock.patch.object(replay, "find", return_value=self.root / "run"):
                with mock.patch.object(dev, "dev", return_value=None) as run, self.subTest(on):
                    with self.assertRaisesRegex(SystemExit, "interrupted"):
                        cli.main(["replay", "--project", str(self.root), "--on", on])
                    self.assertEqual(dev.environment(run.call_args[0][0], on, {}), {"URL": "stand-in"})


if __name__ == "__main__":
    unittest.main()
