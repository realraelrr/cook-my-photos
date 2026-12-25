# Cook My Photos

**Raw shots in. Good memories out.**

Make a large photo folder worth revisiting. The agent curates a single highlights collection using the user's chosen selection criteria, presents a local comparison reviewer, and lets the user move confirmed-away originals to OS Trash or copy the selection without changing remaining source files.

This is a portable Agent Skill, not a model or photo-management service. A host with filesystem, terminal and image-viewing capability does the visual judgment. The Python helper supplies contact sheets, deterministic manifests, a browser-based review and non-overwriting export. A temporary loopback-only service is required for the optional Trash action; no remote server, external network request, API key or local model is required. A host vision model may process images off-device according to that host's own data policy.

## Selection criteria are yours

The SOP and the selection policy are independent. When no criteria are supplied, the agent introduces a [default memory-highlights recipe](references/default-criteria.md). The agent probes vague or conflicting goals with concrete trade-offs and recommendations before full-scale selection, using a small representative group when that helps clarify taste. It confirms the resulting selection brief with you rather than optimizing for the fewest questions. A portfolio, a family archive, and an event recap may require very different standards. Each collection gets a task-specific brief; the helper does not rank photos by a prescribed aesthetic score or hard retention quota.

Reusable, confirmed recipes live as named Markdown files in `preferences/`, such as `travel-highlights.md` or `portfolio-print.md`. Each has the same four sections: Purpose, Priorities, Selection strictness, and Trade-offs. On a new collection, the agent finds a relevant recipe and proposes reusing it. One-off changes stay in the collection brief; a confirmed lasting change updates that recipe; a distinct recurring purpose can get its own recipe. No index or database is required. This private folder is Git-ignored and should be preserved when updating the skill. Harnesses sharing the same installed directory share the recipes; independently copied installs have separate preferences. An active collection keeps its own selection-brief snapshot.

## Setup

Python 3.9+, Pillow 10+ and Send2Trash (for OS Trash) are the runtime dependencies. Use an existing Python with Pillow, or set up a virtual environment and install `requirements.txt`. Optionally install `pillow-heif` in that same environment for HEIC/HEIF previews. No RAW decoder is required.

Install or expose this whole directory as a skill using the target host's normal skill discovery mechanism (e.g. a skill folder named `cook-my-photos`). A direct prompt with the path to `SKILL.md` works for hosts that do not discover skills automatically.

## Basic use

Ask the agent: "Make this folder into a highlights collection that captures the trip, not every detail. Show me the decisions I may want to change."

Run the following using absolute paths or from this skill directory:

```sh
python scripts/curate.py prepare /path/to/photos /path/to/new-workdir
# Read the generated inventory/contact sheets visually; write verdicts.json.
python scripts/curate.py review /path/to/new-workdir /path/to/verdicts.json
python scripts/curate.py serve /path/to/new-workdir
# Open the printed localhost URL. Review and use the Trash button if wanted.
# Download current review-feedback.json for a separate highlights copy.
python scripts/curate.py export /path/to/new-workdir /path/to/review-feedback.json /path/to/new-highlights
```

Source, workspace and destination must be disjoint folders; put generated artifacts outside this repository. Prepare and export require fresh paths. Preserve the same workspace if resuming review. While serving, decisions are saved to the workspace as you review; reopen with serve to continue even if the local port changes. Copy-only offline review uses browser local storage when available. Download feedback for the separate copy; it binds to the current plan.

Contact sheets are grouped by original containing folder and sorted by EXIF camera time when available, otherwise file modification time. The inventory identifies the time basis. Same-folder/stem unambiguous RAW+JPEG pairs share one photo-item verdict and are copied together. Other recognized still-image formats are decoded if supported by Pillow. RAW-only, ambiguous same-stem pairs, multi-frame and unreadable images stay pending; non-photo files, symlinks, hidden entries, photo-library/application packages and non-portable backslash paths are explicitly reported in the skipped list rather than traversed. This is not byte-level deduplication.

## Verdicts

