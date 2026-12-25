---
name: cook-my-photos
description: Turn an ordinary folder of photos into a cohesive highlights collection, with contact-sheet selection and a local, low-effort comparison review. Use for selecting photos from travel, events, family, pets, bursts, portfolios or archives; with optional user-approved OS Trash cleanup; not photo editing or photo-library management.
---

# Cook My Photos

## Agree on the recipe before selecting

Selection policy and working procedure are separate. The user owns the policy; the workflow below works with any reasonable selection criteria.

Before starting a new collection, list the named Markdown recipes in `preferences/` in the actual installed skill directory (resolve any skill symlink). Match their names to the current purpose, read the relevant recipe(s), and briefly propose the best match and any necessary adjustments. Ask whether to reuse it or use a different standard; if the user already chose, do not ask again. When the purpose is ambiguous, offer the plausible recipes rather than choosing blindly. No separate index is needed.

On first use, or when no saved recipe matches the current purpose, explain the proposed standard in plain language. If none was supplied, offer [the default memory-highlights recipe](references/default-criteria.md): memorable distinct moments, stronger alternatives, variety and appropriate image quality. Explicitly invite changes; do not silently impose this recipe.

Grill the user's intent before committing to a large selection. Users often have an implicit or evolving idea of what makes a photo worth keeping; do not mistake a vague request or a quick “yes” for a sufficiently defined goal. The objective is to prevent expensive rework, not minimize the number of questions.

Ask one concrete question at a time, explain the consequential trade-off, and recommend a choice. Explore what the finished collection is for, what makes an image valuable, how selective it should be, what must survive, and when memory value beats technical quality. Follow answers deeper, challenge contradictions and vague terms with concrete choices (e.g. the only blurry photo of an important moment versus a sharp repeat). Where aesthetic preferences are hard to articulate, use a small representative group of actual photos to make the choices concrete before selecting the whole collection.

Continue until the user and agent share actionable criteria that settle realistic borderline choices. Summarize the resulting brief and obtain confirmation before full-scale selection. Ask as many useful follow-ups as needed; do not stop merely to avoid another question. Do not repeat resolved questions or impose a fixed questionnaire. A clearly confirmed, suitable saved recipe can be reused without another interview; probe any meaningful differences in the new collection's purpose.

Keep reusable recipes separate from collection-specific tweaks. Save a confirmed new recurring selection purpose as a new recipe only when it is meaningfully different from existing recipes. Update an existing recipe only when the user confirms a lasting change to that same purpose. Otherwise, keep the saved recipes unchanged; a one-off adjustment belongs only in the current brief. When durability is unclear, ask only if the distinction matters; default to a one-off override rather than multiplying near-identical recipes or silently revising a standing standard.

Use one concise, descriptive Markdown filename per recipe (e.g. `travel-highlights.md`, `concert-memories.md`, `portfolio-print.md`), based on its actual purpose rather than a date, version, or album name. Use the same four sections in each file: **Purpose**, **Priorities**, **Selection strictness**, **Trade-offs** (including must-keep and acceptable imperfections). Give each actionable selection criterion a short, descriptive name and concrete meaning in **Priorities** or **Trade-offs**. Use the user’s language rather than numerical scores the user did not request. Create `preferences/` as needed; it is private, local state excluded from Git. Never put photo paths, personal identities, images, or review decisions in it or publish it. If the skill directory is not writable, tell the user and proceed with the task brief; do not invent another preference store.

Capture the agreed criteria in a task-specific `selection-brief.json` in the workspace (see [the brief format](README.md#selection-brief)), including any collection-specific overrides. The named criteria must express the actual confirmed standards, not the generic verdict categories. This same brief drives the reviewer. Share that snapshot with every worker and use it for selection and review. Resuming the same collection uses its snapshot without re-asking. Later preference changes do not alter a running collection.

## Workflow

1. Agree on the selection brief above.
2. Run the helper with the locally available Python and Pillow:
   `python scripts/curate.py prepare SOURCE WORKDIR`. Use absolute paths to the skill's scripts when necessary. WORKDIR must be a new directory outside SOURCE and the skill repository; save the selection brief there after preparation. Read its `inventory.json`; it maps stable photo-item IDs to original files and ordered contact sheets. A paired RAW+JPEG is one item. Unreadable, RAW-only and ambiguous pairs must remain pending; report skipped non-photo files rather than presenting them as curated.
3. Look at every contact-sheet tile using the host's available visual understanding. For large collections, divide work by whole album where possible, keeping scenes/bursts together. Each agent emits one verdict per assigned ID according to the agreed selection brief. Do not substitute generic numerical scores for the user's criteria or outsource judgment to a second model. Inspect an original at relevant resolution when focus, facial expression or motion blur could reverse a choice. Do not use thumbnail blur as proof of original blur.
4. Save a JSON array of verdicts, one per ID. Read [the verdict and feedback contract](README.md#verdicts) for exact fields. Every suggested exclusion names one applicable confirmed criterion. Add a concise, photo-specific reason when the criterion alone does not explain the recommendation, and always for a visual flaw or comparative judgment. Do not repeat category labels as reasons. For a similar verdict, reference a genuine stronger keep alternative. For other candidates, reference a keep photo only if it genuinely illustrates the stronger alternative; place the related photos in the same comparison group. Do not fabricate a comparison for independent aesthetic or quality decisions.
5. Run `python scripts/curate.py review WORKDIR VERDICTS.json`. Resolve any validation errors, inspect the final keep set against the agreed brief, then run `python scripts/curate.py serve WORKDIR` and show the printed localhost URL. The review orders uncertain items ahead of aesthetic choices, similar shots and clear quality issues, and displays the confirmed criterion and any specific reason alongside each exclusion. Shelf captions, colored frames and exception controls distinguish keep, suggested exclusion, pending and overridden decisions; enlarged comparison identifies the state directly. The user can advance to accept a group and change only exceptions. Do not mark review on the user's behalf or claim unread thumbnails were assessed.
6. The reviewer lets the user move reviewed-away photos and explicitly omitted highlights/pending items to OS Trash. Only the user's explicit Trash button click performs this action; advancing a group does not move files. Never move unreviewed or rescued photos, permanently delete originals, or empty Trash. Successful items disappear from the active review; an interrupted RAW/JPEG pair leaves its remaining original pending.
7. When the user wants a separate highlights copy, use the current review-feedback JSON with `python scripts/curate.py export WORKDIR FEEDBACK.json DESTINATION`. The default preserves unreviewed candidates in the copy and reports a provisional result; apply remaining recommendations with `--accept-unreviewed` only after explicit approval (copy only). Keep output local.

## Verdict semantics (not selection policy)

- **keep**: meets the agreed brief; **choice**: sound photograph but less useful for this specific collection.
- **similar**: genuinely close alternative with a stronger representative according to the brief; do not equate weaker aesthetics with duplication.
- **quality**: specific visual problem relevant to the brief; **pending**: unresolved or not assessable.
- Recheck questionable boundaries and weak evidence; only repeat a broader selection pass when the evidence warrants it.
