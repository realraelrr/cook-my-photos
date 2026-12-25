"""Optional browser regression test; no real photographs or runtime dependency."""
import base64
import json
from pathlib import Path
import shutil
import tempfile
import unittest

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "Install Playwright and Chromium or Chrome to run browser tests")
class ReviewBrowser(unittest.TestCase):
    def test_review_feedback(self):
        asset = Path(__file__).resolve().parents[1] / "assets" / "review.html"
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
            try:
                browser = p.chromium.launch()
            except Error:
                try:
                    browser = p.chromium.launch(channel="chrome")
                except Error as error:
                    self.skipTest(f"No available Chromium or Chrome browser: {error}")
            root = Path(tmp)
            shutil.copyfile(asset, root / "index.html")
            pixel = base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aKXcAAAAASUVORK5CYII="
            )
            (root / "thumb.png").write_bytes(pixel)
            (root / "original.png").write_bytes(pixel)

            def photo(id, category, scene, reference=None, preview=None):
                return dict(id=id, name=id + ".png", category=category, group=scene,
                            reference=reference, reason="Synthetic reason", thumb="thumb.png",
                            preview=preview, size=1)

            data = dict(runId="run-one", albums=[dict(id="a", name="Album", items=[
                photo("k", "keep", "Moment", preview="original.png"),
                photo("p", "pending", "Unclear"),
                photo("c", "choice", "Moment", "k", "missing.png"),
                photo("s", "similar", "Burst", "k"),
                photo("q", "quality", "Blur"),
            ])])

            def write_data():
                (root / "data.js").write_text("window.REVIEW_DATA=" + json.dumps(data) + ";")

            write_data()
            page = browser.new_page(accept_downloads=True)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto((root / "index.html").as_uri())

            def button(id):
                return page.locator("#" + id)

            def feedback():
                with page.expect_download() as download:
                    button("export").click()
                return json.loads(Path(download.value.path()).read_text())

            # Uncertainty first; Next accepts only the displayed group.
            self.assertIn("Unclear", page.locator("h2").inner_text())
            self.assertEqual(button("next").inner_text(), "Accept & next →")
            page.get_by_role("button", name="Omit from highlights: p.png").click()
            button("next").click()
            self.assertIn("Moment", page.locator("h2").inner_text())

            # Navigation is not acceptance; last-card acceptance sends us
            # back to still-unreviewed groups.
            button("jump").select_option("3")
            self.assertIn("Blur", page.locator("h2").inner_text())
            button("prev").click()
            self.assertIn("Burst", page.locator("h2").inner_text())
            button("jump").select_option("3")
            self.assertEqual(button("next").inner_text(), "Accept & review rest →")
            button("next").click()
            self.assertIn("Moment", page.locator("h2").inner_text())
            self.assertEqual(feedback()["reviewed"], ["p", "q"])

            page.get_by_role("button", name="Keep in highlights: c.png").click()
            page.get_by_role("button", name="Enlarge c.png").click()
            page.locator("#large .big").nth(1).get_by_text("· Reduced preview").wait_for()
            self.assertNotIn("Reduced preview", page.locator("#large .big").first.inner_text())
            page.keyboard.press("Escape")
            button("next").click()

            # Omit a suggested highlight without adding review credits.
            button("mode").select_option("keep")
            page.get_by_role("button", name="Omit from highlights: k.png").click()
            button("next").click()
            expected = dict(runId="run-one", reviewed=["p", "c", "q"], keep=["c"], omit=["k", "p"])
            self.assertEqual(feedback(), expected)
            page.reload()
            self.assertEqual(feedback(), expected)
            self.assertIn("Burst", page.locator("h2").inner_text())

            data["runId"] = "run-two"
            write_data()
            page.reload()
            self.assertEqual(feedback(), dict(runId="run-two", reviewed=[], keep=[], omit=[]))
            self.assertFalse(errors, errors)
            page.close()
            browser.close()


if __name__ == "__main__":
    unittest.main()
