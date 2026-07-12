# AGENTS.md

Cross-tool agent instructions for this repo (the [AGENTS.md](https://agents.md/) convention).
**The canonical, complete instructions live in [`CLAUDE.md`](CLAUDE.md).**

## Bootstrap

Tools that load only `AGENTS.md` must read `CLAUDE.md` before changing this repository.
Do not define independent policy here: Cursor loads both files automatically, while Claude Code
loads `CLAUDE.md`, so duplicated rules would waste context and eventually drift.

Terminology (stack vs layer, family naming) is canonical in `CONTEXT.md`.
Agent operating manual: `docs/for-agents.md`. Architecture: `CLAUDE.md`.
