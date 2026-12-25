#!/usr/bin/env python3
"""Prepare a photo inventory, review highlights, and optionally move approved originals to Trash."""
import argparse
import hashlib
import json
import mimetypes
import secrets
import os
import shutil
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path, PurePosixPath

from PIL import Image, ImageDraw, ImageOps
try:
    import pillow_heif
except ImportError:
    pass
else:
    pillow_heif.register_heif_opener()

RAW = {".raf", ".cr2", ".cr3", ".nef", ".nrw", ".arw", ".sr2", ".dng",
       ".orf", ".rw2", ".pef", ".3fr", ".iiq", ".rwl", ".raw", ".srw",
       ".x3f", ".erf", ".kdc", ".mos", ".mef"}
JPEG = {".jpg", ".jpeg", ".jpe"}
PHOTO = JPEG | RAW | {".png", ".heic", ".heif", ".tif", ".tiff", ".webp",
                       ".bmp", ".avif", ".gif", ".jxl", ".jp2", ".psd"}
CANDIDATES = {"choice", "similar", "quality"}
CATEGORIES = CANDIDATES | {"keep", "pending"}
SKILL_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = SKILL_ROOT / "assets" / "review.html"
PACKAGES = {".photoslibrary", ".aplibrary", ".app", ".bundle", ".photolibrary"}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_text(path, content):
    # Replace generated artifacts rather than truncating a possible alias to a source.
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                         dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(content)
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def write_json(path, value):
    write_text(path, json.dumps(value, indent=2, ensure_ascii=True) + "\n")


def within(path, base):
    return path == base or base in path.parents


def disjoint(a, b):
    # samefile also catches case-insensitive aliases on APFS/NTFS.
    def actual_within(path, base):
        return base.exists() and any(
            ancestor.exists() and ancestor.samefile(base)
            for ancestor in (path, *path.parents))
    if (within(a, b) or within(b, a) or actual_within(a, b)
            or actual_within(b, a)):
        raise ValueError(f"Directories must be disjoint: {a} and {b}")


def safe_relative(value):
    if not isinstance(value, str) or "\\" in value:
        raise ValueError(f"Not a portable relative path: {value!r}")
    p = PurePosixPath(value)
    if p.is_absolute() or not p.parts or ".." in p.parts or str(p) != value:
        raise ValueError(f"Invalid relative path: {value!r}")
    return p


def snapshot(path):
    st = path.stat()
    return {"size": st.st_size, "mtime_ns": st.st_mtime_ns,
            "device": st.st_dev, "inode": st.st_ino}


def checked_source(root, record):
    p = root.joinpath(*safe_relative(record["path"]).parts)
    if not within(p, root) or p.resolve(strict=True) != p or p.is_symlink() or not p.is_file():
        raise ValueError(f"Source is no longer an ordinary file: {record['path']}")
    if snapshot(p) != record["stat"]:
        raise ValueError(f"Source changed after prepare: {record['path']}")
    return p


def discover(root):
    """Ordinary folders only; no symlink or application-package traversal."""
    photos = []
    skipped = []
    def walk_error(error):
        raise error
    for folder, dirs, files in os.walk(root, followlinks=False, onerror=walk_error):
        base = Path(folder)
        dirs.sort()
        for name in dirs[:]:
            p = base / name
            if (p.is_symlink() or name.startswith(".") or "\\" in name
                    or p.suffix.lower() in PACKAGES):
                skipped.append({"path": p.relative_to(root).as_posix(),
                                "reason": "directory not traversed (hidden, package, symlink or non-portable path)"})
                dirs.remove(name)
        for name in sorted(files):
            p = base / name
            relative = p.relative_to(root).as_posix()
            if "\\" in name:
                skipped.append({"path": relative, "reason": "non-portable filename contains backslash"})
            elif name.startswith(".") or p.is_symlink() or not p.is_file():
                skipped.append({"path": relative, "reason": "not an ordinary visible file"})
            elif p.suffix.lower() not in PHOTO:
                skipped.append({"path": relative, "reason": "not a recognized still-photo format"})
            else:
                photos.append({"path": relative, "stat": snapshot(p)})
    return photos, skipped


def item_id(root, records):
    return "P" + digest({"source": str(root),
                         "files": sorted(records, key=lambda r: r["path"])})[:12]


