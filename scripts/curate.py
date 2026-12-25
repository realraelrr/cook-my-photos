#!/usr/bin/env python3
"""Prepare a read-only photo inventory, check selections, and copy highlights."""
import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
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


def draw_sheets(work, items):
    by_album = defaultdict(list)
    for item in items:
        by_album[item["album"]].append(item)
    sheets = []
    for album, members in sorted(by_album.items()):
        album_id = digest(album)[:10]
        folder = work / "sheets" / album_id
        folder.mkdir(parents=True)
        for start in range(0, len(members), 24):
            chunk = members[start:start + 24]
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
            path = folder / f"{start//24+1:04}.jpg"
            canvas.save(path, quality=88)
            sheets.append({"album": album, "path": path.relative_to(work).as_posix(),
                           "ids": [i["id"] for i in chunk]})
    return sheets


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


def load_inventory(work):
    work = work.resolve(strict=True)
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
        if identifier != item_id(root, item["files"]):
            raise ValueError("Invalid inventory ID")
        by_id[identifier] = item
    if not by_id:
        raise ValueError("Empty inventory")
    current, _ = discover(root)
    added = {r["path"] for r in current} - files
    if added:
        raise ValueError(f"Source has {len(added)} uninventoried photo file(s); "
                         "run prepare again with a new workspace")
    return root, inv, by_id


def validate_verdicts(by_id, verdicts):
    if not isinstance(verdicts, list):
        raise ValueError("Verdicts must be a JSON array")
    clean = {}
    for entry in verdicts:
        if not isinstance(entry, dict) or set(entry) != {"id", "group", "category", "reason", "reference"}:
            raise ValueError("Each verdict must have id, group, category, reason, reference")
        identifier = entry["id"]
        if not isinstance(identifier, str) or identifier not in by_id:
            raise ValueError(f"Unknown verdict ID: {identifier!r}")
        if identifier in clean:
            raise ValueError(f"Duplicate verdict: {identifier}")
        group, cat, reason, ref = (entry[k] for k in ("group", "category", "reason", "reference"))
        if (not isinstance(group, str) or not group.strip()
                or not isinstance(cat, str) or cat not in CATEGORIES
                or not isinstance(reason, str) or not reason.strip()
                or (ref is not None and not isinstance(ref, str))):
            raise ValueError(f"Invalid verdict fields: {identifier}")
        if by_id[identifier]["pending_reason"] and cat != "pending":
            raise ValueError(f"Unavailable/ambiguous photo must be pending: {identifier}")
        if ref is not None and (cat not in CANDIDATES or ref == identifier):
            raise ValueError(f"Only a candidate may reference a different keep item: {identifier}")
        clean[identifier] = {**entry, "group": group.strip(), "reason": reason.strip()}
    missing = set(by_id) - set(clean)
    if missing:
        raise ValueError(f"Missing {len(missing)} verdict(s): {', '.join(sorted(missing)[:5])}")
    for identifier, entry in clean.items():
        ref = entry["reference"]
        if ref is not None and (ref not in clean or clean[ref]["category"] != "keep"
                                or by_id[ref]["album"] != by_id[identifier]["album"]):
            raise ValueError(f"Reference must identify a keep photo in the same album: {identifier}")
    return clean


def review(work, verdict_path):
    root, inv, by_id = load_inventory(work)
    verdicts = validate_verdicts(by_id, read_json(verdict_path))
    canonical = list(sorted(verdicts.values(), key=lambda v: v["id"]))
    run_id = digest({"inventory": inv, "verdicts": canonical})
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
        albums[item["album"]].append({"id": identifier,
                                      "name": Path(item["name"]).name,
                                      "category": v["category"], "group": v["group"],
                                      "reason": v["reason"], "reference": v["reference"],
                                      "thumb": item["thumbnail"], "preview": item["preview"],
                                      "size": item["size"], "pending_reason": item["pending_reason"],
                                      "files": [r["path"] for r in item["files"]]})
    ui = {"runId": run_id, "albums": [
        {"id": digest(a)[:12], "name": root.name if a == "." else a, "items": members}
        for a, members in sorted(albums.items())]}
    # JSON is data, not executable input; escape '<' as defense for inline consumers too.
    js = "window.REVIEW_DATA = " + json.dumps(ui, ensure_ascii=True).replace("<", "\\u003c") + ";\n"
    write_text(work / "index.html", TEMPLATE.read_text(encoding="utf-8"))
    write_text(work / "data.js", js)
    write_json(work / "review-plan.json", {"runId": run_id, "verdicts": canonical})
    print(f"Review {len(by_id)} items in {work / 'index.html'} (local browser).")


def feedback_ids(feedback, key, valid):
    values = feedback.get(key)
    if (not isinstance(values, list) or any(not isinstance(v, str) for v in values)
            or len(values) != len(set(values)) or not set(values) <= valid):
        raise ValueError(f"Invalid, duplicate or out-of-scope feedback IDs: {key}")
    return set(values)


def export(work, feedback_path, dest, accept_unreviewed):
    root, inv, by_id = load_inventory(work)
    plan = read_json(work / "review-plan.json")
    verdicts = validate_verdicts(by_id, plan["verdicts"])
    run_id = digest({"inventory": inv, "verdicts": sorted(verdicts.values(), key=lambda v: v["id"])})
    feedback = read_json(feedback_path)
    if not isinstance(feedback, dict) or feedback.get("runId") != run_id or plan.get("runId") != run_id:
        raise ValueError("Feedback does not match the current inventory and verdicts")
    candidates = {i for i, v in verdicts.items() if v["category"] in CANDIDATES}
    selected_default = {i for i, v in verdicts.items() if v["category"] in {"keep", "pending"}}
    reviewed = feedback_ids(feedback, "reviewed", set(by_id))
    keep = feedback_ids(feedback, "keep", candidates)
    omit = feedback_ids(feedback, "omit", selected_default)
    # Feedback decisions alone do not authorize any source mutation.
    unreviewed = candidates - reviewed - keep
    rejected = (candidates & reviewed) - keep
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
            review(args.workdir, args.verdicts)
        else:
            export(args.workdir, args.feedback, args.destination, args.accept_unreviewed)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(2, f"photo-curator: {exc}\n")


if __name__ == "__main__":
    main()
