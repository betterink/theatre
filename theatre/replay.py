import dataclasses
import json
import shutil
import sys
import tempfile
from pathlib import Path

from theatre import dev, session
from theatre.project import FILE

NOTE = "Thread timing, animations and e-paper refresh do not repeat exactly, so small differences can be harmless."


class Recording:
    """A finished session, served again to the app that repeats it."""

    def __init__(self, folder, copies):
        self.folder = Path(folder)
        self.copies = Path(copies).resolve()
        self.details = json.loads((self.folder / "details.json").read_text())
        with open(self.folder / "events.jsonl") as file:
            self.events = [json.loads(line) for line in file]
        self.images = {event["screen"]: event["as"] for event in self.events if event["type"] == "image"}

    def script(self):
        steps = [event for event in self.events if event["type"] in ("input", "loaded", "reload", "screen")]
        steps = [step for step in steps if step["type"] != "screen" or step["screen"] in self.images]
        return b"".join(json.dumps(step).encode() + b"\n" for step in steps)

    def screen(self, number):
        file = self.folder / "screens" / f"{self.images.get(number)}.png"
        return file if file.is_file() else None

    def serve(self, modules, app):
        """The project's modules and app, moved to copies that start as the recorded files."""
        copies = [self.copies / str(index) for index in range(len(modules) + bool(app))]
        modules = [(uri, copy) for (uri, _), copy in zip(modules, copies)]
        ordered = sorted(modules, key=lambda module: len(module[0]), reverse=True)
        self.restore(0, [copy for _, copy in ordered] + ([copies[-1]] if app else []))
        return modules, copies[-1] if app else None

    def restore(self, version, roots):
        served = json.loads((self.folder / f"version-{version}.json").read_text())
        if len(served) != len(roots):
            sys.exit(f"{FILE} no longer lists the modules that were recorded")
        for files, root in zip(served.values(), roots):
            shutil.rmtree(root, ignore_errors=True)
            root.mkdir()
            for path, name in files.items():
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.folder / "files" / name, root / path)


def find(project, name):
    sessions = session.HOME / "sessions" / project.name
    if name:
        folder = Path(name) if Path(name).is_dir() else sessions / name
        return folder if (folder / "details.json").is_file() else sys.exit(f"no session {name}")
    for folder in sorted(sessions.glob("*"), reverse=True):
        details = folder / "details.json"
        if details.is_file() and not json.loads(details.read_text()).get("replays"):
            return folder
    sys.exit(f"{project.name} has no recorded session")


def report(recording, result):
    events = [json.loads(line) for line in (result.folder / "events.jsonl").read_text().splitlines()]
    end = next((event for event in events if event["type"] == "replayed"), None)
    compared = [event for event in events if event["type"] == "compared"]
    missing = sorted(recording.images.keys() - {event["screen"] for event in compared})
    differ = [event for event in compared if event.get("different") or event.get("problem")]
    for event in differ:
        number = event["screen"]
        x, y, width, height = event.get("area", [0] * 4)
        what = event.get("problem") or f"{event['different']} pixels differ within {width}x{height} at {x},{y}"
        print(f"screen {number}: {what}\n  recorded {recording.screen(number)}")
        print(f"  replayed {result.folder / 'screens' / f'{number}.png'}")
    if not end or end["problem"]:
        sys.exit(f"the replay did not finish: {end['problem'] if end else 'the app ended early'}")
    print(f"{end['steps']} steps replayed, {len(compared)} screens compared, {len(differ)} differ. {NOTE}")
    if missing:
        print(f"not compared: screens {', '.join(map(str, missing))}")
    if differ or missing:
        sys.exit(1)


def replay(project, args, runner):
    if project.before and not project.replay.before:
        sys.exit(f"{FILE}: before may start paid services. Set [replay] before to a stand-in for them")
    stand_in = project.replay
    targets = {
        name: dataclasses.replace(target, env=target.env | stand_in.env)
        for name, target in {"tablet": project.tablet, "mac": project.mac}.items()
    }
    project = dataclasses.replace(project, before=stand_in.before, after=stand_in.after, **targets)
    folder = find(project, args.session)
    with tempfile.TemporaryDirectory() as copies:
        recording = Recording(folder, copies)
        args.on = args.on or recording.details["on"]
        args.headless = args.headless or recording.details["headless"]
        print(f"replaying {folder}", file=sys.stderr)
        result = dev.dev(project, args, runner, recording)
    if not result:
        sys.exit("the replay was interrupted")
    report(recording, result)
