import contextlib
import http.client
import io
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import theatre

RELOAD_1 = b"event: reload\ndata: 1\n"
RELOAD_2 = b"event: reload\ndata: 2\n"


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
        (self.root / "app/escape").symlink_to(self.root)
        self.log = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        args = theatre.parser().parse_args(
            ["serve", "--host", "127.0.0.1", "--port", "0"]
            + ["--module", f"Fixture.App={self.root / 'app'}", "--module", f"Fixture={self.root / 'outer'}"]
        )
        self.server = theatre.Server(args.module, (args.host, args.port), debounce=0.2, keepalive=0.05)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def request(self, path):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        connection.request("GET", path)
        response = connection.getresponse()
        self.addCleanup(response.close)
        return response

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

    def test_idle_stream_is_uncached_and_pings(self):
        stream = self.request("/events")
        self.assertEqual(stream.getheader("Content-Type"), "text/event-stream")
        self.assertEqual(stream.getheader("Cache-Control"), "no-cache")
        self.assertEqual(frame(stream), b": ping\n")

    def test_edit_reloads_every_connected_client(self):
        first, second, closed = self.request("/events"), self.request("/events"), self.request("/events")
        closed.close()
        self.write("app/Main.qml", "edited")
        self.assertEqual(next_reload(first), RELOAD_1)
        self.assertEqual(next_reload(second), RELOAD_1)
        self.assertIn("reload 1\n", self.log.getvalue())

    def test_create_and_delete_reload_with_increasing_ids(self):
        stream = self.request("/events")
        self.write("outer/New.qml", "new")
        self.assertEqual(next_reload(stream), RELOAD_1)
        (self.root / "outer/Other.qml").unlink()
        self.assertEqual(next_reload(stream), RELOAD_2)

    def test_burst_of_edits_sends_one_reload(self):
        stream = self.request("/events")
        for size in range(5):
            self.write("app/Main.qml", "x" * size)
            time.sleep(0.02)
        self.assertEqual(next_reload(stream), RELOAD_1)
        quiet_until = time.monotonic() + 0.5
        while time.monotonic() < quiet_until:
            self.assertEqual(frame(stream), b": ping\n")


class CliTest(unittest.TestCase):
    def test_serve_defaults_to_the_tablet_usb_address(self):
        args = theatre.parser().parse_args(["serve", "--module", f"Fixture.App={Path(__file__).parent}"])
        self.assertEqual((args.host, args.port), ("10.11.99.2", 8431))

    def test_serve_rejects_a_missing_module_directory(self):
        for module in "Fixture.App=/nonexistent", "Fixture.App=", "Fixture.App":
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                theatre.parser().parse_args(["serve", "--module", module])

    def test_snapshot_skips_a_symlink_loop(self):
        with tempfile.TemporaryDirectory() as root:
            os.symlink("loop", os.path.join(root, "loop"))
            self.assertEqual(theatre.snapshot([root]), {})


if __name__ == "__main__":
    unittest.main()