def pair_items(root, records):
    """Pair only exact same-directory/stem one-to-one RAW and JPEG."""
    families = defaultdict(list)
    for rec in records:
        p = PurePosixPath(rec["path"])
        key = (p.parent.as_posix(), p.stem)
        families[key].append(rec)
    items = []
    for (album, stem), recs in sorted(families.items()):
        raw = [r for r in recs if PurePosixPath(r["path"]).suffix.lower() in RAW]
        jpg = [r for r in recs if PurePosixPath(r["path"]).suffix.lower() in JPEG]
        if len(raw) == len(jpg) == 1:
            units = [(jpg + raw, None)]
            paired = {r["path"] for r in jpg + raw}
            units += [([r], None) for r in recs if r["path"] not in paired]
        else:
            ambiguous = bool(raw and jpg)
            units = [([r], "ambiguous RAW/JPEG pairing" if ambiguous
                      and r in raw + jpg else None) for r in recs]
        for members, note in units:
            lead = members[0]
            identifier = item_id(root, members)
            items.append({"id": identifier, "album": album, "name": lead["path"],
                          "files": members, "size": sum(r["stat"]["size"] for r in members),
                          "thumbnail": None, "preview": None, "pending_reason": note})
    if len({i["id"] for i in items}) != len(items):
        raise ValueError("Unexpected item ID collision")
    return items


def create_preview(root, work, item):
    record = item["files"][0]
    path = checked_source(root, record)
    item["timestamp_ns"] = record["stat"]["mtime_ns"]
    item["time_basis"] = "mtime"
    if path.suffix.lower() in RAW:
        item["pending_reason"] = item["pending_reason"] or "RAW-only: no decoded preview"
        return item
    try:
        with Image.open(path) as image:
            if getattr(image, "n_frames", 1) > 1:
                item["pending_reason"] = item["pending_reason"] or "multi-frame image"
            exif = image.getexif()
            raw_time = exif.get(36867)
            if not raw_time and 34665 in exif:
                raw_time = exif.get_ifd(34665).get(36867)
            raw_time = raw_time or exif.get(306)
            if isinstance(raw_time, str):
                try:
                    # EXIF camera time often lacks timezone: preserve the wall clock.
                    dt = datetime.strptime(raw_time[:19], "%Y:%m:%d %H:%M:%S")
                    item["timestamp_ns"] = int(dt.replace(tzinfo=timezone.utc).timestamp()) * 10**9
                    item["time_basis"] = "EXIF camera wall time"
                except ValueError:
                    pass
            image.draft("RGB", (720, 720))
            im = ImageOps.exif_transpose(image).convert("RGB")
            im.thumbnail((720, 720), Image.Resampling.LANCZOS)
            name = f"thumbs/{item['id']}.jpg"
            im.save(work / name, quality=86, optimize=True)
            item["thumbnail"] = name
            if path.suffix.lower() in JPEG | {".png", ".webp", ".bmp", ".gif", ".avif"}:
                item["preview"] = path.as_uri()
    except (OSError, ValueError, TypeError, SyntaxError, Image.DecompressionBombError) as exc:
        item["pending_reason"] = item["pending_reason"] or f"cannot decode preview: {type(exc).__name__}"
    checked_source(root, record)
    return item


def sheet_layout(items):
    by_album = defaultdict(list)
    for item in items:
        by_album[item["album"]].append(item)
    return [{"album": album, "path": f"sheets/{digest(album)[:10]}/{start//24+1:04}.jpg",
             "ids": [i["id"] for i in members[start:start+24]]}
            for album, members in sorted(by_album.items())
            for start in range(0, len(members), 24)]


