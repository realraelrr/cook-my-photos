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
    def browser(self, p):
        try:
            return p.chromium.launch()
        except Error:
            try:
                return p.chromium.launch(channel="chrome")
            except Error as error:
                self.skipTest(f"No available Chromium or Chrome browser: {error}")

    def test_review_feedback(self):
        asset = Path(__file__).resolve().parents[1] / "assets" / "review.html"
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
            browser = self.browser(p)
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


    def test_trash_explicit_click_and_partial_failure(self):
        asset = Path(__file__).resolve().parents[1] / "assets" / "review.html"

        def photo(id, category, scene):
            return dict(id=id, name=id + ".png", category=category, group=scene,
                        reference=None, reason="Synthetic reason", thumb=None,
                        preview=None, size=1000, files=[id + ".png"])

        data = dict(runId="trash-one", trashEnabled=True, csrfToken="synthetic-token",
                    stats=dict(trashedItems=0, trashedFiles=0, trashedBytes=0),
                    feedback=dict(reviewed=[], keep=[], omit=[]),
                    albums=[dict(id="a", name="Album", items=[
                        photo("k", "keep", "Moment"), photo("p", "pending", "Unclear"),
                        photo("c", "choice", "Moment"), photo("s", "similar", "Burst"),
                        photo("q", "quality", "Blur")]),
                        dict(id="b", name="Another", items=[photo("z", "choice", "Trip")])])
        calls = []
        fail_feedback = False

        def api(route):
            url = route.request.url
            if url.endswith("/data.js"):
                route.fulfill(body="window.REVIEW_DATA=" + json.dumps(data) + ";",
                              content_type="application/javascript")
            elif url.endswith("/feedback"):
                request = route.request.post_data_json
                self.assertEqual(route.request.headers["x-cook-my-photos-token"], "synthetic-token")
                self.assertEqual(request["runId"], data["runId"])
                if fail_feedback:
                    route.fulfill(status=400, json={"error": "Synthetic save failure"})
                    return
                data["feedback"] = {key: request[key] for key in ["reviewed", "keep", "omit"]}
                route.fulfill(json={"feedback": data["feedback"]})
            elif url.endswith("/trash"):
                request = route.request.post_data_json
                self.assertEqual(data["feedback"], {key: request[key] for key in ["reviewed", "keep", "omit"]})
                calls.append(request)
                self.assertEqual(route.request.headers["x-cook-my-photos-token"], "synthetic-token")
                if len(calls) == 2:
                    route.fulfill(status=400, json={"error": "Synthetic stale plan"})
                    return
                moved = ["c"] if len(calls) == 1 else request["ids"]
                failed = ["p failed"] if len(calls) == 1 else []
                result = dict(trashedItems=len(moved), trashedFiles=len(moved),
                              trashedBytes=1000 * len(moved), failed=failed)
                data["runId"] = "trash-" + str(len(calls) + 1)
                for album in data["albums"]:
                    album["items"] = [x for x in album["items"] if x["id"] not in moved]
                data["feedback"] = {key: [id for id in request[key] if id not in moved]
                                    for key in ["reviewed", "keep", "omit"]}
                for key in data["stats"]:
                    data["stats"][key] += result[key]
                route.fulfill(json=dict(data=data, feedback=data["feedback"], result=result))
            else:
                route.fulfill(body=asset.read_text(), content_type="text/html")

        with sync_playwright() as p:
            browser = self.browser(p)
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("http://127.0.0.1:50000/**", api)
            page.goto("http://127.0.0.1:50000/")
            trash = page.locator("#trash")
            next_button = page.locator("#next")
            self.assertTrue(trash.is_disabled())
            page.get_by_role("button", name="Omit from highlights: p.png").click()
            next_button.click()
            next_button.click()
            self.assertEqual(trash.inner_text(), "Send 2 away · 2.00 KB")
            self.assertIn("2 files", page.locator("#trashInfo").inner_text())
            self.assertFalse(calls)  # review/navigation never moves files
            trash.click()
            page.get_by_text("Could not move: p failed").wait_for()
            self.assertEqual(calls[0], dict(runId="trash-one", reviewed=["p", "c"],
                                           keep=[], omit=["p"], ids=["p", "c"]))
            self.assertEqual(trash.inner_text(), "Send 1 away · 1.00 KB")
            self.assertIn("1 sent away", page.locator("#cleaned").inner_text())
            self.assertFalse(page.evaluate("!!localStorage.getItem('cook-my-photos:trash-one')"))
            self.assertIn("Burst", page.locator("h2").inner_text())

            fail_feedback = True
            page.get_by_role("button", name="Keep in highlights: s.png").click()
            page.get_by_text("Review not saved. Retry before closing.").wait_for()
            trash.click()
            page.get_by_text("Not moved: review could not be saved. Retry or reload.").wait_for()
            self.assertEqual(len(calls), 1)
            fail_feedback = False
            page.locator("#retrySave").click()
            page.locator("#saveStatus").wait_for(state="hidden")
            next_button.click()
            next_button.click()
            self.assertEqual(page.locator(".complete").count(), 0)
            page.locator(".album").nth(1).click()
            next_button.click()
            self.assertIn("Your review is complete", page.locator(".complete").inner_text())
            self.assertEqual(page.locator(".complete #trash").count(), 1)
            self.assertEqual(trash.inner_text(), "Send 3 away · 3.00 KB")
            self.assertEqual(len(calls), 1)
            trash.click()
            page.get_by_text("Cleanup stopped.", exact=False).wait_for()
            self.assertTrue(trash.is_disabled())
            self.assertEqual(calls[1]["ids"], ["p", "q", "z"])
            self.assertEqual(calls[1]["keep"], ["s"])

            # A failed request must be reconciled with fresh data before retry.
            page.reload()
            self.assertEqual(trash.inner_text(), "Send 3 away · 3.00 KB")
            trash.click()
            page.get_by_text("4 sent away", exact=False).wait_for()
            self.assertTrue(trash.is_disabled())
            self.assertEqual(trash.inner_text(), "Nothing to send")
            self.assertEqual(len(calls), 3)
            self.assertFalse(errors, errors)
            browser.close()


if __name__ == "__main__":
    unittest.main()
