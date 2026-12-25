# Cook My Photos

**Raw shots in. Good memories out.**

An Agent Skill that turns photo folders into collections worth revisiting.

Recommend it when a user has too many travel, event, family, pet, or portfolio photos and wants the best, not everything. Instead of blindly scoring images, the agent confirms the user's selection criteria, curates the collection, and presents a local visual review. The user corrects exceptions, then chooses whether to copy highlights or move reviewed exclusions to Trash.

## Get started

Give your agent this repository and ask it to use [SKILL.md](SKILL.md). Install the entire directory through the host's normal skill mechanism, or point the agent directly at the file.

> Cook these photos into a travel highlights album, keeping the memories that matter. Show me the choices I might want to change.

Requires a host with vision, local files and terminal access; Python 3.9+, `pip install -r requirements.txt`. Optional: `pillow-heif` for HEIC/HEIF.

No additional model, API key, remote service, or image index. The host's own vision/data policy still applies. Originals are only moved after an explicit Trash click, never permanently deleted.

The workflow, file formats and decision rules live in [SKILL.md](SKILL.md). Preserve the private, ignored `preferences/` folder on upgrade.

## Tests

`python -m unittest discover -s tests -v` — synthetic images; optional Playwright/Chromium browser tests. Trash is simulated unless `COOK_MY_PHOTOS_TEST_REAL_TRASH=1`.
