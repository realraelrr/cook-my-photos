# Photo Curator

Make a large photo folder worth revisiting. The agent curates a single highlights collection by visual and memory value, presents a local comparison reviewer, and copies the final selection without editing, moving or deleting the source files.

This is a portable Agent Skill, not a model or photo-management service. A host with filesystem, terminal and image-viewing capability does the visual judgment. The Python helper supplies contact sheets, deterministic manifests, a browser-based review and non-overwriting export. No network request, API key, local model or server is required by the helper. A host vision model may process images off-device according to that host's own data policy.

## Setup

Python 3.9+ and Pillow 10+ are the only required runtime dependencies. Use an existing Python with Pillow, or set up a virtual environment and install `requirements.txt`. Optionally install `pillow-heif` in that same environment for HEIC/HEIF previews. No RAW decoder is required.

Install or expose this whole directory as a skill using the target host's normal skill discovery mechanism (e.g. a skill folder named `photo-curator`). A direct prompt with the path to `SKILL.md` works for hosts that do not discover skills automatically.

## Basic use

Ask the agent: "Make this folder into a highlights collection that captures the trip, not every detail. Show me the decisions I may want to change."

Run the following using absolute paths or from this skill directory:

```sh
python scripts/curate.py prepare /path/to/photos /path/to/new-workdir
# Read the generated inventory/contact sheets visually; write verdicts.json.
python scripts/curate.py review /path/to/new-workdir /path/to/verdicts.json
# Open new-workdir/index.html in a browser and export review-feedback.json.
python scripts/curate.py export /path/to/new-workdir /path/to/review-feedback.json /path/to/new-highlights
```

Source, workspace and destination must be disjoint folders; put generated artifacts outside this repository. Prepare and export require fresh paths. Preserve the same workspace if resuming review. Review progress stays in the current browser's local storage when available. Download feedback to materialize the collection; the JSON is not a cross-browser resume file.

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
- `pending`: uncertain or unassessable; preserved by default. Any inventory item with a pending reason must be pending.

A candidate's reference can be a keep ID from the same album, or `null` if no honest comparison exists. Keep and pending items use `null`. Review rejects missing, duplicate or invented IDs and invalid references; it cannot prove visual judgment was good.

## Review and export

The offline review page groups comparison photos, prioritizes pending and subjective decisions, and defaults to the suggested selection. Advancing a group marks it reviewed; choosing exceptions rescues candidates or excludes suggested highlights/pending items from the new selection. The downloaded JSON binds to the exact reviewed plan:

```json
{"runId":"generated-plan-hash","reviewed":["Pabcdef012345"],"keep":[],"omit":[]}
```

Export applies the reviewed decisions and explicit exceptions. Unreviewed candidates are **kept** in the new collection by default, so a partial review produces a provisional highlights set. If the user explicitly accepts the remaining recommendations, use `--accept-unreviewed` to exclude the remaining unreviewed candidates. This is a copying decision, not authorization to remove the originals. Suggested highlights and pending items stay unless explicitly omitted. Export rejects mismatched feedback and changes to the inventory's original source identity, size or modification time, including newly added photos (start a fresh inventory). It preserves source-relative paths and creates a fresh destination rather than overwriting. A receipt in the workspace records retained/excluded IDs, unreviewed candidate IDs and actual copied file/byte counts.

No deletion command is provided. The source remains intact. A source or workdir may include private paths and photos; never commit generated review files.

## Test

```sh
python -m unittest discover -s tests -v
```

Tests generate synthetic images and files in temporary directories, not personal photographs. The browser regression also runs when the Python Playwright package and Chromium (or Chrome) are available; otherwise it is skipped. No browser dependency is required for the CLI.
