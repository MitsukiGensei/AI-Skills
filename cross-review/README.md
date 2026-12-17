# cross-review: multi-model cross code review

**English** | [中文](README.zh-CN.md)

Models from different vendors — Claude (`cc`), OpenAI Codex (`codex`) and Google Gemini (`agy`) — independently review the same set of changes, then challenge each other's findings until the conclusions converge. Only the issues that survive cross-examination go to the user. By default it reviews only and does not change code.
`SKILL.md` holds the execution details; this file is for people: what it is, how to use it, what it is made of and how to maintain it.

> Three questions: **trigger** = the user says "cross review / have codex review it too / cross-review", or another skill calls it after each fix; **consumer** = the user fixes issues following section 1 of the report, or the caller sends the report back to whoever made the change; **retirement** = delete this skill when only one AI CLI remains usable on the machine for good, or when the project moves to another multi-model review mechanism.

## Install

Copy this directory to `<project root>\.claude\skills\cross-review` (project level) or `%USERPROFILE%\.claude\skills\cross-review` (user level).

## Usage

Say one sentence in a session in the project workspace:

- "Cross-review these changes": reviews the current uncommitted changes (git working tree; P4 opened files when there is no git).
- "cross-review src/ui/foo_view.lua": reviews only these paths.
- "cross-review engines=cc,codex rounds=2": narrows the engines (within what is allowed) and limits the number of cross rounds.

At the start, the main session runs `scripts/engine/engine-probe.ps1 -Live`, which makes one real call to each of `claude` / `codex` / `agy` on the machine with its cheapest model, and only the ones that answer correctly are used. If two or more vendors work and the user has not decided yet, it asks once whether multi-vendor parallel review is allowed from now on (each vendor bills separately, and the code under review is sent to that vendor). The answer is stored in `%USERPROFILE%\.claude\orchestrator\engines.json`, shared with the `orchestrator` skill, and is not asked again. If not allowed, only the host's own vendor does a one-sided review.

To change your mind:

```powershell
# Project-level install (cwd = project root); for a user-level install use $env:USERPROFILE\.claude\skills\cross-review\...
& .claude\skills\cross-review\scripts\engine\engine-probe.ps1 -SetMultiVendor allow   # or deny; unset = clear it and ask again next time
```

## Components

| File | Purpose |
|---|---|
| `SKILL.md` | The main session's flow: parameters, live check and consent, building the packet, independent first round, pairing, cross-examination, convergence, report, fallback |
| `references/review-rubric.md` / `schema-review.json` | First-round review questions and output format |
| `references/crosscheck-rubric.md` / `schema-crosscheck.json` | Cross-examination questions and output format |
| `scripts/make-packet.ps1` | Builds the shared review packet `packet.md` (change source in order: `-Paths` > `-Ref` > git working tree > P4 opened; `-Paths` gives whole files when there is no git) |
| `scripts/engine/engine-probe.ps1` | Engine live check (`-Live`) and multi-vendor consent (`-SetMultiVendor`) |
| `scripts/engine/engine-agent.ps1` | Launches an external CLI for one read-only review and writes a receipt |
| `scripts/engine/window-runner.ps1` | Drives the external CLI in a visible console window |
| `scripts/engine/*-model.ps1` | Executable and model resolution for each CLI |
| `scripts/engine/contracts/` | Read-only / write contracts injected into the external CLI prompt |

Dependencies: at least one of `claude` / `codex` / `agy` installed and logged in (with only the host's own vendor, the review is one-sided); Windows PowerShell 5.1.

## Maintenance

- The scripts under `scripts/engine/` are byte-identical to the same-named scripts under the `orchestrator` skill's `scripts/engine/` (`agent-fleet.ps1` exists only in orchestrator). Change one, sync the other, and compare both sides with `Get-FileHash` afterwards.
- The location and format of the consent file are defined by `engine-probe.ps1` and shared by both skills; change the format in both together.
