import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from theatre import build, cli, project


class ProjectCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (self.root / "ui").mkdir()

    def configure(self, text):
        (self.root / "theatre.toml").write_text(text)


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


if __name__ == "__main__":
    unittest.main()
