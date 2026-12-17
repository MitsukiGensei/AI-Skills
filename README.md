# AI-Skills

**English** | [中文](README.zh-CN.md)

A personal collection of Claude Code skills and harness components. Each skill lives in its own directory containing `SKILL.md` (the skill itself) and `README.md` / `README.zh-CN.md` (what it does and how to use it; English is the default, Chinese is the companion). To use one, copy its directory to `~/.claude/skills/` (user level) or `<project root>/.claude/skills/` (project level).

## Skill index

| Skill | Description |
|---|---|
| [orchestrator](orchestrator/README.md) | Requirement-delivery engine (project-manager mode; formerly `taskforce`): the main agent acts only as PM — sizes the task, splits it into work packages, dispatches host subagents and a mixed external fleet (Claude Code / Codex CLI / Antigravity CLI, verified live, model chosen per package difficulty) in parallel, converges quality through objective gates and schema-driven independent cross review, and collects the changes into a P4 pending changelist for the user to sign off. Any of the three CLIs can host the PM; state lives in a user-level task board so it survives frequent context compaction |
| [profiler-analysis](profiler-analysis/README.md) | Unity performance-sample analysis: a script preprocesses AI Profiler exports (C#/Lua CPU, Mono/Lua VM GC, high-frequency calls, GPU counters, memory trends, frame spikes, view opening, scene switching); the main agent triages, then dispatches one read-only subagent per issue to dig out the root cause, then independent skeptics to adversarially verify, producing a P0/P1/P2 report with `file:line` fixes. Ships with a generic Unity-side companion (AI Profiler window / exporter / runtime capture / unattended menus / Lua backend abstraction + Miku adapter / pure-Lua instrumentation adapter; works in projects without Lua too — see [unity/](profiler-analysis/unity/README.md)) |
| [ai-workspace-init](ai-workspace-init/README.md) | Project AI-module initialization: treats the project's `.claude/` as the single source and adapts whichever AI tool invokes it (Claude Code, Codex, Antigravity, Gemini, Cursor, Copilot, OpenCode or a newly registered tool) — skills / rules / agents / commands / workflows via junctions, hooks via generators or a hook bridge, MCP sync, and a read-it-yourself list in `AGENTS.md` for the rest; connects every tool's project memory to one shared two-level-indexed library per P4 server (merging existing memory first), and can initialize every local workspace of the same P4 server in one run |
| [cross-review](cross-review/README.md) | Multi-model cross code review: Claude / Codex / Gemini (via Claude Code, Codex CLI, Antigravity CLI — any can host) independently review the same changes, then cross-examine each other against JSON schemas until the conclusions converge; only findings that survive go to the user. Each CLI is verified with a live call first, and multi-vendor use needs one-time user consent (shared with orchestrator). Review only, no code changes |
| [blueprint-doc](blueprint-doc/README.md) | Technical blueprint documents: turns a framework already implemented in the current project into a de-identified, self-contained HTML blueprint (inline SVG diagrams, C#-style pseudocode only, no real code) detailed enough for an AI to rebuild it in another project. Updates an existing document before creating a new one, runs structure / de-identification scans and a blind reproduction review, and stores the result in Quark Drive |

## Contributors

- [MitsukiGensei](https://github.com/MitsukiGensei) — author and maintainer
- [Claude Code](https://github.com/anthropics/claude-code) — co-author (skill design, implementation, review)
- [Codex](https://github.com/openai/codex) — co-author (external development and cross review)

Commits made with AI assistance carry `Co-authored-by` trailers so that contribution is attributed on GitHub.
