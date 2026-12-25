"""Optional browser regression test; no real photographs or runtime dependency."""
import base64
import json
import os
import re
import subprocess
import sys
from pathlib import Path
import shutil
import tempfile
import unittest

from PIL import Image

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None


BRIEF = {
    "purpose": "Synthetic highlights",
    "criteria": {"Distinct memory": "Favor unique moments", "Stronger representative": "Favor clear gestures",
                 "Usable quality": "Reject unusable blur"},
    "strictness": "Decisive", "tradeoffs": "Preserve unique moments",
}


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
                            reference=reference, criterion={"choice": "Distinct memory", "similar": "Stronger representative", "quality": "Usable quality"}.get(category),
                            reason={"choice": "Subject faces away", "similar": "Same scene, less engaging gesture", "quality": "Subject blurred", "pending": "Unclear subject"}.get(category), thumb="thumb.png",
                            preview=preview, size=1)

            data = dict(runId="run-one", brief=BRIEF, albums=[dict(id="a", name="Album", items=[
                photo("k", "keep", "Moment", preview="original.png"),
                photo("p", "pending", "Unclear"),
                photo("c", "choice", "Moment", "k", "missing.png"),
                photo("s", "similar", "Burst", "k2"),
                photo("q", "quality", "Blur"),
                photo("k2", "keep", "Burst", preview="original.png"),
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
            self.assertEqual(page.locator(".shelf h3").inner_text(), "Pending · keep")
            self.assertEqual(page.locator(".tile").get_attribute("data-state"), "pending")
            page.get_by_role("button", name="Omit from highlights: p.png").click()
            self.assertEqual(page.locator(".tile").get_attribute("data-state"), "exclude")
            self.assertEqual(page.locator(".tile").get_attribute("aria-label"), "p.png: You omitted · pending")
            self.assertEqual(page.locator(".tile button.mark").inner_text(), "×")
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

            self.assertEqual(page.locator(".shelf h3").all_inner_texts(), ["Suggested keep", "Suggested exclusions"])
            self.assertEqual(page.locator(".tile[data-state=keep]").count(), 1)
            self.assertEqual(page.locator(".tile[data-state=exclude]").count(), 1)
            self.assertEqual(page.locator(".tile .decision").count(), 0)
            self.assertEqual(page.locator(".tile .refchip").count(), 0)
            self.assertEqual(page.locator(".tile .criterion").count(), 0)
            self.assertEqual(page.locator(".tile button.mark").inner_text(), "♡")
            self.assertIn("Distinct memory", page.locator(".scenehead").inner_text())
            self.assertIn("Favor unique moments", page.locator(".scenehead").inner_text())
            self.assertIn("Subject faces away", page.locator(".tile[data-state=exclude] .note").inner_text())
            page.get_by_role("button", name="Enlarge c.png").click()
            self.assertEqual(page.locator("#large .big .decision").all_inner_texts(), ["Keep", "Exclude"])
            self.assertIn("Distinct memory — Favor unique moments", page.locator("#large .big").nth(1).inner_text())
            page.keyboard.press("Escape")
            page.get_by_role("button", name="Keep in highlights: c.png").click()
            self.assertEqual(page.locator(".tile[data-state=keep]").count(), 2)
            self.assertEqual(page.locator(".tile button.mark").inner_text(), "♥")
            self.assertEqual(page.locator(".tile").nth(1).get_attribute("aria-label"), "c.png: Rescued · keep")
            page.get_by_role("button", name="Enlarge c.png").click()
            page.locator("#large .big").nth(1).get_by_text("· Reduced preview").wait_for()
            self.assertNotIn("Reduced preview", page.locator("#large .big").first.inner_text())
            expect(page.get_by_role("link", name="Open original-size preview: k.png")).to_be_visible()
            self.assertEqual(page.locator("#large a:visible").count(), 1)
            self.assertEqual(page.locator("#large .big .decision").all_inner_texts(), ["Keep", "Rescued · keep"])
            # Same explicit state and reason on a narrow viewport, independent of shelf position.
            page.set_viewport_size({"width": 390, "height": 844})
            self.assertTrue(page.locator("#large .big .decision").nth(1).is_visible())
            self.assertIn("Subject faces away", page.locator("#large .big").nth(1).inner_text())
            page.set_viewport_size({"width": 1280, "height": 720})
            page.keyboard.press("Escape")
            button("next").click()

            # Omit a suggested highlight without adding review credits.
            button("mode").select_option("keep")
            button("jump").select_option("1")
            page.get_by_role("button", name="Omit from highlights: k.png").click()
            self.assertEqual(page.locator(".tile").get_attribute("aria-label"), "k.png: You omitted · suggested keep")
            self.assertEqual(page.locator(".tile button.mark").inner_text(), "×")
            button("next").click()
            button("mode").select_option("choice")
            button("jump").select_option("0")
            self.assertEqual(page.locator(".shelf h3").first.inner_text(), "Suggested keep")
            self.assertEqual(page.locator(".tile").first.get_attribute("aria-label"), "k.png: You omitted · suggested keep")
            self.assertEqual(page.locator(".tile").nth(1).get_attribute("aria-label"), "c.png: Rescued · keep")
            self.assertEqual(page.locator(".mark-symbol").inner_text(), "×")
            self.assertEqual(page.locator(".tile button.mark").inner_text(), "♥")
            page.get_by_role("button", name="Enlarge c.png").click()
            self.assertEqual(page.locator("#large .big .decision").all_inner_texts(), ["You omitted · suggested keep", "Rescued · keep"])
            page.keyboard.press("Escape")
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


    def test_cli_criteria_and_served_review(self):
        cli = Path(__file__).resolve().parents[1] / "scripts" / "curate.py"
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
            browser = self.browser(p)
            root = Path(tmp)
            source, work, fake_trash = root / "photos", root / "work", root / "fake-trash"
            source.mkdir()
            fake_trash.mkdir()
            for name, color in [("strong.jpg", "green"), ("repeat.jpg", "orange"), ("blur.jpg", "blue")]:
                Image.new("RGB", (800, 600), color).save(source / name)
            dense = source / "full"
            dense.mkdir()
            for name in [f"reference-{n}.jpg" for n in range(4)] + [f"candidate-{n}.jpg" for n in range(11)]:
                Image.new("RGB", (800, 600), "purple").save(dense / name)
            def source_bytes():
                return {f.relative_to(source).as_posix(): f.read_bytes() for f in source.rglob("*.jpg")}
            originals = source_bytes()
            def run(*args):
                subprocess.run([sys.executable, str(cli), *map(str, args)], check=True, capture_output=True)
            run("prepare", source, work)
            inv = json.loads((work / "inventory.json").read_text())
            ids = {i["name"]: i["id"] for i in inv["items"]}
            brief = {**BRIEF, "criteria": {"保留最佳表情": "同一场景优先保留自然的表情",
                                            "画面可用性": "关键主体不应明显失焦"}}
            (work / "selection-brief.json").write_text(json.dumps(brief))
            verdicts = [
                dict(id=ids["strong.jpg"], group="Scene", category="keep", criterion=None, reason=None, reference=None),
                dict(id=ids["repeat.jpg"], group="Scene", category="similar", criterion="保留最佳表情",
                     reason="人物闭眼", reference=ids["strong.jpg"]),
                dict(id=ids["blur.jpg"], group="Scene", category="quality", criterion="画面可用性",
                     reason="主体明显失焦", reference=None),
            ]
            for n in range(4):
                verdicts.append(dict(id=ids[f"full/reference-{n}.jpg"], group="Dense burst", category="keep",
                                     criterion=None, reason=None, reference=None))
            for n in range(11):
                verdicts.append(dict(id=ids[f"full/candidate-{n}.jpg"], group="Dense burst",
                                     category="similar" if n % 2 else "choice",
                                     criterion="保留最佳表情" if n % 2 else "画面可用性",
                                     reason="人物神态不自然；与保留画面相比，主体轮廓不完整，动作不够清晰，构图也相对偏移。",
                                     reference=ids[f"full/reference-{n % 4}.jpg"]))
            (work / "verdicts.json").write_text(json.dumps(verdicts))
            run("review", work, work / "verdicts.json")

            # Real local HTTP service and browser, but no actual OS Trash writes.
            mock = root / "test-module"
            mock.mkdir()
            (mock / "send2trash.py").write_text(
                "from pathlib import Path\n"
                f"def send2trash(path): Path(path).rename(Path({str(fake_trash)!r}) / Path(path).name)\n")
            env = {**os.environ, "PYTHONPATH": str(mock) + os.pathsep + os.environ.get("PYTHONPATH", "")}
            server = subprocess.Popen([sys.executable, str(cli), "serve", str(work)],
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
            try:
                origin = re.search(r"http://127\.0\.0\.1:\d+", server.stdout.readline()).group(0)
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(origin)
                page.locator(".album").filter(has_text="full").click()
                self.assertEqual(page.locator(".tile").count(), 15)
                self.assertEqual(page.locator(".tile .decision").count(), 0)
                self.assertEqual(page.locator(".tile .refchip").count(), 15)
                self.assertEqual(set(page.locator(".tile .refchip").all_inner_texts()), {"A", "B", "C", "D"})
                self.assertEqual(page.locator(".scenehead .criterion-rule").count(), 2)
                self.assertEqual(page.locator(".tile .criterion").count(), 11)
                for width, height in [(1280, 720), (920, 650), (768, 1024), (390, 844)]:
                    with self.subTest(viewport=(width, height)):
                        page.set_viewport_size({"width": width, "height": height})
                        tiles = page.locator(".tile").all()
                        boxes = [tile.bounding_box() for tile in tiles]
                        # Each card fully contains header, image, criteria/note
                        # and filename; no part may paint into the next card.
                        for tile, box in zip(tiles, boxes):
                            for child in tile.locator(":scope > *").all():
                                rect = child.bounding_box()
                                if rect is None:  # empty explanation/control is intentionally hidden
                                    continue
                                self.assertGreaterEqual(rect["y"] + 1, box["y"])
                                self.assertLessEqual(rect["y"] + rect["height"], box["y"] + box["height"] + 1)
                        for i, a in enumerate(boxes):
                            for b in boxes[i + 1:]:
                                horizontal = min(a["x"] + a["width"], b["x"] + b["width"]) - max(a["x"], b["x"])
                                vertical = min(a["y"] + a["height"], b["y"] + b["height"]) - max(a["y"], b["y"])
                                self.assertFalse(horizontal > 1 and vertical > 1, (width, height, a, b))
                        tiles[-1].locator(".meta").scroll_into_view_if_needed()
                        expect(tiles[-1].locator(".meta")).to_be_in_viewport()
                page.set_viewport_size({"width": 1280, "height": 800})
                page.locator(".album").filter(has_text="photos").click()
                self.assertEqual(page.locator(".shelf h3").all_inner_texts(), ["Suggested keep", "Suggested exclusions"])
                self.assertEqual(page.locator(".tile[data-state=keep]").count(), 1)
                self.assertEqual(page.locator(".tile[data-state=exclude]").count(), 1)
                self.assertEqual(page.locator(".tile .criterion").count(), 0)
                self.assertEqual(page.locator(".tile .refchip").count(), 0)
                self.assertEqual(page.locator(".scenehead .criterion-rule").inner_text(), "保留最佳表情:")
                self.assertIn("同一场景优先保留自然的表情", page.locator(".scenehead").inner_text())
                self.assertEqual(page.locator(".tile[data-state=exclude] .note").inner_text(), "人物闭眼")
                page.get_by_role("button", name="Enlarge repeat.jpg").click()
                self.assertEqual(page.locator("#large .big .decision").all_inner_texts(), ["Keep", "Exclude"])
                self.assertTrue(page.locator("#large .big p").nth(1).inner_text().startswith("repeat.jpg"))
                self.assertEqual(page.locator("#overlayTitle").count(), 0)
                self.assertIn("保留最佳表情 — 同一场景优先保留自然的表情", page.locator("#large .big").nth(1).inner_text())
                expect(page.locator("#large img").first).to_have_js_property("naturalWidth", 800)
                expect(page.locator("#large img").nth(1)).to_have_js_property("naturalWidth", 800)
                expect(page.get_by_role("link", name="Open original-size preview: repeat.jpg")).to_be_visible()
                self.assertEqual(page.locator("#large a:visible").count(), 2)
                with page.expect_popup() as native:
                    page.get_by_role("link", name="Open original-size preview: repeat.jpg").click()
                native.value.wait_for_load_state()
                self.assertTrue(native.value.url.startswith(origin + "/preview/"))
                expect(native.value.locator("img")).to_have_js_property("naturalWidth", 800)
                native.value.close()
                page.set_viewport_size({"width": 390, "height": 844})
                expect(page.locator("#large .big .decision").nth(1)).to_be_in_viewport()
                expect(page.locator("#large .big .note")).to_be_in_viewport()
                page.get_by_role("button", name="Close · Esc").click()
                count_before = page.locator("#count").inner_text()
                page.get_by_text("Selection brief", exact=True).focus()
                page.keyboard.press("Space")
                expect(page.locator(".brief")).to_have_js_property("open", True)
                self.assertEqual(page.locator("#count").inner_text(), count_before)
                self.assertTrue(page.locator("#trash").is_disabled())
                self.assertIn("保留最佳表情", page.locator("#briefContent").inner_text())
                self.assertIn("同一场景优先保留自然的表情", page.locator("#briefContent").inner_text())
                page.keyboard.press("Space")
                expect(page.locator(".brief")).to_have_js_property("open", False)
                self.assertEqual(page.locator("#count").inner_text(), count_before)
                self.assertTrue(page.locator("#trash").is_disabled())
                page.get_by_role("button", name="Keep in highlights: repeat.jpg").click()
                self.assertEqual(page.locator(".tile[data-state=keep]").count(), 2)
                self.assertEqual(page.locator(".tile button.mark").inner_text(), "♥")
                page.locator("#next").click()
                self.assertEqual(page.locator(".tile[data-state=exclude]").count(), 1)
                self.assertEqual(page.locator(".shelf h3").inner_text(), "Suggested exclusions")
                page.get_by_role("button", name="Enlarge blur.jpg").click()
                self.assertEqual(page.locator("#large .big").count(), 1)
                self.assertIn("主体明显失焦", page.locator("#large .big").inner_text())
                page.get_by_role("button", name="Close · Esc").click()
                page.locator("#next").click()
                self.assertEqual(source_bytes(), originals)
                self.assertEqual(list(fake_trash.iterdir()), [])
                self.assertIn("Move 1 to Trash", page.locator("#trash").inner_text())
                page.locator("#trash").click()
                page.get_by_text("1 sent away", exact=False).wait_for()
                self.assertEqual(source_bytes(),
                                 {k: v for k, v in originals.items() if k != "blur.jpg"})
                self.assertEqual((fake_trash / "blur.jpg").read_bytes(), originals["blur.jpg"])
                self.assertFalse(errors, errors)
            finally:
                server.terminate()
                server.communicate(timeout=10)
                browser.close()

    def test_trash_explicit_click_and_partial_failure(self):
        asset = Path(__file__).resolve().parents[1] / "assets" / "review.html"

        def photo(id, category, scene, reference=None):
            return dict(id=id, name=id + ".png", category=category, group=scene,
                        reference=reference, criterion={"choice": "Distinct memory", "similar": "Stronger representative", "quality": "Usable quality"}.get(category), reason="Synthetic reason", thumb=None,
                        preview=None, size=1000, files=[id + ".png"])

        data = dict(runId="trash-one", brief=BRIEF, trashEnabled=True, csrfToken="synthetic-token",
                    stats=dict(trashedItems=0, trashedFiles=0, trashedBytes=0),
                    feedback=dict(reviewed=[], keep=[], omit=[]),
                    albums=[dict(id="a", name="Album", items=[
                        photo("k", "keep", "Moment"), photo("p", "pending", "Unclear"),
                        photo("c", "choice", "Moment"), photo("s", "similar", "Burst", "k2"),
                        photo("q", "quality", "Blur"), photo("k2", "keep", "Burst")]),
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
            self.assertEqual(trash.inner_text(), "Move 2 to Trash · 2.00 KB")
            self.assertIn("2 files", page.locator("#trashInfo").inner_text())
            self.assertFalse(calls)  # review/navigation never moves files
            trash.click()
            page.get_by_text("Could not move: p failed").wait_for()
            self.assertEqual(calls[0], dict(runId="trash-one", reviewed=["p", "c"],
                                           keep=[], omit=["p"], ids=["p", "c"]))
            self.assertEqual(trash.inner_text(), "Move 1 to Trash · 1.00 KB")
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
            self.assertEqual(trash.inner_text(), "Move 3 to Trash · 3.00 KB")
            self.assertEqual(len(calls), 1)
            trash.click()
            page.get_by_text("Cleanup stopped.", exact=False).wait_for()
            self.assertTrue(trash.is_disabled())
            self.assertEqual(calls[1]["ids"], ["p", "q", "z"])
            self.assertEqual(calls[1]["keep"], ["s"])

            # A failed request must be reconciled with fresh data before retry.
            page.reload()
            self.assertEqual(trash.inner_text(), "Move 3 to Trash · 3.00 KB")
            trash.click()
            page.get_by_text("4 sent away", exact=False).wait_for()
            self.assertTrue(trash.is_disabled())
            self.assertEqual(trash.inner_text(), "Nothing to move")
            self.assertEqual(len(calls), 3)
            self.assertFalse(errors, errors)
            browser.close()


if __name__ == "__main__":
    unittest.main()
