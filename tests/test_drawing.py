import contextlib
import io
import struct
import sys
import tempfile
import threading
import unittest
import zlib
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from theatre import session, viewer

WIDTH, HEIGHT = 1620, 2160
STROKE = [(200, 900), (420, 1010), (700, 860), (1300, 1500)]
END = "() => { const p = trail.lastElementChild.points, m = trail.getScreenCTM(), e = p[p.length - 1];"
END += " return [m.a * e.x + m.e, m.d * e.y + m.f]; }"


def png(width, height):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    rows = zlib.compress((b"\0" + b"\xff" * width) * height)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", rows) + chunk(b"IEND", b"")


class DrawingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.browser = cls.enterClassContext(sync_playwright()).chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.session = session.Session(root / "run", {"project": "notes", "on": "tablet"})
        self.addCleanup(self.session.close)
        self.viewer = viewer.Viewer(self.session, 0)
        self.addCleanup(self.viewer.server_close)
        threading.Thread(target=self.viewer.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.viewer.shutdown)
        self.app = []
        self.session.listeners.append(self.app)
        self.session.add({"type": "window", "width": WIDTH, "height": HEIGHT})
        self.session.add_screen(1, png(WIDTH, HEIGHT))

    def open(self, width, height):
        self.page = self.browser.new_page(viewport={"width": width, "height": height})
        self.addCleanup(self.page.close)
        self.page.goto(self.viewer.url)
        self.page.wait_for_function("size && !view.hidden && image.naturalWidth")
        self.picture = self.page.evaluate(
            """() => { const b = image.getBoundingClientRect(), k = Math.min(b.width / size[0], b.height / size[1]);
            return [b.x + (b.width - size[0] * k) / 2, b.y + (b.height - size[1] * k) / 2, k]; }"""
        )

    def draw(self, points):
        """Draws with the mouse at pixels of the app's screen. Returns where the pointer ends."""
        left, top, scale = self.picture
        places = [(left + x * scale, top + y * scale) for x, y in points]
        self.page.mouse.move(*places[0])
        self.page.mouse.down()
        for place in places[1:]:
            self.page.mouse.move(*place, steps=5)
        self.page.mouse.up()
        self.page.wait_for_function("!sending && !queue.length")
        return places[-1]

    def test_a_stroke_reaches_the_app_and_shows_under_the_pointer(self):
        for size in (1900, 1000), (1000, 1200):
            with self.subTest(size):
                self.app.clear()
                self.open(*size)
                end = self.draw(STROKE)
                self.assertEqual({event["input"] for event in self.app}, {"pen"})
                for event, (x, y) in (self.app[0], STROKE[0]), (self.app[-1], STROKE[-1]):
                    self.assertAlmostEqual(event["x"], x, delta=3)
                    self.assertAlmostEqual(event["y"], y, delta=3)
                self.session.add(*({"type": "input", **event} for event in self.app))
                expect(self.page.locator("#trail polyline")).to_have_count(1)
                for drawn, pointer in zip(self.page.evaluate(END), end):
                    self.assertAlmostEqual(drawn, pointer, delta=2)

    def test_the_line_stays_until_a_picture_has_the_stroke(self):
        self.open(1200, 1000)
        lines = self.page.locator("#trail polyline")
        self.draw(STROKE)
        self.assertEqual(lines.count(), 0, "a stroke the app has not received is not shown")
        self.session.add(*({"type": "input", **event} for event in self.app))
        expect(lines).to_have_count(1)
        self.session.add({"type": "screen", "screen": 2, "width": WIDTH, "height": HEIGHT})
        self.page.wait_for_function("trail.lastElementChild.dataset.screen === '2'")
        self.session.add_screen(2, png(WIDTH, HEIGHT))
        expect(lines).to_have_count(0)


if __name__ == "__main__":
    unittest.main()
