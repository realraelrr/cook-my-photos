# Cook My Photos

[English](README.md) · [简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md)

**Raw shots in. Good memories out.**

Cook My Photos is an **AI photo culling and album curation Agent Skill**. Turn hundreds or thousands of photos into a highlights collection using your existing vision-capable agent, with personalized selection standards and low-effort visual review.

## Is it the right skill?

| User's goal | What Cook My Photos does |
|---|---|
| Select the best photos from a trip, concert, or event | Keep distinctive memories and stronger compositions, not every detail. |
| Cull burst photos and near-duplicates | Compare similar frames; choose the representative according to your taste. |
| Curate a photography portfolio | Apply your own standard for quality, composition, and subject matter. |
| Declutter a photo folder and reclaim disk space | Review suggested exclusions, correct exceptions, then move approved photos to system Trash. |

## Why choose it?

- **Personalized photo selection:** the agent asks questions to uncover your intent, remembers reusable criteria by purpose, and adapts to each collection.
- **Human-in-the-loop visual culling:** side-by-side image comparisons with the exact criterion and specific reason; review the uncertain cases first and accept a group in one action.
- **Actual cleanup, not just a list:** copy a highlights folder or explicitly send reviewed-away photos to Trash. No automatic permanent deletion.
- **Use the AI agent you already have:** no additional AI model, API key, photo index or paid image-processing service. The local helper provides contact sheets and review; the host's vision and data policy still apply.

Choose a different tool for pixel editing, byte-exact duplicate detection, or searchable Apple Photos catalogs. Cook My Photos creates a curated collection, not a comprehensive photo manager.

## Use with your agent

Give your agent this repository and ask:

> Cook my photos into a travel highlights album. Keep the essence, not every detail, and show me the decisions I might want to change.

The same skill directory can be installed in existing Agent Skills hosts. Clone the full repository to the skill directory (choose the location for your host):

| Host | Skill location / guide |
|---|---|
| Codex / OpenCode | `~/.agents/skills/cook-my-photos` ([Codex](https://learn.chatgpt.com/docs/build-skills), [OpenCode](https://opencode.ai/docs/skills/)) |
| Google Antigravity (App / CLI / IDE) | `~/.gemini/config/skills/cook-my-photos` ([guide](https://antigravity.google/docs/skills/)) |
| Claude Code | `~/.claude/skills/cook-my-photos` ([guide](https://code.claude.com/docs/en/skills)) |
| OpenClaw | Workspace `skills/cook-my-photos` ([guide](https://docs.openclaw.ai/tools/skills)) |
| Hermes Agent | `~/.hermes/skills/cook-my-photos` ([guide](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/skills.md)) |

These are documented host discovery locations, not claims of full end-to-end testing on every host. Requires host vision, local file/terminal access and Python. Preserve your private `preferences/` on upgrade.

Agent: read [SKILL.md](SKILL.md) for execution. The local helper has 25 synthetic regression tests covering the review, original-resolution inspection, and safe Trash/export decisions (`python -m unittest discover -s tests -v`).

[MIT License](LICENSE).
