import os
import string
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

FILE = "theatre.toml"
MISSING = f"""no {FILE} in this folder or above it. A minimal one:

name = "notes"
app = "qml"              # a folder with Main.qml, run by the theatre host

or, for an app with its own C++:

name = "notes"
[modules]
Notes = "app"            # QML module URI = its folder
[build]
target = "notes"         # CMake target
binary = "app/notes"     # its path inside the build folder"""


@dataclass
class Target:
    """What differs between the tablet and the Mac."""

    command: str = ""
    binary: str = ""
    options: list = field(default_factory=list)
    args: list = field(default_factory=list)
    env: dict = field(default_factory=dict)


@dataclass
class Build:
    source: str = "."
    target: str = "all"
    binary: str = ""
    options: list = field(default_factory=list)


@dataclass
class Replay:
    """Replaces the project's own commands during a replay, which must not reach paid services."""

    before: str = ""
    after: str = ""
    env: dict = field(default_factory=dict)


@dataclass
class Project:
    root: Path
    name: str
    modules: dict = field(default_factory=dict)
    app: str = ""
    args: list = field(default_factory=list)
    env: dict = field(default_factory=dict)
    files: dict = field(default_factory=dict)
    before: str = ""
    after: str = ""
    build: Build = field(default_factory=Build)
    tablet: Target = field(default_factory=Target)
    mac: Target = field(default_factory=Target)
    replay: Replay = field(default_factory=Replay)

    def __post_init__(self):
        if not self.name or "/" in self.name or self.name.startswith((".", "-")):
            sys.exit(f"{FILE}: name must be a plain file name, got {self.name!r}")
        if bool(self.modules) == bool(self.app):
            sys.exit(f"{FILE}: set either [modules] or app")
        if self.modules and not (self.build.binary or self.tablet.binary or self.mac.binary):
            sys.exit(f"{FILE}: [build] needs the binary's path inside the build folder")
        for name in self.files:
            if name in ("", ".", "..") or "/" in name or name in self.binary_names():
                sys.exit(f"{FILE}: files: {name!r} must be a plain file name other than the binary's")
        for folder in self.served():
            if not folder.is_dir():
                sys.exit(f"{FILE}: {folder} is not a folder")

    def binary_names(self):
        return {Path(each.binary).name for each in (self.build, self.tablet, self.mac)}

    def served(self):
        return [(self.root / folder).resolve() for folder in [*self.modules.values(), *filter(None, [self.app])]]


def section(kind, name, values, **known):
    fields = kind.__dataclass_fields__
    for key, value in values.items():
        if key not in fields or key in known:
            sys.exit(f"{FILE}: unknown key {f'{name}.' if name else ''}{key}")
        default = fields[key].default_factory() if callable(fields[key].default_factory) else ""
        if key not in ("build", "tablet", "mac", "replay") and not isinstance(value, type(default)):
            sys.exit(f"{FILE}: {f'{name}.' if name else ''}{key} must be a {type(default).__name__}")
    return kind(**known, **values)


def load(start):
    start = Path(start).resolve()
    root = next((folder for folder in [start, *start.parents] if (folder / FILE).is_file()), None)
    if not root:
        sys.exit(MISSING)
    try:
        values = tomllib.loads((root / FILE).read_text())
    except tomllib.TOMLDecodeError as error:
        sys.exit(f"{root / FILE}: {error}")
    values.setdefault("name", root.name)
    for name, kind in {"build": Build, "tablet": Target, "mac": Target, "replay": Replay}.items():
        values[name] = section(kind, name, values.get(name, {}))
    return section(Project, "", values, root=root)


def expand(text, variables):
    try:
        return string.Template(text).substitute(os.environ | variables)
    except (KeyError, ValueError) as error:
        sys.exit(f"{FILE}: cannot expand {text!r}: {error}")
