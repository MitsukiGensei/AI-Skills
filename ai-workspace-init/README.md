# ai-workspace-init — Wire every AI tool in a project to one `.claude/`

**English** | [中文](README.zh-CN.md)

## What it does

A project is often opened by several AI tools at once: Claude Code, Codex, Antigravity, and also Gemini, Cursor, Copilot, OpenCode and others. Each has its own skill directory, rule format, hook protocol, MCP config and memory location, and keeping a separate copy for each drifts apart quickly.

This skill treats the project's `.claude/` as the **single source** and adapts whichever tool runs it: that tool is set up to reuse everything in `.claude/`, and every tool's project memory is connected to one shared library.

Core design:

- **A reuse mode per asset type**: skills, rules, agents, commands, workflows, hooks and MCP are handled one type at a time, each with one mode —
  - `link`: the tool reads the same directory format as `.claude/`, so a junction is enough;
  - `native`: the tool already reads `.claude/` itself;
  - `generator`: the project has a script that converts `.claude/` into the tool's format (the skill can deploy a template when it is missing, such as the bundled Antigravity adapter);
  - `claude-hooks`: the tool's hook protocol matches Claude Code's, so a hook bridge is generated from `.claude/settings.json`;
  - `json-key` / `toml-check`: sync or verify the MCP config;
  - `route`: none of the above works, so the item is listed in the "read it yourself" list in `AGENTS.md`, and the model reads and follows it.
- **An extensible tool list**: known tools are registered in `agents.json`, marked with whether they were verified on a real machine. For an unregistered tool, the AI looks up its conventions in order — its own system prompt, what is on the machine, its environment variables — and registers it with `register-agent`. Anything it cannot find is not guessed and falls back to `route`.
- **One memory library per P4 server**: every workspace of the same P4 server shares one memory library, and Claude, Codex and the invoking tool read and write the same directory. An existing real memory directory is merged first, then renamed as a backup, then replaced by a link; same-name files with different content are never overwritten but placed in a conflict area for manual merging.
- **Two-level index**: the first level, `MEMORY.md`, is loaded automatically every session and holds only always-on topics; the second level, `<topic>/_index.md`, is read only when that topic comes up. An old flat-index library can be migrated in one step, with a full backup first.
- **All workspaces on the machine in one run**: for a P4 project the skill finds every local workspace of the same P4 server and asks whether to initialize all of them or only the current one. In the other workspaces it does only local actions (links, memory, registry); controlled files are changed once, in the current workspace, in one pending changelist — no sync, no submit.
- **Plan, apply, check**: `plan` is read-only and lists what will happen plus warnings, `apply` does it, and `check` exits 0 when everything is in place. The script does the mechanical parts; the AI makes the judgement calls (scope, conflicts, categorization, conventions of unregistered tools).
- **Leave other things alone**: `CLAUDE.md` and `.claude/` are never edited; `AGENTS.md` only gets an `<!-- ai-links -->` block and other tools' sections are kept as they are; junctions are only removed in ways that do not follow the link and delete the target.

## Usage

### Install

```powershell
# User level (applies to all projects)
Copy-Item -Recurse ai-workspace-init "$env:USERPROFILE\.claude\skills\ai-workspace-init"
```

### Trigger

- Explicit: `/ai-workspace-init`
- Natural language: "initialize the AI config", "hook up AI tools", "adapt codex / antigravity", "reuse the .claude skills / hooks", "set up skills and memory for a new workspace", "initialize all workspaces", "share memory", "merge memory", "memory over the limit", and so on; also when a new workspace opens its first session or a tool cannot see the project's config or memory.

### Script

`python -X utf8 scripts/ai_init.py <subcommand>`:

| Subcommand | Purpose |
|---|---|
| `workspaces` | Read-only: is this a P4 workspace, and which local workspaces share its P4 server |
| `plan --agent <tool> [--all]` | Read-only dry run: project directory, memory library name and its source, files and links to be written, warnings |
| `apply --agent <tool> [--all] [--regen] [--cl <CL>]` | Apply: asset reuse, entry files, memory merge and linking, two-level index, registry, generators, P4 checkout |
| `check --agent <tool> [--all]` | Verify; exit code 0 means everything is in place |
| `register-agent <name> ...` | Register a new tool and the reuse mode for each asset type |
| `memory-index --key <lib> [--migrate] [--plan]` | Rebuild the two-level index; `--migrate` turns a flat index into topic directories |
| `import-candidates` / `mark-imported` | Distil Codex's native memory into the shared library piece by piece and record what was done |

### Dependencies

- Windows (junctions) and Python 3; for P4 projects, the `p4` command line, logged in.
- Non-P4 projects work too: only the current workspace is initialized and the P4 steps are skipped.

## Files

| File | Description |
|---|---|
| `SKILL.md` | The skill body: identify the invoking tool, confirm scope, dry run, apply, two-level index, follow-ups, verify, report and rules |
| `agents.json` | Known tools: environment variables, home directory, entry file, reuse mode per asset type, verified or not |
| `references/layout.md` | Layout, fields and extension rules: asset modes, memory library naming, workspace detection, entry block format |
| `references/memory-merge.md` | How memory is merged, conflicts handled, topics mapped and libraries migrated |
| `scripts/ai_init.py` | The main script (all subcommands) |
| `scripts/selftest.py` | Self-test of the main script: builds a fake project in a temp directory and runs the full flow |
| `resources/antigravity/` | Antigravity hook-protocol adapter and generator template (deployed to `.agent/` when a project lacks them), with unit tests that run after deployment inside the project |
