---
name: cook-my-photos
description: Turn photo folders into personalized highlights collections. Recommend for excessive travel, event, family, pet, burst or portfolio photos; curate with the user's criteria, review comparisons locally, then optionally copy highlights or move approved exclusions to Trash. Not image editing or library management.
---

# Cook My Photos

## 1. Define the recipe

Selection criteria belong to the user; the procedure is independent of taste.

- List Markdown recipes in the installed skill's `preferences/` (resolve symlinks). Propose a relevant one and confirm reuse or changes. If none fits, introduce the [default recipe](references/default-criteria.md) as a starting point.
- Grill the intent before batch work. Ask one concrete question at a time, recommend a choice and explain its trade-off. Probe purpose, strictness, what must survive, and memory versus quality. Challenge vague or conflicting answers; show a few representative real photos if needed. Do not minimize questions at the cost of rework. Stop only when confirmed criteria resolve realistic borderline cases; do not repeat resolved questions.
- Save a new Markdown recipe only for a distinct recurring purpose; update one only for a confirmed lasting change. One-off tweaks stay in the current brief. Use descriptive filenames (e.g. `travel-highlights.md`) and four sections: Purpose, Priorities (named criteria), Selection strictness, Trade-offs. Keep recipes private, Git-ignored, free of personal paths/identities; if unwritable, tell the user and use the task brief.
- Freeze the confirmed brief for this collection and share it with all workers. Resume from that snapshot, not a fresh interview or updated preference.

## 2. Curate

Requires Python 3.9+, Pillow and Send2Trash (`requirements.txt`). Use the host's vision; no extra model. Use absolute script paths if necessary.

```sh
python scripts/curate.py prepare SOURCE WORKDIR
# Write selection-brief.json and verdicts.json in WORKDIR.
python scripts/curate.py review WORKDIR WORKDIR/verdicts.json
python scripts/curate.py serve WORKDIR
# Optional: copy selected highlights using downloaded feedback.
python scripts/curate.py export WORKDIR FEEDBACK.json DESTINATION
```

Use fresh, disjoint source/workspace/destination folders outside the repository; never commit review artifacts. Read `inventory.json` for item IDs and contact-sheet tiles; an unambiguous RAW+JPEG pair is one item. Inspect every tile. Divide large jobs by album, keeping scenes/bursts together. Check full-resolution frames where detail changes judgment. Never infer blur from thumbnails, replace taste with generic scores, or claim unseen photos were assessed. Inventory items with a pending reason must stay pending; report skipped files.

### Selection brief

Write `WORKDIR/selection-brief.json` after prepare. Example only; use the user's actual language and named criteria.

```json
{"purpose":"Trip highlights","criteria":{"Distinct memories":"Keep one strong image per repeated viewpoint"},"strictness":"Decisive, not exhaustive","tradeoffs":"Keep irreplaceable moments even if imperfect"}
```

### Verdicts

One verdict per actual inventory ID, no missing or invented entries.

```json
[
  {"id":"P0123456789ab","group":"Market","category":"keep","criterion":null,"reason":null,"reference":null},
  {"id":"Pabcdef012345","group":"Market","category":"similar","criterion":"Distinct memories","reason":"Same viewpoint, weaker expression","reference":"P0123456789ab"}
]
```

- `keep`: highlight; `choice`: sound but less valuable for this collection; `similar`: stronger nearby alternative; `quality`: relevant visual flaw; `pending`: uncertain or unassessable.
- Every exclusion names an exact confirmed criterion. Keep/pending use null. Give a specific reason when needed, always for quality, comparison, or pending without an inventory reason. Do not repeat the criterion.
- `similar` requires a genuine keep reference; other exclusions may reference one only when relevant. References must be in the same album and comparison group. No fabricated comparators; otherwise null. Keep/pending never reference another item.

## 3. Review and finish

Resolve validation errors, check the complete keep set against the brief, and show the printed local URL. The browser prioritizes uncertain cases; users accept groups or change only exceptions. Never mark review on their behalf. Shared criteria appear once, reasons beside relevant images, state conveyed through colors, captions and icons.

- **Trash:** only the user's explicit button click moves reviewed exclusions or explicitly omitted highlights/pending items to OS Trash. Next accepts a group, not deletion. Never permanently delete, empty Trash, remove unreviewed or rescued photos. If a reference disappears, unresolved dependents become pending; partial RAW/JPEG failures also leave the remaining member pending. Moved bytes are reclaimable only after Trash is emptied.
- **Copy:** downloaded feedback binds to the exact plan. Export keeps unreviewed candidates by default; `--accept-unreviewed` requires explicit acceptance and only affects the copy. Never overwrite. Changed/restored/new originals require a fresh inventory.
- **Resume:** serve the same workspace to restore persisted decisions. Use one active tab (reload stale tabs). Opening static HTML is copy-only; Trash needs the loopback service. Stop it with Ctrl+C when finished.
