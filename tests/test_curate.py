import json
import importlib.util
import re
import uuid
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

CLI = Path(__file__).resolve().parent.parent / "scripts" / "curate.py"
SPEC = importlib.util.spec_from_file_location("curate", CLI)
curate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(curate)

BRIEF = {
    "purpose": "Synthetic trip highlights",
    "criteria": {"Distinct memory": "Select distinct viewpoints",
                 "Stronger representative": "Choose the best gesture in repeats",
                 "Usable quality": "Exclude irrecoverably blurred photos"},
    "strictness": "Decisive",
    "tradeoffs": "Preserve irreplaceable photos",
}


class CuratorCLI(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.source = self.base / "source"
        self.work = self.base / "work"
        self.album = self.source / "trip"
        self.album.mkdir(parents=True)
        self.image("trip/strong.jpg", (200, 20, 40), "2026:01:01 10:00:00")
        self.image("trip/variant.JPG", (205, 22, 47), "2026:01:01 10:00:01")
        self.image("trip/other.png", (10, 50, 180))
        self.image("other/scene.jpg", (55, 120, 55), "2026:01:02 10:00:00")
        # RAW payloads are synthetic opaque originals; no RAW decoder needed.
        (self.album / "strong.RAF").write_bytes(b"synthetic RAW pair")
        (self.album / "rawonly.RAF").write_bytes(b"synthetic RAW only")
        (self.album / "broken.jpg").write_bytes(b"not an image")
        (self.album / "movie.mov").write_bytes(b"not a photo")
        (self.source / "Example.photoslibrary").mkdir()
        self.image("Example.photoslibrary/hidden.jpg", (0, 0, 0))
        if hasattr(os, "symlink"):
            (self.source / "symlink.jpg").symlink_to(self.album / "strong.jpg")
        self.before = self.sources()

    def image(self, relative, color, capture=None):
        path = self.source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        image = Image.new("RGB", (80, 100), color)
        if capture:
            exif = image.getexif()
            exif[36867] = capture
            exif[274] = 6
            image.save(path, exif=exif)
        else:
            image.save(path)

    def sources(self):
        return {p.relative_to(self.source).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in self.source.rglob("*") if p.is_file()}

    def run_cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, str(CLI), *map(str, args)],
                                capture_output=True, text=True)
        if ok:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def prepare(self):
        self.run_cli("prepare", self.source, self.work, "--jobs", "2")
        self.inv = json.loads((self.work / "inventory.json").read_text())
        self.byname = {i["name"]: i for i in self.inv["items"]}
        self.assertEqual(len(self.inv["items"]), 6)
        self.ids = {name: item["id"] for name, item in self.byname.items()}
        (self.work / "selection-brief.json").write_text(json.dumps(BRIEF))
        verdicts = []
        for item in self.inv["items"]:
            name = item["name"]
            category = ("pending" if item["pending_reason"] else
                        "similar" if name == "trip/variant.JPG" else
                        "choice" if name == "trip/other.png" else "keep")
            ref = self.ids["trip/strong.jpg"] if category == "similar" else None
            verdicts.append({"id": item["id"], "group": "scene", "category": category,
                             "criterion": {"similar": "Stronger representative", "choice": "Distinct memory"}.get(category),
                             "reason": "Less engaging gesture" if ref else None, "reference": ref})
        self.verdicts = verdicts
        self.verdict_file = self.work / "verdicts.json"
        self.verdict_file.write_text(json.dumps(verdicts))
        return self

    def review(self):
        self.run_cli("review", self.work, self.verdict_file)
        self.plan = json.loads((self.work / "review-plan.json").read_text())
        self.feedback_path = self.work / "review-feedback.json"
        self.assertTrue((self.work / "index.html").is_file())
        data = (self.work / "data.js").read_text()
        ui = json.loads(data.removeprefix("window.REVIEW_DATA = ").removesuffix(";\n"))
        self.assertEqual(ui["runId"], self.plan["runId"])
        self.assertEqual(ui["brief"], BRIEF)
        self.assertEqual(self.plan["brief"], BRIEF)
        records = {i["id"]: i for a in ui["albums"] for i in a["items"]}
        self.assertEqual(len(records), 6)
        self.assertEqual(records[self.ids["trip/variant.JPG"]]["criterion"], "Stronger representative")
        self.assertEqual(records[self.ids["trip/variant.JPG"]]["reason"], "Less engaging gesture")
        self.assertIsNone(records[self.ids["trip/other.png"]]["reason"])
        self.assertEqual(records[self.ids["trip/strong.jpg"]]["files"],
                         ["trip/strong.jpg", "trip/strong.RAF"])
        self.assertTrue(records[self.ids["trip/rawonly.RAF"]]["pending_reason"])
        return self

    def feedback(self, reviewed=(), keep=(), omit=(), run_id=None):
        self.feedback_path.write_text(json.dumps({"runId": run_id or self.plan["runId"],
                                                 "reviewed": list(reviewed),
                                                 "keep": list(keep), "omit": list(omit)}))

    def output_files(self, dest):
        return {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}

    def test_prepare_pairs_order_pending_and_skips(self):
        self.prepare()
        ids = [i["id"] for i in self.inv["items"]]
        self.assertEqual(set(ids), {i for s in self.inv["sheets"] for i in s["ids"]})
        self.assertEqual(len(ids), sum(len(s["ids"]) for s in self.inv["sheets"]))
        self.assertEqual(len(self.byname["trip/strong.jpg"]["files"]), 2)
        self.assertTrue(self.byname["trip/rawonly.RAF"]["pending_reason"])
        self.assertTrue(self.byname["trip/broken.jpg"]["pending_reason"])
        self.assertIsNone(self.byname["trip/broken.jpg"]["thumbnail"])
        self.assertEqual(self.byname["trip/strong.jpg"]["time_basis"], "EXIF camera wall time")
        with Image.open(self.work / self.byname["trip/strong.jpg"]["thumbnail"]) as image:
            self.assertEqual(image.size, (100, 80))  # orientation honored
        skipped = {i["path"] for i in self.inv["skipped"]}
        self.assertIn("trip/movie.mov", skipped)
        self.assertIn("Example.photoslibrary", skipped)
        self.assertEqual(self.before, self.sources())
        # Stable IDs across independent preparations of unchanged source.
        new = self.base / "work2"
        self.run_cli("prepare", self.source, new)
        inv2 = json.loads((new / "inventory.json").read_text())
        self.assertEqual(ids, [i["id"] for i in inv2["items"]])

    def test_review_coverage_and_reference_validation(self):
        self.prepare()
        cases = [
            self.verdicts[:-1],
            self.verdicts + [self.verdicts[0]],
            [{**v, "id": "invented"} if i == 0 else v for i, v in enumerate(self.verdicts)],
            [{**v, "reference": self.ids["other/scene.jpg"]} if v["category"] == "similar" else v
             for v in self.verdicts],
            [{**v, "reference": self.ids["trip/rawonly.RAF"]} if v["category"] == "similar" else v
             for v in self.verdicts],
            [{**v, "reference": None} if v["category"] == "similar" else v
             for v in self.verdicts],
            [{**v, "group": "Unrelated moment"} if v["category"] == "similar" else v
             for v in self.verdicts],
            [{**v, "criterion": None} if v["category"] == "choice" else v
             for v in self.verdicts],
            [{**v, "criterion": "Invented criterion"} if v["category"] == "choice" else v
             for v in self.verdicts],
            [{**v, "criterion": "Distinct memory"} if v["category"] == "keep" else v
             for v in self.verdicts],
            [{**v, "reason": None} if v["category"] == "similar" else v
             for v in self.verdicts],
            [{**v, "category": "quality", "criterion": "Usable quality"} if v["category"] == "choice" else v
             for v in self.verdicts],
            [{**v, "category": "keep"} if v["id"] == self.ids["trip/broken.jpg"] else v
             for v in self.verdicts],
        ]
        for entries in cases:
            with self.subTest(entries=entries):
                self.verdict_file.write_text(json.dumps(entries))
                self.run_cli("review", self.work, self.verdict_file, ok=False)
                self.assertFalse((self.work / "index.html").exists())
        self.verdict_file.write_text(json.dumps(self.verdicts))
        self.review()

    def test_brief_required_and_bound_to_feedback(self):
        self.prepare()
        path = self.work / "selection-brief.json"
        path.unlink()
        self.run_cli("review", self.work, self.verdict_file, ok=False)
        path.write_text(json.dumps({**BRIEF, "criteria": {}}))
        self.run_cli("review", self.work, self.verdict_file, ok=False)
        self.assertFalse((self.work / "index.html").exists())
        path.write_text(json.dumps(BRIEF))
        self.review()
        old_id = self.plan["runId"]
        self.feedback(reviewed=[self.ids["trip/variant.JPG"]])
        changed = {**BRIEF, "strictness": "Keep broader coverage"}
        path.write_text(json.dumps(changed))
        # Existing plan remains bound to the original snapshot until re-review.
        self.assertEqual(curate.load_plan(self.work)["brief"], BRIEF)
        self.run_cli("review", self.work, self.verdict_file)
        plan = curate.load_plan(self.work)
        self.assertEqual(plan["brief"], changed)
        self.assertNotEqual(plan["runId"], old_id)
        self.assertEqual(plan["feedback"], curate.empty_feedback())
        self.run_cli("export", self.work, self.feedback_path, self.base / "copy", ok=False)
        self.assertEqual(self.sources(), self.before)

    def test_reviewed_export_pairs_pending_and_unreviewed(self):
        self.prepare().review()
        self.feedback(reviewed=[self.ids["trip/variant.JPG"]], omit=[self.ids["trip/rawonly.RAF"]])
        dest = self.base / "highlights"
        result = self.run_cli("export", self.work, self.feedback_path, dest)
        self.assertIn("PROVISIONAL", result.stdout)
        files = self.output_files(dest)
        self.assertEqual(files, {"trip/strong.jpg", "trip/strong.RAF", "trip/other.png",
                                 "trip/broken.jpg", "other/scene.jpg"})
        for name in files:
            self.assertEqual((dest / name).read_bytes(), (self.source / name).read_bytes())
        receipt = json.loads((self.work / "export-receipt.json").read_text())
        self.assertTrue(receipt["provisional"])
        self.assertEqual(receipt["unreviewed_candidate_ids"], [self.ids["trip/other.png"]])
        self.assertEqual(self.before, self.sources())

    def test_explicit_accept_and_rescue(self):
        self.prepare().review()
        self.feedback(keep=[self.ids["trip/variant.JPG"]])
        dest = self.base / "highlights"
        result = self.run_cli("export", self.work, self.feedback_path, dest, "--accept-unreviewed")
        self.assertNotIn("PROVISIONAL", result.stdout)
        self.assertIn("trip/variant.JPG", self.output_files(dest))
        self.assertNotIn("trip/other.png", self.output_files(dest))
        self.assertIn("trip/rawonly.RAF", self.output_files(dest))
        self.assertEqual(self.before, self.sources())

    def test_reject_stale_feedback_and_target_collisions(self):
        self.prepare().review()
        self.feedback(run_id="stale")
        dest = self.base / "highlights"
        self.run_cli("export", self.work, self.feedback_path, dest, ok=False)
        self.assertFalse(dest.exists())
        self.feedback(reviewed=["invented"])
        self.run_cli("export", self.work, self.feedback_path, dest, ok=False)
        self.feedback()
        self.run_cli("export", self.work, self.feedback_path, self.source / "inside", ok=False)
        self.assertFalse((self.source / "inside").exists())
        dest.mkdir()
        (dest / "sentinel").write_text("keep me")
        self.run_cli("export", self.work, self.feedback_path, dest, ok=False)
        self.assertEqual((dest / "sentinel").read_text(), "keep me")
        self.assertEqual(self.before, self.sources())

    def test_review_output_aliases_do_not_change_source(self):
        self.prepare()
        source = self.album / "strong.jpg"
        (self.work / "index.html").symlink_to(source)
        os.link(source, self.work / "data.js")
        self.review()
        self.assertFalse((self.work / "index.html").is_symlink())
        self.assertNotEqual((self.work / "data.js").stat().st_ino, source.stat().st_ino)
        self.assertEqual(self.before, self.sources())

    def test_omit_suggested_keep_pair_and_receipt_alias(self):
        self.prepare().review()
        self.feedback(omit=[self.ids["trip/strong.jpg"]])
        source = self.album / "other.png"
        (self.work / "export-receipt.json").symlink_to(source)
        dest = self.base / "highlights"
        self.run_cli("export", self.work, self.feedback_path, dest)
        self.assertFalse((self.work / "export-receipt.json").is_symlink())
        self.assertNotIn("trip/strong.jpg", self.output_files(dest))
        self.assertNotIn("trip/strong.RAF", self.output_files(dest))
        self.assertEqual(self.before, self.sources())
        receipt = json.loads((self.work / "export-receipt.json").read_text())
        self.assertEqual(receipt["omitted_ids"], [self.ids["trip/strong.jpg"]])

    def test_verdicts_do_not_alias_another_collection(self):
        self.prepare()
        other_source = self.base / "new-trip"
        shutil.copytree(self.source, other_source, symlinks=True)
        other_work = self.base / "other-work"
        self.run_cli("prepare", other_source, other_work)
        other_inv = json.loads((other_work / "inventory.json").read_text())
        (other_work / "selection-brief.json").write_text(json.dumps(BRIEF))
        self.assertFalse({i["id"] for i in self.inv["items"]} &
                         {i["id"] for i in other_inv["items"]})
        self.run_cli("review", other_work, self.verdict_file, ok=False)
        self.assertFalse((other_work / "index.html").exists())

    def test_nested_exif_original_precedes_modified_time(self):
        from datetime import datetime, timezone
        source = self.album / "nested.jpg"
        image = Image.new("RGB", (90, 100), (8, 10, 12))
        exif = image.getexif()
        exif[306] = "2026:03:03 13:00:00"
        exif[34665] = {36867: "2026:02:01 11:00:00"}
        image.save(source, exif=exif)
        self.run_cli("prepare", self.source, self.work)
        inv = json.loads((self.work / "inventory.json").read_text())
        item = next(i for i in inv["items"] if i["name"] == "trip/nested.jpg")
        expected = int(datetime(2026, 2, 1, 11, tzinfo=timezone.utc).timestamp()) * 10**9
        self.assertEqual(item["timestamp_ns"], expected)

    def test_new_photo_invalidates_prepared_snapshot(self):
        self.prepare().review()
        self.feedback()
        self.image("trip/new.jpg", (1, 2, 3))
        dest = self.base / "highlights"
        result = self.run_cli("export", self.work, self.feedback_path, dest, ok=False)
        self.assertIn("uninventoried", result.stderr)
        self.assertFalse(dest.exists())
        self.assertIn("uninventoried",
                      self.run_cli("review", self.work, self.verdict_file, ok=False).stderr)

    def test_reject_source_changes(self):
        self.prepare().review()
        self.feedback()
        (self.album / "strong.RAF").write_bytes(b"changed")
        dest = self.base / "highlights"
        result = self.run_cli("export", self.work, self.feedback_path, dest, ok=False)
        self.assertIn("Source changed", result.stderr)
        self.assertFalse(dest.exists())

    def test_reject_package_and_artifacts_inside_skill(self):
        repo = CLI.parent.parent
        unsafe = repo / ("test-no-write-" + self.base.name)
        self.assertFalse(unsafe.exists())
        self.run_cli("prepare", self.source, unsafe, ok=False)
        self.assertFalse(unsafe.exists())
        package = self.base / "Photos.bundle"
        package.mkdir()
        Image.new("RGB", (8, 8)).save(package / "picture.jpg")
        self.run_cli("prepare", package, self.base / "package-work", ok=False)
        self.prepare().review()
        self.feedback()
        self.run_cli("export", self.work, self.feedback_path, unsafe, ok=False)
        self.assertFalse(unsafe.exists())

    def test_reject_nested_and_existing_workdir(self):
        self.run_cli("prepare", self.source, self.source / "generated", ok=False)
        self.assertFalse((self.source / "generated").exists())
        self.work.mkdir()
        self.run_cli("prepare", self.source, self.work, ok=False)

    def trash_payload(self, reviewed=(), keep=(), omit=(), ids=(), run_id=None):
        return {"runId": run_id or self.plan["runId"], "reviewed": list(reviewed),
                "keep": list(keep), "omit": list(omit), "ids": list(ids)}

    def fake_trash(self, path):
        target = self.base / "fake-trash"
        target.mkdir(exist_ok=True)
        Path(path).rename(target / Path(path).name)

    def test_trash_reject_unreviewed_rescued_invented_and_stale(self):
        self.prepare().review()
        variant = self.ids["trip/variant.JPG"]
        keep = self.ids["trip/strong.jpg"]
        for payload in [
            self.trash_payload(ids=[variant]),
            self.trash_payload(reviewed=[variant], keep=[variant], ids=[variant]),
            self.trash_payload(reviewed=[keep], ids=[keep]),
            self.trash_payload(ids=["invented"]),
            self.trash_payload(reviewed=[variant], ids=[variant, variant]),
            self.trash_payload(reviewed=[variant], ids=[variant], run_id="stale")
        ]:
            with self.assertRaises(ValueError):
                curate.trash_items(self.work, curate.load_plan(self.work), payload, self.fake_trash)
        self.assertEqual(self.sources(), self.before)
        self.assertFalse((self.base / "fake-trash").exists())

    def test_trash_prunes_active_items_and_references_and_repeated_requests(self):
        self.prepare().review()
        variant = self.ids["trip/variant.JPG"]
        keep = self.ids["trip/strong.jpg"]
        other = self.ids["trip/other.png"]
        payload = self.trash_payload(reviewed=[variant], keep=[variant], omit=[keep], ids=[keep])
        plan, result = curate.trash_items(self.work, curate.load_plan(self.work), payload, self.fake_trash)
        self.assertEqual(result["trashedItems"], 1)
        self.assertEqual(result["trashedFiles"], 2)
        self.assertEqual(result["trashedBytes"], self.byname["trip/strong.jpg"]["size"])
        self.assertEqual(plan["stats"]["trashedFiles"], 2)
        self.assertEqual(plan["brief"], BRIEF)
        self.assertNotIn(keep, {i["id"] for i in plan["inventory"]["items"]})
        self.assertNotIn(keep, {i for sheet in plan["inventory"]["sheets"] for i in sheet["ids"]})
        self.assertFalse((self.work / self.byname["trip/strong.jpg"]["thumbnail"]).exists())
        historical = next(v for v in plan["verdicts"] if v["id"] == variant)
        self.assertIsNone(historical["reference"])
        self.assertEqual(historical["category"], "similar")
        self.assertIn("Comparison reference no longer available", historical["reason"])
        self.assertEqual(plan["feedback"], {"reviewed": [variant], "keep": [variant], "omit": []})
        self.assertFalse((self.album / "strong.jpg").exists())
        self.assertFalse((self.album / "strong.RAF").exists())
        self.assertTrue((self.album / "variant.JPG").exists())
        self.assertTrue((self.album / "other.png").exists())
        self.assertFalse((self.work / ".trash-confirmed").exists())
        with self.assertRaises(ValueError):
            curate.trash_items(self.work, curate.load_plan(self.work), payload, self.fake_trash)
        # New plan, remaining candidate explicitly reviewed. Totals increment; no repeat.
        next_payload = self.trash_payload(reviewed=[variant, other], keep=[variant], ids=[other],
                                          run_id=plan["runId"])
        plan, result = curate.trash_items(self.work, curate.load_plan(self.work), next_payload, self.fake_trash)
        self.assertEqual(result["trashedItems"], 1)
        self.assertEqual(plan["stats"]["trashedItems"], 2)
        self.feedback(reviewed=[variant], keep=[variant], run_id=plan["runId"])
        dest = self.base / "post-trash-highlights"
        self.run_cli("export", self.work, self.feedback_path, dest)
        self.assertEqual(self.output_files(dest),
                         {"trip/variant.JPG", "trip/rawonly.RAF", "trip/broken.jpg", "other/scene.jpg"})

    def test_unreviewed_comparison_becomes_pending_when_reference_omitted(self):
        self.prepare().review()
        variant, anchor = self.ids["trip/variant.JPG"], self.ids["trip/strong.jpg"]
        plan, _ = curate.trash_items(
            self.work, curate.load_plan(self.work),
            self.trash_payload(omit=[anchor], ids=[anchor]), self.fake_trash)
        pending = next(v for v in plan["verdicts"] if v["id"] == variant)
        self.assertEqual(pending["category"], "pending")
        self.assertIsNone(pending["criterion"])
        self.assertIsNone(pending["reference"])
        self.assertIn("Comparison reference no longer available; needs review", pending["reason"])
        self.assertIn("Less engaging gesture", pending["reason"])
        self.assertEqual(plan["feedback"], curate.empty_feedback())
        with self.assertRaises(ValueError):
            curate.trash_items(self.work, plan,
                               self.trash_payload(reviewed=[variant], ids=[variant], run_id=plan["runId"]),
                               self.fake_trash)
        self.feedback(run_id=plan["runId"])
        destination = self.base / "copy"
        self.run_cli("export", self.work, self.feedback_path, destination, "--accept-unreviewed")
        self.assertTrue((destination / "trip/variant.JPG").is_file())

    def test_reviewed_exclusion_remains_resolved_after_reference_removed(self):
        self.prepare().review()
        variant, anchor = self.ids["trip/variant.JPG"], self.ids["trip/strong.jpg"]
        plan, _ = curate.trash_items(
            self.work, curate.load_plan(self.work),
            self.trash_payload(reviewed=[variant], omit=[anchor], ids=[anchor]), self.fake_trash)
        historical = next(v for v in plan["verdicts"] if v["id"] == variant)
        self.assertEqual(historical["category"], "similar")
        self.assertIsNone(historical["reference"])
        self.assertEqual(historical["criterion"], "Stronger representative")
        self.assertIn("Comparison reference no longer available", historical["reason"])
        self.assertEqual(plan["feedback"]["reviewed"], [variant])
        self.assertTrue((self.album / "variant.JPG").is_file())
        _, result = curate.trash_items(self.work, plan,
                                       self.trash_payload(reviewed=[variant], ids=[variant], run_id=plan["runId"]),
                                       self.fake_trash)
        self.assertEqual(result["trashedItems"], 1)

    def test_partial_pair_keeps_remaining_original_pending(self):
        self.prepare().review()
        keep = self.ids["trip/strong.jpg"]
        def partial(path):
            if Path(path).suffix == ".RAF":
                raise OSError("synthetic Trash denial")
            self.fake_trash(path)
        plan, result = curate.trash_items(
            self.work, curate.load_plan(self.work),
            self.trash_payload(omit=[keep], ids=[keep]), partial)
        self.assertEqual(result["trashedItems"], 0)
        self.assertEqual(result["trashedFiles"], 1)
        self.assertEqual(result["trashedBytes"], self.byname["trip/strong.jpg"]["files"][0]["stat"]["size"])
        self.assertTrue(result["failed"])
        remaining = next(i for i in plan["inventory"]["items"] if i["name"] == "trip/strong.RAF")
        self.assertNotEqual(remaining["id"], keep)
        self.assertTrue(remaining["pending_reason"])
        self.assertEqual(next(v for v in plan["verdicts"] if v["id"] == remaining["id"])["category"], "pending")
        self.assertEqual(plan["feedback"]["omit"], [])
        self.assertTrue((self.album / "strong.RAF").exists())
        self.assertFalse((self.album / "strong.jpg").exists())
        self.assertEqual((self.album / "strong.RAF").read_bytes(), b"synthetic RAW pair")
        self.assertEqual(json.loads((self.work / "inventory.json").read_text()), plan["inventory"])

    def test_interrupted_trash_recovery_does_not_count_unknown_move(self):
        self.prepare().review()
        variant = self.ids["trip/variant.JPG"]
        plan = curate.load_plan(self.work)
        plan["inFlight"] = [variant]
        plan["feedback"]["reviewed"] = [variant]
        curate.save_plan(self.work, plan)
        self.fake_trash(self.album / "variant.JPG")
        plan, result = curate.subtract_trashed(self.work, curate.load_plan(self.work), [], set())
        self.assertEqual(result["trashedItems"], 0)
        self.assertEqual(result["trashedFiles"], 0)
        self.assertIn("unconfirmed", result["failed"][0])
        self.assertNotIn(variant, {i["id"] for i in plan["inventory"]["items"]})
        self.assertFalse(plan.get("inFlight"))
        self.assertIn("1 source file", curate.review_warning(plan))
        self.assertEqual(curate.load_plan(self.work)["unconfirmedFiles"], 1)

    def test_trash_rechecks_all_sources_before_first_move(self):
        self.prepare().review()
        variant = self.ids["trip/variant.JPG"]
        keep = self.ids["trip/strong.jpg"]
        (self.album / "strong.RAF").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            curate.trash_items(self.work, curate.load_plan(self.work),
                               self.trash_payload(reviewed=[variant], omit=[keep], ids=[variant, keep]),
                               self.fake_trash)
        self.assertFalse((self.base / "fake-trash").exists())
        self.assertTrue((self.album / "variant.JPG").exists())

    def test_local_service_synthetic_trash_http(self):
        real_trash = os.environ.get("COOK_MY_PHOTOS_TEST_REAL_TRASH") == "1"
        env = os.environ.copy()
        if real_trash:
            try:
                import send2trash
            except ImportError:
                self.skipTest("Send2Trash not installed")
        else:
            # Test the real HTTP interface without modifying the user's OS Trash.
            mock = self.base / "test-module"
            mock.mkdir()
            fake = self.base / "fake-trash"
            fake.mkdir()
            (mock / "send2trash.py").write_text(
                "from pathlib import Path\n"
                f"def send2trash(path): Path(path).rename(Path({str(fake)!r}) / Path(path).name)\n")
            env["PYTHONPATH"] = str(mock) + os.pathsep + env.get("PYTHONPATH", "")
        # Use a unique real synthetic original so nothing in the user's Trash is overwritten.
        unique = "cook-my-photos-synthetic-" + uuid.uuid4().hex + ".jpg"
        self.image("trip/" + unique, (19, 27, 81))
        self.run_cli("prepare", self.source, self.work)
        inv = json.loads((self.work / "inventory.json").read_text())
        item = next(i for i in inv["items"] if i["name"] == "trip/" + unique)
        (self.work / "selection-brief.json").write_text(json.dumps(BRIEF))
        verdicts = [{"id": i["id"], "group": "test", "reason": None,
                     "criterion": "Distinct memory" if i["id"] == item["id"] else None,
                     "category": "choice" if i["id"] == item["id"] else
                     "pending" if i["pending_reason"] else "keep", "reference": None}
                    for i in inv["items"]]
        verdict_file = self.work / "verdicts.json"
        verdict_file.write_text(json.dumps(verdicts))
        self.run_cli("review", self.work, verdict_file)
        process = subprocess.Popen([sys.executable, str(CLI), "serve", str(self.work)],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        def cleanup():
            process.terminate()
            process.communicate(timeout=10)
        self.addCleanup(cleanup)
        line = process.stdout.readline()
        match = re.search(r"http://127\.0\.0\.1:\d+", line)
        self.assertIsNotNone(match, line)
        origin = match.group(0)
        def get_data():
            with urlopen(origin + "/data.js", timeout=10) as r:
                return json.loads(r.read().decode().removeprefix("window.REVIEW_DATA = ").removesuffix(";\n"))
        data = get_data()
        token = data["csrfToken"]
        identifier = item["id"]
        payload = {"runId": data["runId"], "reviewed": [identifier], "keep": [], "omit": [], "ids": [identifier]}
        def post(origin_header, csrf, body=payload, route="/trash"):
            request = Request(origin + route, json.dumps(body).encode(),
                              {"Content-Type": "application/json", "Origin": origin_header,
                               "X-Cook-My-Photos-Token": csrf})
            with urlopen(request, timeout=20) as r:
                return json.loads(r.read())
        for invalid_origin, invalid_token in [("https://example.com", token), (origin, "wrong")]:
            with self.assertRaises(HTTPError) as err:
                post(invalid_origin, invalid_token)
            self.assertEqual(err.exception.code, 403)
        with self.assertRaises(HTTPError) as err:
            urlopen(origin + "/../inventory.json", timeout=5)
        self.assertEqual(err.exception.code, 404)
        with urlopen(origin + "/preview/" + identifier, timeout=10) as r:
            self.assertEqual(r.read(), (self.album / unique).read_bytes())
        self.assertTrue((self.album / unique).exists())
        feedback = {k: v for k, v in payload.items() if k != "ids"}
        with self.assertRaises(HTTPError):
            post(origin, token, {**feedback, "runId": "stale"}, "/feedback")
        with self.assertRaises(HTTPError):
            post(origin, token, {**feedback, "keep": ["invented"]}, "/feedback")
        saved = post(origin, token, feedback, "/feedback")
        self.assertEqual(saved["feedback"]["reviewed"], [identifier])
        self.assertTrue((self.album / unique).exists())
        process.terminate()
        process.communicate(timeout=10)
        process = subprocess.Popen([sys.executable, str(CLI), "serve", str(self.work)],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        line = process.stdout.readline()
        match = re.search(r"http://127\.0\.0\.1:\d+", line)
        self.assertIsNotNone(match, line)
        origin = match.group(0)
        data = get_data()
        token = data["csrfToken"]
        self.assertEqual(data["feedback"]["reviewed"], [identifier])
        self.assertTrue((self.album / unique).exists())
        # A new tab becomes the sole writable reviewer. A stale tab cannot undo
        # a rescue or move the original after that newer decision.
        old_token = token
        latest = get_data()
        token = latest["csrfToken"]
        self.assertNotEqual(token, old_token)
        rescued = {**feedback, "keep": [identifier]}
        post(origin, token, rescued, "/feedback")
        for route, body in [("/feedback", feedback), ("/trash", payload)]:
            with self.assertRaises(HTTPError) as err:
                post(origin, old_token, body, route)
            self.assertEqual(err.exception.code, 403)
        self.assertEqual(curate.load_plan(self.work)["feedback"]["keep"], [identifier])
        self.assertTrue((self.album / unique).exists())
        # A deliberate correction in the latest tab remains allowed.
        post(origin, token, feedback, "/feedback")
        result = post(origin, token)
        self.assertEqual(result["result"], {"trashedItems": 1, "trashedFiles": 1,
                                           "trashedBytes": item["size"], "failed": []})
        self.assertFalse((self.album / unique).exists())
        self.assertEqual(get_data()["runId"], result["data"]["runId"])
        self.assertEqual(get_data()["stats"]["trashedItems"], 1)
        self.assertNotIn(identifier, {i["id"] for a in get_data()["albums"] for i in a["items"]})
        with self.assertRaises(HTTPError):
            urlopen(origin + "/preview/" + identifier, timeout=5)
        with self.assertRaises(HTTPError):
            post(origin, token)
        # Check actual Trash entry when the platform permits directory access.
        trash = Path.home() / ".Trash"
        if not real_trash:
            self.assertEqual((fake / unique).stat().st_size, item["size"])
        elif sys.platform == "darwin" and os.access(trash, os.R_OK):
            try:
                paths = list(trash.glob(unique))
            except PermissionError:
                paths = None
            if paths is not None:
                self.assertEqual(len(paths), 1)
                self.assertEqual(paths[0].stat().st_size, item["size"])



if __name__ == "__main__":
    unittest.main()
