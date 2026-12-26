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
# Page size, the turn at opening, the turn after.
VIEWS = [((1900, 1000), 0, 0), ((1000, 1200), 0, 0), ((1900, 1000), 90, 90), ((1000, 1200), 90, 270)]
END = "() => { const p = trail.lastElementChild.points, m = trail.getScreenCTM(), e = p[p.length - 1];"
END += " return [m.a * e.x + m.c * e.y + m.e, m.b * e.x + m.d * e.y + m.f]; }"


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

    def open(self, width, height, turned=0):
        self.session.add({"type": "screen", "screen": 1, "width": WIDTH, "height": HEIGHT, "turned": turned})
        self.page = self.browser.new_page(viewport={"width": width, "height": height})
        self.addCleanup(self.page.close)
        self.page.goto(self.viewer.url)
        self.page.wait_for_function("size && !view.hidden && image.naturalWidth")
        self.measure(turned)

    def turn(self, turned):
        """The app turns its content while the page is open; its picture arrives before its size."""
        self.session.add_screen(2, png(WIDTH, HEIGHT))
        self.session.add({"type": "screen", "screen": 2, "width": WIDTH, "height": HEIGHT, "turned": turned})
        self.page.wait_for_function("degrees => get('turn').style.rotate === `${-degrees}deg`", arg=turned)
        self.measure(turned)

    def measure(self, turned):
        self.turned = turned
        self.picture = self.page.evaluate(
            """([w, h]) => { const b = view.getBoundingClientRect(), k = Math.min(b.width / w, b.height / h);
            return [b.x + (b.width - w * k) / 2, b.y + (b.height - h * k) / 2, k]; }""",
            [HEIGHT, WIDTH] if turned % 180 else [WIDTH, HEIGHT],
        )

    def upright(self, x, y):
        """Where a pixel of the app's screen is in the picture once that is turned back."""
        return {0: (x, y), 90: (y, WIDTH - x), 270: (HEIGHT - y, x)}[self.turned]

    def draw(self, points):
        """Draws with the mouse at pixels of the app's screen. Returns where the pointer ends."""
        left, top, scale = self.picture
        places = [(left + x * scale, top + y * scale) for x, y in (self.upright(*point) for point in points)]
        self.page.mouse.move(*places[0])
        self.page.mouse.down()
        for place in places[1:]:
            self.page.mouse.move(*place, steps=5)
        self.page.mouse.up()
        self.page.wait_for_function("!sending && !queue.length")
        return places[-1]

    def test_a_stroke_reaches_the_app_and_shows_under_the_pointer(self):
        for size, turned, later in VIEWS:
            with self.subTest(size=size, turned=turned, later=later):
                self.app.clear()
                self.open(*size, turned)
                if later != turned:
                    self.turn(later)
                end = self.draw(STROKE)
                self.assertEqual({event["input"] for event in self.app}, {"pen"})
                for event, (x, y) in (self.app[0], STROKE[0]), (self.app[-1], STROKE[-1]):
                    self.assertAlmostEqual(event["x"], x, delta=3)
                    self.assertAlmostEqual(event["y"], y, delta=3)
                self.session.add(*({"type": "input", "t": 0, **event} for event in self.app))
                expect(self.page.locator("#trail polyline")).to_have_count(1)
                for drawn, pointer in zip(self.page.evaluate(END), end):
                    self.assertAlmostEqual(drawn, pointer, delta=2)

    def test_a_turn_waits_for_its_picture(self):
        self.open(1200, 1000)
        self.session.add({"type": "screen", "screen": 2, "width": WIDTH, "height": HEIGHT, "turned": 90})
        self.page.wait_for_function("turns[2] === 90")
        self.assertEqual(self.page.evaluate("get('turn').style.rotate"), "0deg")
        self.session.add_screen(2, png(WIDTH, HEIGHT))
        self.page.wait_for_function("get('turn').style.rotate === '-90deg'")

    def test_the_line_stays_until_a_picture_has_the_stroke(self):
        self.open(1200, 1000)
        lines = self.page.locator("#trail polyline")
        self.draw(STROKE)
        self.assertEqual(lines.count(), 0, "a stroke the app has not received is not shown")
        self.session.add(*({"type": "input", "t": 0, **event} for event in self.app))
        expect(lines).to_have_count(1)
        self.session.add({"type": "screen", "screen": 2, "width": WIDTH, "height": HEIGHT})
        self.page.wait_for_function("trail.lastElementChild.dataset.screen === '2'")
        self.session.add_screen(2, png(WIDTH, HEIGHT))
        expect(lines).to_have_count(0)


if __name__ == "__main__":
    unittest.main()