`inventory.json` contains `items`, each with an ID, original paths and sizes, album, thumbnail, time basis and possible pending reason. Its `sheets` enumerate the relative contact-sheet paths and exact tile IDs.

Write one verdict for **every** item, once, in a JSON array:

```json
[
  {"id":"P0123456789ab","group":"Market arrival","category":"keep","reason":"Distinctive atmosphere and clear subjects","reference":null},
  {"id":"Pabcdef012345","group":"Market arrival","category":"similar","reason":"Same viewpoint, less engaging gesture","reference":"P0123456789ab"}
]
```

Use the actual IDs and group names appropriate to the collection. Categories:

- `keep`: selected highlight.
- `choice`: sound photograph, but contributes less to the chosen collection.
- `similar`: genuinely close or repeated view with a stronger representative.
- `quality`: meaningful visual flaw.
- `pending`: uncertain or unassessable; preserved by default. Any inventory item with a pending reason must be pending. Categories record recommendations under the agreed brief, not universal quality scores.

A candidate's reference can be a keep ID from the same album, or `null` if no honest comparison exists. Keep and pending items use `null`. Review rejects missing, duplicate or invented IDs and invalid references; it cannot prove visual judgment was good.

## Review and export

The local review page groups comparison photos, prioritizes pending and subjective decisions, and defaults to the suggested selection. Advancing a group marks it reviewed; choosing exceptions rescues candidates or excludes suggested highlights/pending items from the new selection. The downloaded JSON binds to the exact reviewed plan:

```json
{"runId":"generated-plan-hash","reviewed":["Pabcdef012345"],"keep":[],"omit":[]}
```

Export applies the reviewed decisions and explicit exceptions. Unreviewed candidates are **kept** in the new collection by default, so a partial review produces a provisional highlights set. If the user explicitly accepts the remaining recommendations, use `--accept-unreviewed` to exclude the remaining unreviewed candidates. This is a copying decision, not authorization to remove the originals. Suggested highlights and pending items stay unless explicitly omitted. Export rejects mismatched feedback and changes to the inventory's original source identity, size or modification time, including newly added photos (start a fresh inventory). It preserves source-relative paths and creates a fresh destination rather than overwriting. A receipt in the workspace records retained/excluded IDs, unreviewed candidate IDs and actual copied file/byte counts.

### Optional source cleanup

The local reviewer's Trash button sends only reviewed-away candidates (not rescued) and explicitly omitted highlights/pending items to OS Trash. Next accepts a group for review, not for immediate removal. The explicit Trash click applies the currently displayed eligible count; unreviewed photos stay. Both members of an approved RAW/JPEG pair move together when possible. If one move fails, the remaining member stays pending and the reviewer reports the incomplete action. The service checks the active plan and source file identities again before moving; failures are not silently ignored. An interrupted approved action is reconciled when the server starts again. Only confirmed Trash moves count toward the total; unconfirmed missing files remain an aggregate warning.

Successful items are pruned from the active review and its cached previews; cumulative count and bytes refer to originals moved to Trash, not necessarily freed disk space. Restore files with the operating system if needed. The helper neither permanently deletes files nor empties Trash. The service binds only to 127.0.0.1 on a temporary port, validates requests against the local review session and serves only current review assets. Use one reviewer tab at a time: opening or reloading the reviewer grants the new tab write access and invalidates previous tabs; reload a stale tab to continue. Stop the service with Ctrl+C. The generated `index.html` can still be opened directly for copy-only review, but cannot move originals. If new photos are added or restored to source, prepare a fresh workspace.

A source or workdir may include private paths and photos; never commit generated review files.

## Test

```sh
python -m unittest discover -s tests -v
```

Tests generate synthetic images and files in temporary directories, not personal photographs. The HTTP Trash regression uses a simulated Trash folder by default. Set `COOK_MY_PHOTOS_TEST_REAL_TRASH=1` only if you want the test to place one uniquely named synthetic photo in actual OS Trash. The browser regression also runs when the Python Playwright package and Chromium (or Chrome) are available; otherwise it is skipped. No browser dependency is required for the CLI.
