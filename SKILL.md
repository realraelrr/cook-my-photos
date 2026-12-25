---
name: photo-curator
description: Turn an ordinary folder of photos into a cohesive highlights collection, with contact-sheet selection and a local, low-effort comparison review. Use for selecting travel, event, family, pet or burst-photo keepers; with optional user-approved OS Trash cleanup; not photo editing or photo-library management.
---

# Photo Curator

The goal is a collection worth revisiting, not a comprehensive record of everything photographed. Select the highlights first; do not start by trying to prove which photographs are bad enough to remove.

## Workflow

1. Establish what the collection is for (memory, sharing, event recap, portfolio) and any must-keep subjects or scenes. Prefer decisive selection over completeness. A user-supplied target is useful but not a quota; a short, diverse or meaningful album may deserve a higher retention rate.
2. Run the helper with the locally available Python and Pillow:
   `python scripts/curate.py prepare SOURCE WORKDIR`. Use absolute paths to the skill's scripts when necessary. WORKDIR must be a new directory outside SOURCE and the skill repository. Read its `inventory.json`; it maps stable photo-item IDs to original files and ordered contact sheets. A paired RAW+JPEG is one item. Unreadable, RAW-only and ambiguous pairs must remain pending; report skipped non-photo files rather than presenting them as curated.
3. Look at every contact-sheet tile using the host's available visual understanding. For large collections, divide work by whole album where possible, keeping scenes/bursts together. Each agent emits one verdict per assigned ID. Do not outsource aesthetic judgment to file size, hashes, sharpness scores or a second model. Inspect an original at relevant resolution when focus, facial expression or motion blur could reverse a choice. Do not use thumbnail blur as proof of original blur.
4. Save a JSON array of verdicts, one per ID. Read [the verdict and feedback contract](README.md#verdicts) for exact fields. Prefer concise, specific reasons; refer to a stronger keep photo when meaningful, not an unrelated "comparison".
5. Run `python scripts/curate.py review WORKDIR VERDICTS.json`. Resolve any validation errors, inspect the final keep set for coherent coverage and excessive repetition, then run `python scripts/curate.py serve WORKDIR` and show the printed localhost URL. The review orders uncertain items ahead of aesthetic choices, similar shots and clear quality issues. The user can advance to accept a group and change only exceptions. Do not mark review on the user's behalf or claim unread thumbnails were assessed.
6. The reviewer lets the user move reviewed-away photos and explicitly omitted highlights/pending items to OS Trash. Only the user's explicit Trash button click performs this action; advancing a group does not move files. Never move unreviewed or rescued photos, permanently delete originals, or empty Trash. Successful items disappear from the active review; an interrupted RAW/JPEG pair leaves its remaining original pending.
7. When the user wants a separate highlights copy, use the current review-feedback JSON with `python scripts/curate.py export WORKDIR FEEDBACK.json DESTINATION`. The default preserves unreviewed candidates in the copy and reports a provisional result; apply remaining recommendations with `--accept-unreviewed` only after explicit approval (copy only). Keep output local.

## What makes a strong highlight?

- Preserve distinct moments, people, atmosphere and genuine memory value. An imperfect but unique photograph can matter more than a technically flawless repeat.
- In a similar burst, choose the stronger expression, gesture, composition or interaction; do not retain every slight change.
- At the collection level, select variety and meaningful transitions, not every scene detail. Technical quality matters when it changes the viewing experience, not as a universal hard threshold.
- Distinguish **similar** (a genuinely close alternative), **choice** (less useful to this particular collection), **quality** (specific visual problem), and **pending** (unresolved or not assessable). Never call an aesthetically weaker image a duplicate.
- Recheck questionable boundaries and weak evidence, rather than imposing another complete selection pass. The same scene may contain more than one excellent photograph.