def draw_sheets(work, items, albums=None):
    by_id = {i["id"]: i for i in items}
    layout = sheet_layout(items)
    for sheet in layout:
        if albums is not None and sheet["album"] not in albums:
            continue
        chunk = [by_id[identifier] for identifier in sheet["ids"]]
        cols, tw, th = 4, 260, 216
        rows = (len(chunk) + cols - 1) // cols
        canvas = Image.new("RGB", (cols * tw, rows * th), "#202124")
        draw = ImageDraw.Draw(canvas)
        for k, item in enumerate(chunk):
            x, y = k % cols * tw, k // cols * th
            if item["thumbnail"]:
                with Image.open(work / item["thumbnail"]) as thumbnail:
                    thumbnail.thumbnail((tw - 8, th - 30))
                    canvas.paste(thumbnail, (x + (tw-thumbnail.width)//2,
                                             y + (th-30-thumbnail.height)//2))
            else:
                draw.text((x + 40, y + 80), "Preview unavailable", fill="white")
            draw.text((x + 8, y + th - 24), item["id"] +
                      ("  [pending]" if item["pending_reason"] else ""), fill="white")
        path = work / sheet["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(path, quality=88)
    return layout


def prepare(source, work, jobs):
    source = source.resolve(strict=True)
    work = work.resolve()
    if not source.is_dir() or any(p.suffix.lower() in PACKAGES for p in (source, *source.parents)):
        raise ValueError("Source must be an ordinary folder of photos, not an application/library package")
    disjoint(source, work)
    disjoint(SKILL_ROOT, work)
    if work.exists():
        raise ValueError("Prepare requires a new work directory")
    records, skipped = discover(source)
    if not records:
        raise ValueError("No recognized photo files in source")
    items = pair_items(source, records)
    work.mkdir(parents=True, exist_ok=False)
    (work / "thumbs").mkdir()
    try:
        with ThreadPoolExecutor(max_workers=jobs) as executor:
            items = list(executor.map(lambda i: create_preview(source, work, i), items))
        items.sort(key=lambda i: (i["album"], i["timestamp_ns"], i["name"]))
        inventory = {"version": 1, "source": str(source), "items": items,
                     "sheets": draw_sheets(work, items), "skipped": skipped}
        write_json(work / "inventory.json", inventory)
        pending = sum(bool(i["pending_reason"]) for i in items)
        print(f"Prepared {len(items)} photo items / {len(records)} original files; "
              f"{pending} require pending status, {len(skipped)} skipped entries. "
              f"Read {work / 'inventory.json'}.")
    except BaseException:
        # Work was created exclusively by this invocation; source was read-only.
        shutil.rmtree(work)
        raise


def load_inventory(work, inv=None, allow_empty=False):
    work = work.resolve(strict=True)
    if inv is None:
        inv = read_json(work / "inventory.json")
    if not isinstance(inv, dict) or inv.get("version") != 1:
        raise ValueError("Unsupported inventory")
    root = Path(inv["source"])
    if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError("Source root changed after prepare")
    disjoint(root, work)
    disjoint(SKILL_ROOT, work)
    by_id = {}
    files = set()
    for item in inv["items"]:
        identifier = item["id"]
        if identifier in by_id:
            raise ValueError("Duplicate inventory ID")
        if not item["files"]:
            raise ValueError("An inventory item has no files")
        for rec in item["files"]:
            if rec["path"] in files:
                raise ValueError("Duplicate inventory path")
            checked_source(root, rec)
            files.add(rec["path"])
        if any(PurePosixPath(r["path"]).parent.as_posix() != item["album"]
               for r in item["files"]):
            raise ValueError("Inventory member is outside its album")
        if len(item["files"]) > 1 and len(pair_items(root, item["files"])) != 1:
            raise ValueError("Invalid paired inventory members")
        if identifier != item_id(root, item["files"]):
            raise ValueError("Invalid inventory ID")
        by_id[identifier] = item
    if not by_id and not allow_empty:
        raise ValueError("Empty inventory")
    current, _ = discover(root)
    added = {r["path"] for r in current} - files
    if added:
        raise ValueError(f"Source has {len(added)} uninventoried photo file(s); "
                         "run prepare again with a new workspace")
    return root, inv, by_id


def validate_brief(brief):
    if not isinstance(brief, dict) or set(brief) != {"purpose", "criteria", "strictness", "tradeoffs"}:
        raise ValueError("Selection brief must have purpose, criteria, strictness, tradeoffs")
    def nonempty(value):
        return isinstance(value, str) and bool(value.strip())
    criteria = brief["criteria"]
    if (not all(nonempty(brief[k]) for k in ("purpose", "strictness", "tradeoffs"))
            or not isinstance(criteria, dict) or not criteria
            or any(not nonempty(name) or name != name.strip() or not nonempty(rule)
                   for name, rule in criteria.items())):
        raise ValueError("Selection brief requires named, nonempty criteria and collection policy")
    return brief


def validate_verdicts(by_id, verdicts, brief, *, require_similarity_reference=True):
    if not isinstance(verdicts, list):
        raise ValueError("Verdicts must be a JSON array")
    clean = {}
    for entry in verdicts:
        if not isinstance(entry, dict) or set(entry) != {"id", "group", "category", "criterion", "reason", "reference"}:
            raise ValueError("Each verdict must have id, group, category, criterion, reason, reference")
        identifier = entry["id"]
        if not isinstance(identifier, str) or identifier not in by_id:
            raise ValueError(f"Unknown verdict ID: {identifier!r}")
        if identifier in clean:
            raise ValueError(f"Duplicate verdict: {identifier}")
        group, cat, criterion, reason, ref = (entry[k] for k in ("group", "category", "criterion", "reason", "reference"))
        if (not isinstance(group, str) or not group.strip()
                or not isinstance(cat, str) or cat not in CATEGORIES
                or (reason is not None and (not isinstance(reason, str) or not reason.strip()))
                or (ref is not None and not isinstance(ref, str))):
            raise ValueError(f"Invalid verdict fields: {identifier}")
        if cat in CANDIDATES:
            if not isinstance(criterion, str) or criterion not in brief["criteria"]:
                raise ValueError(f"Candidate must name a confirmed selection criterion: {identifier}")
            if cat == "similar" and ref is None and require_similarity_reference:
                raise ValueError(f"Similar verdict requires a genuine keep reference: {identifier}")
            if (cat in {"similar", "quality"} or ref is not None) and reason is None:
                raise ValueError(f"Visual flaw or comparison requires a specific reason: {identifier}")
        elif criterion is not None:
            raise ValueError(f"Keep/pending verdict requires null exclusion criterion: {identifier}")
        if cat == "pending" and not (reason or by_id[identifier]["pending_reason"]):
            raise ValueError(f"Pending verdict requires an explanation: {identifier}")
        if by_id[identifier]["pending_reason"] and cat != "pending":
            raise ValueError(f"Unavailable/ambiguous photo must be pending: {identifier}")
        if ref is not None and (cat not in CANDIDATES or ref == identifier):
            raise ValueError(f"Only a candidate may reference a different keep item: {identifier}")
        clean[identifier] = {**entry, "group": group.strip(), "reason": reason.strip() if reason else None}
    missing = set(by_id) - set(clean)
    if missing:
        raise ValueError(f"Missing {len(missing)} verdict(s): {', '.join(sorted(missing)[:5])}")
    for identifier, entry in clean.items():
        ref = entry["reference"]
        if ref is not None and (ref not in clean or clean[ref]["category"] != "keep"
                                or by_id[ref]["album"] != by_id[identifier]["album"]
                                or clean[ref]["group"] != entry["group"]):
            raise ValueError(f"Reference must identify a keep photo in the same album and comparison group: {identifier}")
    return clean


def plan_hash(inv, verdicts, brief):
    return digest({"inventory": inv, "brief": brief, "verdicts": sorted(verdicts, key=lambda v: v["id"])})


def review_data(work, root, inv, by_id, verdicts, brief, run_id, token=None):
    albums = defaultdict(list)
    for identifier, item in by_id.items():
        v = verdicts[identifier]
        thumb = item["thumbnail"]
        if thumb is not None and (thumb != f"thumbs/{identifier}.jpg"
                                  or not (work / thumb).is_file()
                                  or (work / thumb).resolve() != (work.resolve() / thumb)):
            raise ValueError(f"Invalid or missing generated thumbnail: {identifier}")
        original = checked_source(root, item["files"][0])
        if item["preview"] not in (None, original.as_uri()):
            raise ValueError(f"Invalid preview path: {identifier}")
        preview = f"preview/{identifier}" if token and item["preview"] else item["preview"]
        albums[item["album"]].append({"id": identifier,
                                      "name": Path(item["name"]).name,
                                      "category": v["category"], "group": v["group"],
                                      "criterion": v["criterion"], "reason": v["reason"], "reference": v["reference"],
                                      "thumb": thumb, "preview": preview,
                                      "size": item["size"], "pending_reason": item["pending_reason"],
                                      "files": [r["path"] for r in item["files"]]})
    return {"runId": run_id, "brief": brief, "albums": [
        {"id": digest(a)[:12], "name": root.name if a == "." else a, "items": members}
        for a, members in sorted(albums.items())]}


def data_script(data):
    return "window.REVIEW_DATA = " + json.dumps(data, ensure_ascii=True).replace("<", "\\u003c") + ";\n"


def empty_stats():
    return {"trashedItems": 0, "trashedFiles": 0, "trashedBytes": 0}


def empty_feedback():
    return {"reviewed": [], "keep": [], "omit": []}


def save_plan(work, plan):
    # Compact canonical state: feedback saves occur frequently for large collections.
    write_text(work / "review-plan.json", json.dumps(plan, ensure_ascii=True, separators=(",", ":")))


def load_plan(work):
    plan = read_json(work / "review-plan.json")
    brief = validate_brief(plan.get("brief"))
    if plan["runId"] != plan_hash(plan["inventory"], plan["verdicts"], brief):
        raise ValueError("Review plan does not match its inventory, verdicts and selection brief")
    return plan


def validated_plan(work, plan):
    if plan.get("inFlight"):
        raise ValueError("An approved Trash action was interrupted; reopen the local reviewer")
    root, inv, by_id = load_inventory(work, plan["inventory"], allow_empty=True)
    verdicts = validate_verdicts(by_id, plan["verdicts"], plan["brief"], require_similarity_reference=False)
    return root, inv, by_id, verdicts


def review_warning(plan):
    count = plan.get("unconfirmedFiles", 0)
    return (f"{count} source file(s) missing after an approved Trash attempt; move unconfirmed. "
            "Check OS Trash." if count else None)


def refresh_mirrors(work, plan, rebuild=False):
    work = work.resolve(strict=True)
    root, inv, by_id, verdicts = validated_plan(work, plan)
    # Only our known generated directories are managed; never follow directory symlinks.
    if rebuild:
        thumbs = work / "thumbs"
        if thumbs.resolve() != thumbs or not thumbs.is_dir():
            raise ValueError("Generated thumbnails directory changed")
        active = {i["thumbnail"] for i in by_id.values() if i["thumbnail"]}
        for path in thumbs.glob("P*.jpg"):
            if path.relative_to(work).as_posix() not in active:
                path.unlink()
        sheets = work / "sheets"
        if sheets.resolve() != sheets:
            raise ValueError("Generated contact sheet directory changed")
        previous = read_json(work / "inventory.json") if (work / "inventory.json").is_file() else {}
        before, after = defaultdict(list), defaultdict(list)
        for sheet in previous.get("sheets", []):
            before[sheet["album"]].append(sheet)
        for sheet in inv["sheets"]:
            after[sheet["album"]].append(sheet)
        changed = {a for a in set(before) | set(after) if before[a] != after[a]}
        for album in changed:
            folder = sheets / digest(album)[:10]
            if folder.resolve() != folder:
                raise ValueError("Generated contact sheet folder changed")
            if folder.exists():
                shutil.rmtree(folder)
        draw_sheets(work, inv["items"], changed)
    data = review_data(work, root, inv, by_id, verdicts, plan["brief"], plan["runId"])
    data.update(stats=plan["stats"], feedback=plan["feedback"], warning=review_warning(plan))
    write_json(work / "inventory.json", inv)
    write_text(work / "index.html", TEMPLATE.read_text(encoding="utf-8"))
    write_text(work / "data.js", data_script(data))


def review(work, verdict_path):
    work = work.resolve(strict=True)
    old = load_plan(work) if (work / "review-plan.json").exists() else None
    if old:
        root, inv, by_id, _ = validated_plan(work, old)
    else:
        root, inv, by_id = load_inventory(work)
    brief = validate_brief(read_json(work / "selection-brief.json"))
    verdicts = validate_verdicts(by_id, read_json(verdict_path), brief)
    canonical = sorted(verdicts.values(), key=lambda v: v["id"])
    run_id = plan_hash(inv, canonical, brief)
    # Validate previews before changing the canonical plan.
    review_data(work, root, inv, by_id, verdicts, brief, run_id)
    plan = {"runId": run_id, "inventory": inv, "brief": brief, "verdicts": canonical,
            "stats": old["stats"] if old else empty_stats(),
            "unconfirmedFiles": old.get("unconfirmedFiles", 0) if old else 0,
            "feedback": old["feedback"] if old and run_id == old["runId"] else empty_feedback()}
    save_plan(work, plan)
    refresh_mirrors(work, plan)
    print(f"Reviewed plan for {len(by_id)} items; run serve {work} to open the local reviewer.")


def feedback_ids(feedback, key, valid):
    values = feedback.get(key)
    if (not isinstance(values, list) or any(not isinstance(v, str) for v in values)
            or len(values) != len(set(values)) or not set(values) <= valid):
        raise ValueError(f"Invalid, duplicate or out-of-scope feedback IDs: {key}")
    return set(values)


def decision_sets(by_id, verdicts, feedback):
    candidates = {i for i, v in verdicts.items() if v["category"] in CANDIDATES}
    selected_default = set(by_id) - candidates
    reviewed = feedback_ids(feedback, "reviewed", set(by_id))
    keep = feedback_ids(feedback, "keep", candidates)
    omit = feedback_ids(feedback, "omit", selected_default)
    unreviewed = candidates - reviewed - keep
    rejected = (candidates & reviewed) - keep
    return reviewed, keep, omit, unreviewed, rejected


def export(work, feedback_path, dest, accept_unreviewed):
    work = work.resolve(strict=True)
    plan = load_plan(work)
    root, inv, by_id, verdicts = validated_plan(work, plan)
    run_id = plan["runId"]
    feedback = read_json(feedback_path)
    if not isinstance(feedback, dict) or feedback.get("runId") != run_id:
        raise ValueError("Feedback does not match the current inventory, verdicts and selection brief")
    reviewed, keep, omit, unreviewed, rejected = decision_sets(by_id, verdicts, feedback)
    if accept_unreviewed:
        rejected |= unreviewed
    retained = set(by_id) - rejected - omit
    if dest.is_symlink():
        raise ValueError("Export destination must not be a symlink")
    target = dest.resolve()
    disjoint(root, target)
    disjoint(work.resolve(), target)
    disjoint(SKILL_ROOT, target)
    if target.exists():
        raise ValueError("Export requires a new destination")
    selected = [r for i, item in by_id.items() if i in retained for r in item["files"]]
    # Prepare all target paths and check sources before performing any copies.
    for rec in selected:
        checked_source(root, rec)
        safe_relative(rec["path"])
    target.mkdir(parents=True, exist_ok=False)
    try:
        for rec in selected:
            path = checked_source(root, rec)
            output = target.joinpath(*safe_relative(rec["path"]).parts)
            output.parent.mkdir(parents=True, exist_ok=True)
            with path.open("rb") as f, output.open("xb") as g:
                shutil.copyfileobj(f, g)
            shutil.copystat(path, output)
            checked_source(root, rec)
            if output.stat().st_size != rec["stat"]["size"]:
                raise ValueError(f"Copy size mismatch: {rec['path']}")
    except BaseException:
        shutil.rmtree(target)
        raise
    receipt = {"runId": run_id, "destination": str(target),
               "retained_ids": sorted(retained), "excluded_ids": sorted(rejected | omit),
               "reviewed_ids": sorted(reviewed), "rescued_ids": sorted(keep),
               "omitted_ids": sorted(omit),
               "unreviewed_candidate_ids": sorted(unreviewed),
               "accepted_unreviewed": accept_unreviewed,
               "provisional": bool(unreviewed and not accept_unreviewed),
               "original_file_count": len(selected),
               "copied_bytes": sum(r["stat"]["size"] for r in selected)}
    write_json(work / "export-receipt.json", receipt)
    print(f"Copied {len(retained)} items / {len(selected)} original files to {target}. "
          f"Excluded {len(rejected | omit)} items from the copy; source unchanged.")
    if receipt["provisional"]:
        print(f"PROVISIONAL: kept {len(unreviewed)} unreviewed candidates.")
    print(f"Receipt: {work / 'export-receipt.json'}")


@contextmanager
def review_lock(work):
    inv = (load_plan(work)["inventory"] if (work / "review-plan.json").exists()
           else read_json(work / "inventory.json"))
    disjoint(Path(inv["source"]).resolve(strict=True), work)
    disjoint(SKILL_ROOT, work)
    path = work / ".review.lock"
    if path.is_symlink():
        raise ValueError("Invalid review lock")
    with path.open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("This review workspace is already open") from exc
        yield


def subtract_trashed(work, plan, failed, verified):
    """Reconcile the approved in-flight batch against the current source paths."""
    inv = plan["inventory"]
    root = Path(inv["source"])
    approved = set(plan["inFlight"])
    items, verdicts, removed_ids = [], [], set()
    old_verdicts = {v["id"]: v for v in plan["verdicts"]}
    delta = empty_stats()
    unconfirmed = plan.get("unconfirmedFiles", 0)
    for item in inv["items"]:
        identifier = item["id"]
        v = old_verdicts[identifier]
        if identifier not in approved:
            items.append(item)
            verdicts.append(v)
            continue
        remaining = []
        confirmed = 0
        for rec in item["files"]:
            path = root.joinpath(*safe_relative(rec["path"]).parts)
            if os.path.lexists(path):
                checked_source(root, rec)
                remaining.append(rec)
            elif rec["path"] in verified:
                confirmed += 1
                delta["trashedFiles"] += 1
                delta["trashedBytes"] += rec["stat"]["size"]
            else:
                unconfirmed += 1
                failed.append(f"{rec['path']}: source missing; Trash move unconfirmed")
        if len(remaining) == len(item["files"]):
            items.append(item)
            verdicts.append(v)
            continue
        removed_ids.add(identifier)
        if not remaining:
            if confirmed == len(item["files"]):
                delta["trashedItems"] += 1
            continue
        # A failed pair stays active and cannot inherit the approval for the old pair.
        note = "Incomplete Trash move: remaining original needs review"
        failed.append(f"{item['name']}: {note}")
        new_id = item_id(root, remaining)
        items.append({**item, "id": new_id, "name": remaining[0]["path"], "files": remaining,
                      "size": sum(r["stat"]["size"] for r in remaining),
                      "thumbnail": None, "preview": None, "pending_reason": note})
        verdicts.append({"id": new_id, "group": v["group"], "category": "pending",
                         "criterion": None, "reason": None, "reference": None})
    # A comparison cannot remain an unresolved exclusion recommendation without
    # its anchor. Preserve reviewed decisions and explicit rescues; otherwise
    # keep the dependent photo pending until the user makes a fresh choice.
    resolved = set(plan["feedback"]["reviewed"]) | set(plan["feedback"]["keep"])
    for v in verdicts:
        if v["reference"] not in removed_ids:
            continue
        v["reference"] = None
        earlier = v["reason"]
        if v["id"] in resolved:
            v["reason"] = f"Comparison reference no longer available. Earlier observation: {earlier}"
        else:
            v["reason"] = (f"Comparison reference no longer available; needs review. "
                           f"Earlier observation: {earlier}")
            v["category"] = "pending"
            v["criterion"] = None
    verdicts.sort(key=lambda v: v["id"])
    inv = {**inv, "items": items, "sheets": sheet_layout(items)}
    plan = {"inventory": inv, "brief": plan["brief"], "verdicts": verdicts,
            "runId": plan_hash(inv, verdicts, plan["brief"]),
            "stats": {k: plan["stats"][k] + delta[k] for k in delta},
            "unconfirmedFiles": unconfirmed,
            "feedback": {k: sorted(set(values) - removed_ids)
                         for k, values in plan["feedback"].items()}}
    # Canonical plan is authoritative even if refreshing disposable caches is interrupted.
    save_plan(work, plan)
    (work / ".trash-confirmed").unlink(missing_ok=True)
    refresh_mirrors(work, plan, rebuild=bool(removed_ids))
    return plan, {**delta, "failed": failed}


def trash_items(work, plan, payload, move):
    root, inv, by_id, verdicts = validated_plan(work, plan)
    if (not isinstance(payload, dict) or set(payload) != {"runId", "reviewed", "keep", "omit", "ids"}
            or payload["runId"] != plan["runId"]):
        raise ValueError("Trash request does not match the current review; reload")
    reviewed, keep, omit, _, rejected = decision_sets(by_id, verdicts, payload)
    ids = feedback_ids(payload, "ids", set(by_id))
    if not ids or not ids <= (rejected | omit):
        raise ValueError("Only reviewed-away candidates or explicitly omitted highlights may go to Trash")
    # Verify every requested original before performing the first move.
    for identifier in ids:
        for rec in by_id[identifier]["files"]:
            checked_source(root, rec)
    plan = {**plan, "inFlight": sorted(ids),
            "feedback": {"reviewed": sorted(reviewed), "keep": sorted(keep), "omit": sorted(omit)}}
    journal = work / ".trash-confirmed"
    journal.unlink(missing_ok=True)
    failed, verified = [], set()
    with journal.open("x", encoding="utf-8") as confirmations:
        save_plan(work, plan)
        for identifier, item in by_id.items():
            if identifier not in ids:
                continue
            for rec in item["files"]:
                try:
                    source = checked_source(root, rec)
                    move(str(source))
                    if os.path.lexists(source):
                        raise OSError("original still present after Trash move")
                    verified.add(rec["path"])
                    confirmations.write(json.dumps(rec["path"]) + "\n")
                    confirmations.flush()
                except Exception as exc:
                    failed.append(f"{rec['path']}: {exc}")
                    # Don't continue another member of an incomplete RAW/JPEG pair.
                    break
    return subtract_trashed(work, plan, failed, verified)


def confirmed_paths(work):
    journal = work / ".trash-confirmed"
    if not journal.is_file() or journal.is_symlink():
        return set()
    result = set()
    for line in journal.read_text(encoding="utf-8").splitlines():
        try:
            path = json.loads(line)
            if isinstance(path, str):
                result.add(path)
        except ValueError:
            pass  # an interrupted final journal write is not confirmation
    return result


def save_feedback(work, plan, payload):
    if (plan.get("inFlight") or not isinstance(payload, dict)
            or set(payload) != {"runId", "reviewed", "keep", "omit"}
            or payload["runId"] != plan["runId"]):
        raise ValueError("Feedback does not match the current review; reload")
    by_id = {i["id"]: i for i in plan["inventory"]["items"]}
    verdicts = validate_verdicts(by_id, plan["verdicts"], plan["brief"], require_similarity_reference=False)
    reviewed, keep, omit, _, _ = decision_sets(by_id, verdicts, payload)
    plan = {**plan, "feedback": {"reviewed": sorted(reviewed), "keep": sorted(keep), "omit": sorted(omit)}}
    save_plan(work, plan)
    return plan


def active_data(work, plan, token):
    root, inv, by_id, verdicts = validated_plan(work, plan)
    data = review_data(work, root, inv, by_id, verdicts, plan["brief"], plan["runId"], token)
    data.update(trashEnabled=True, csrfToken=token, stats=plan["stats"],
                feedback=plan["feedback"], warning=review_warning(plan))
    return data


def serve(work):
    try:
        from send2trash import send2trash
    except ImportError as exc:
        raise ValueError("Install Send2Trash from requirements.txt before running serve") from exc

    work = work.resolve(strict=True)
    with review_lock(work):
        plan = load_plan(work)
        if plan.get("inFlight"):
            plan, recovered = subtract_trashed(
                work, plan, ["Previous approved Trash action interrupted; reconciled missing source paths. "
                             "Check OS Trash for those originals."], confirmed_paths(work))
            print(json.dumps(recovered, ensure_ascii=False), flush=True)
        # Repair mirrors if the previous process stopped after its canonical plan commit.
        rebuild = (not (work / "inventory.json").is_file()
                   or read_json(work / "inventory.json") != plan["inventory"])
        refresh_mirrors(work, plan, rebuild=rebuild)
        token = secrets.token_urlsafe(32)

        class Handler(BaseHTTPRequestHandler):
            def headers_for(self, status, content_type, size):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(size))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy",
                                 "default-src 'self'; img-src 'self' data:; "
                                 "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
                                 "object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
                self.end_headers()

            def respond(self, value, status=200, mime="application/json; charset=utf-8"):
                body = (json.dumps(value, ensure_ascii=True) if mime.startswith("application/json")
                        else value).encode("utf-8")
                self.headers_for(status, mime, len(body))
                self.wfile.write(body)

            def error(self, exc, status=400):
                self.respond({"error": str(exc)}, status)

            def local(self):
                return (self.headers.get("Host") == authority
                        and self.headers.get("Sec-Fetch-Site") not in {"cross-site", "same-site"})

            def do_GET(self):
                nonlocal plan, token
                if not self.local():
                    return self.error("Local origin required", 403)
                try:
                    if self.path in {"/", "/index.html"}:
                        return self.respond(TEMPLATE.read_text(encoding="utf-8"),
                                            mime="text/html; charset=utf-8")
                    if self.path == "/data.js":
                        plan = load_plan(work)
                        next_token = secrets.token_urlsafe(32)
                        script = data_script(active_data(work, plan, next_token))
                        # Only the latest opened/reloaded reviewer can change decisions.
                        token = next_token
                        return self.respond(script, mime="application/javascript; charset=utf-8")
                    # No arbitrary filesystem path: map a validated current item ID to one file.
                    items = {i["id"]: i for i in plan["inventory"]["items"]}
                    identifier = self.path.removeprefix("/preview/") if self.path.startswith("/preview/") else None
                    if identifier in items and items[identifier]["preview"]:
                        path = checked_source(Path(plan["inventory"]["source"]),
                                              items[identifier]["files"][0])
                    elif self.path.startswith("/thumbs/"):
                        identifier = self.path[len("/thumbs/"):-4]
                        thumb = items.get(identifier, {}).get("thumbnail")
                        if not thumb or self.path != "/" + thumb:
                            return self.error("Unknown thumbnail", 404)
                        path = work / thumb
                        if path.resolve() != path:
                            raise ValueError("Thumbnail path changed")
                    else:
                        return self.error("Unknown review route", 404)
                    with path.open("rb") as f:
                        self.headers_for(200, mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                                         os.fstat(f.fileno()).st_size)
                        shutil.copyfileobj(f, self.wfile)
                except (ValueError, OSError, KeyError, TypeError) as exc:
                    if not isinstance(exc, (BrokenPipeError, ConnectionResetError)):
                        self.error(exc)

            def do_POST(self):
                nonlocal plan
                if (not self.local() or self.headers.get("Origin") != origin
                        or self.headers.get("X-Cook-My-Photos-Token") != token):
                    return self.error("Local review authorization required", 403)
                if self.path not in {"/trash", "/feedback"}:
                    return self.error("Unknown review route", 404)
                try:
                    if self.headers.get_content_type() != "application/json":
                        raise ValueError("Expected JSON")
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 16 * 1024 * 1024:
                        raise ValueError("Invalid request length")
                    payload = json.loads(self.rfile.read(length))
                    if self.path == "/feedback":
                        plan = save_feedback(work, load_plan(work), payload)
                        self.respond({"feedback": plan["feedback"]})
                    else:
                        plan, result = trash_items(work, load_plan(work), payload, send2trash)
                        self.respond({"data": active_data(work, plan, token),
                                      "feedback": plan["feedback"], "result": result})
                except (ValueError, OSError, KeyError, TypeError) as exc:
                    if not isinstance(exc, (BrokenPipeError, ConnectionResetError)):
                        self.error(exc)

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            authority = f"127.0.0.1:{server.server_port}"
            origin = "http://" + authority
            print(f"Open {origin}/ (local session; Ctrl+C to stop).", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("prepare", help="Inventory photos and generate contact sheets")
    p.add_argument("source", type=Path)
    p.add_argument("workdir", type=Path)
    p.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    r = commands.add_parser("review", help="Validate complete verdict list and create local reviewer")
    r.add_argument("workdir", type=Path)
    r.add_argument("verdicts", type=Path)
    server = commands.add_parser("serve", help="Open the local reviewer with confirmed Trash action")
    server.add_argument("workdir", type=Path)
    e = commands.add_parser("export", help="Copy selected originals to a fresh folder")
    e.add_argument("workdir", type=Path)
    e.add_argument("feedback", type=Path)
    e.add_argument("destination", type=Path)
    e.add_argument("--accept-unreviewed", action="store_true",
                   help="Apply all unreviewed recommendations only with the user's explicit approval")
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            if args.jobs < 1:
                raise ValueError("--jobs must be positive")
            prepare(args.source, args.workdir, args.jobs)
        elif args.command == "review":
            with review_lock(args.workdir.resolve(strict=True)):
                review(args.workdir, args.verdicts)
        elif args.command == "serve":
            serve(args.workdir)
        else:
            export(args.workdir, args.feedback, args.destination, args.accept_unreviewed)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(2, f"cook-my-photos: {exc}\n")


if __name__ == "__main__":
    main()
