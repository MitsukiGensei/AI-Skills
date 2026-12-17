# orchestrator — Requirement-delivery engine (project-manager mode)

**English** | [中文](README.zh-CN.md)

> This skill was called `taskforce` until version 1.8.0, when it was renamed `orchestrator`. The revision history and incident data keep the old name where it applied at the time.

## What it does

An orchestration skill that takes a requirement from "a one-line description" to "a P4 pending changelist ready to submit". The main agent acts only as the **project manager (PM)**: it sizes the task, splits it into work packages, dispatches them in parallel, arbitrates and accepts the results, and writes as little code as possible itself. The code is written by host-side subagents and external CLI agents. All state lives in a task board file, so the run survives frequent context compaction.

Core design:

- **Three hosts can run the PM**: Claude Code, Codex CLI and Antigravity CLI can each act as the host. `references/host-adapters.md` maps each host's tools for dispatch, independent review, isolated dispatch and the wrap-up review.
- **A mixed fleet from three vendors**: at start-up the skill checks which AI CLIs on the machine actually work (`claude`, `codex` and `agy` are each called once and must return a fixed passphrase). If more than one works, it asks the user once whether multi-vendor parallel work is allowed and stores the answer. By default the fleet prefers `agy + claude` and adds `codex` under heavy load. One manifest launches several packages in parallel, each streaming its output in a visible console window.
- **Model choice follows package difficulty**: four levels (trivial / low / medium / high) map to a model on the host and on each of the three external engines, with the newest model resolved at run time. Draft one level down first, move up if review fails, and split the hard part out on its own.
- **Automatic tiering**: the task is sized S / M / L from objective signals — files touched, layers crossed, contract changes, risk areas. Small requirements drop to a lightweight tier (one dev agent + one single review); only large ones fan out into parallel waves. Tier changes are driven by objective triggers.
- **Dispatch in beats, and fill each beat**: four lanes — 4 writers, 6 readers, 6 external agents, 1 Editor — with at most 3 top-tier models in flight. What usually limits parallelism is how wide the packages are split and dispatching one agent at a time in reaction to events, not the total cap.
- **The prompt is the boundary, not the sandbox**: on Windows the Codex CLI read-only sandbox rejects every child process and still exits cleanly with an empty report. So the wrapper prepends a read-only or write contract (`scripts/engine/contracts/`) to every prompt, and a hand-written dispatch file cannot leave it out.
- **Independent review convergence**: reviewers are always fresh and read-only, and get only the diff and the acceptance criteria, never the implementer's reasoning. S-tier packages get one review covering four angles. M / L packages are reviewed independently by the host side and an external engine, then go through one rebuttal round against a JSON schema: every finding needs evidence, a root cause, the layer it belongs to and a concrete fix; silence counts as agreement; a rejection without evidence is discarded; nobody may open new fronts. What remains is merged by a fixed table, and only a real deadlock goes to an evidence probe.
- **Physically isolated cross review**: both sides write their conclusions outside the task directory and they are moved in only after both finish. "Don't read the other side" becomes "can't reach the other side".
- **Externalized state, in a user-level task directory**: the task board lives at `~/.claude/orchestrator/<project key>/<task-slug>/taskboard.md` (the single source of truth), shared by every workspace of the same project. After compaction, rereading the task board and the current phase's notes is enough to resume.
- **Phased loading**: `SKILL.md` holds only the rules used every turn (about 19K characters); the rest is split by phase into `references/phase-*.md` and read on entering that phase, so the body still fits when it is re-attached after compaction.
- **Every seam has an owner**: each interface between packages takes one row in the task board's seam registry, with a single owner, a contract, a machine-checkable verification and a version history. Wave 1 is not dispatched until the registry is filled. The owning package verifies its seams at its gate, and the whole registry is rescanned at every wave boundary.
- **Don't split sequential work; merge thin packages**: when each step's meaning depends on the previous one, one agent does the whole chain. Packages whose spec cannot be filled in are merged into a neighbour.
- **Evidence over self-report**: a gate result counts only with a log whose timestamp is later than the start of the round; otherwise a cheap runner reruns it first. Out-of-ownership edits are caught by diffing the actual change list against the ownership declaration.
- **Verification moves forward**: a package that touches UI, scenes, assets or runtime registration runs its own smoke check at its gate, on its own workspace's Editor. A defect report must include a reproduction through the real call path plus root-cause evidence; if the second fix for the same defect still fails, fixing stops and an evidence probe takes over.
- **One workspace, one project**: the skill first detects its shape — a copy-on-write worktree cloned from a workspace pool, a traditional single P4 workspace, or plain git — and picks isolation, early locking and wrap-up to match. In a worktree all reads and writes stay inside it; the only coupling to sibling workspaces is the shared depot stream.
- **The PM is a singleton**: at start-up it takes a lock carrying its process id (`tf.py lock`) and re-checks it after every resume marker. If the original process is still alive, this session reports itself as a duplicate and stops.
- **Decisions for the user are listed separately**: the task board has a "pending user decisions" table (question / options / recommendation / status / answer), and the first line of a message reads "N things for you to decide:". `tf.py inbox` lists every unanswered item across tasks, indented by parent task into a task tree; `--json` lets external tools such as a workbench plugin read it.
- **Budgeted, because the account is shared**: every dispatched agent carries a turn and time budget; when it runs out the agent writes what it has and reports what is done and what is left. Long-running agents append each finished unit to disk, so an interrupted run re-dispatches only what never landed.
- **checkout ≠ submit**: wrap-up only collects the changes into a pending changelist for review; the decision to submit always belongs to the user (a hard veto).

## Where the coordination rules come from

Version 1.1.0 (2026-08-27) revised the dispatch, gate and review rules in light of *When Agents Coordinate: Measuring Coordination in Multi-Agent AI Coding* (Destefanis & Aste, UCL, 2026, [arXiv:2608.16801](https://arxiv.org/abs/2608.16801)), which measured 1,902 multi-agent coding runs, together with what we saw across our own taskforce runs. The findings that shaped the rules, in plain terms:

- **Teams break at the seams nobody owns.** On an eight-step chained task, teams of two or four succeeded in 9 of 10 runs; teams of eight succeeded in none. The failure was always a convention (rounding, in that case) that fell between two owners — every team discussed it, none resolved it. Hence the seam registry with exactly one owner per seam.
- **Agents with nothing to do generate most of the traffic.** In eight-agent teams, four agents that had no spec of their own sent 62% of all messages. Hence "fewer, fully briefed agents" and merging thin packages rather than splitting for the sake of parallelism.
- **Sequential work is best reconciled inside one head.** Splitting a step whose meaning depends on the previous step across two agents forces both halves of the convention to be negotiated over messages. One agent doing the chain end-to-end resolves it internally. Hence sequential chains are no longer split.
- **File-based coordination helps only when messages are the bottleneck.** Shared-file policies cut output tokens by roughly 42% in message-heavy eight-agent setups, but on chained tasks they *added* 10–17% cost. taskforce is already file-first, so contract changes get a registry row plus a one-line pointer — no new per-package or per-wave status files.
- **If it can be reached, it will be read.** In sealed replications, 80% of runs opened grading material they were not asked to look at and 66% read other agents' private prompts. Hence cross-review verdicts are written where the other side physically cannot reach them, rather than relying on a "do not read" instruction.
- **One run is a sample of one.** Two runs of the same configuration can differ 15× in message volume. Hence the speculative-drafting log now halves the speculation rate for a domain after a directional rejection instead of stopping after two, and a stuck agent is never retried verbatim without a diagnosis.

Version 1.2.0 (2026-08-31) turned those findings into a checklist to run through *before opening any new agent*, and applied it while adding real parallelism: one output directory per Codex packet with review verdicts sealed away until everyone is done (reachable paths get read); a mechanical merge table with the PM ruling once on conflicting fixes instead of chairing a debate (a "coordinator" title produced no measurable leadership); and a parallelism cap plus a "is this package fully specified?" question before adding anyone (sixteen agents sent no more messages than eight).

Versions 1.3.0 through 1.5.0 (2026-09-01/02) came from our own post-mortems rather than the paper: a run where four rounds of Editor play at the very end took 45% of the wall clock, and a day on which three parallel runs hit the account's session limit at once with nothing checked out. What those cost us is written up in `references/evidence.md`, and what changed as a result is the runtime-verification, workspace-shape, PM-lock and budget rules above.

Versions 1.6.0 through 1.15.0 (October to December 2026) also came from our own use: the task directory moved to a user-level location shared by all workspaces of a project; the skill was renamed orchestrator; the external fleet grew from Codex only to three vendors, with three possible hosts; dispatch data from seven local sessions was used to raise effective parallelism; `SKILL.md` was split for phased loading so it still fits when re-attached after compaction; and a structure for user decisions and task trees was added. The basis and measured signatures for each version are in `references/evidence.md`.

## Usage

### Install

Copy this directory into a skills directory (user level or project level):

```powershell
# User level (applies to all projects)
Copy-Item -Recurse orchestrator "$env:USERPROFILE\.claude\skills\orchestrator"

# Project level (applies to one project)
Copy-Item -Recurse orchestrator "<project root>\.claude\skills\orchestrator"
```

When Codex CLI or Antigravity CLI is the host, point it at the same directory in whatever way it loads skills (see `references/host-adapters.md`).

### Trigger

- Explicit: `/orchestrator <requirement description or path to a requirement doc>`
- Natural language: phrases like "deliver this requirement", "finish this feature", "put together a dev squad", "split the work and develop in parallel", "have codex / antigravity / claude work on it together" — any request whose intent is to implement a requirement to a deliverable, quality-closed state.
- Handoff: when another skill has already done the analysis and produced a handoff file, pass its path as the argument; sizing and recon are pre-filled from it.

### Parameters

| Parameter | Default | Description |
|---|---|---|
| `--verify` | off | Convergence-only mode: the changes already exist (hand-written or produced by another tool). Skip sizing and splitting and run review convergence + wrap-up on the current uncommitted changes |
| `--no-test` | off | Skip automated tests in the cheap gate (static gates only) |
| `--no-checkout` | off | Skip the P4 wrap-up |
| `--engine=LIST` | `auto` | External-fleet policy: `auto` (once engines are verified and multi-vendor use is allowed, prefer `agy + cc` and add `codex` under heavy load) / `agy` / `cc` / `codex` / `all`; ignored when the user's stored answer is `deny` |
| `--fleet=N` | by package count | Parallel cap for the external lane (hard cap 6 in the script; does not use host slots) |
| `--no-fleet` | off | No external agents: all development is done by host agents and review falls back to a single engine (recorded on the board as `XREVIEW-DEGRADED`) |

There is no tier parameter — the tier is chosen automatically, and one sentence from the user ("run this as L", "review WP-05 as S") overrides it.

### Dependencies

- **Required**: a host that can dispatch subagents (Claude Code's Agent / SendMessage, or the equivalent in Codex CLI / Antigravity CLI); Python 3 (`scripts/tf.py`).
- **Optional — used when present, degraded gracefully when absent**: external CLIs (`claude` / `codex` / `agy`, after login; checked with `engine-probe.ps1 -Live`), a dedicated review agent, automated test and lint gates, a P4 checkout skill, a workspace pool tool, a Unity Editor bridge.
- The external-engine scripts assume Windows + PowerShell 5.1 and are deliberately pure ASCII: PowerShell 5.1 decodes a BOM-less `.ps1` with the ANSI code page, which garbles non-ASCII literals — so the prompt contract text lives in `scripts/engine/contracts/*.md` and is read back as explicit UTF-8.

## Files

| File | Description |
|---|---|
| `SKILL.md` | The skill body: rules used every turn (PM contract, tiering, package difficulty → model, task board template, lock guard, dispatch, long-run rhythm, parameters) and the phased-loading routing table |
| `references/phase-setup.md` | Start-up: project key and task directory, capability detection, AI CLI live check and multi-vendor consent, workspace shape, Editor binding, PM lock, sibling-task detection |
| `references/phase-plan.md` | Pinning the requirement and splitting: recon, file ownership, seam ownership, granularity, speculative drafting |
| `references/phase-fleet.md` | External fleet, dispatch admission and review of external output |
| `references/phase-review.md` | Pre-scan and gates, review routing, cross convergence, escalation, runtime verification |
| `references/phase-closeout.md` | Wrap-up: doc sync, pending CL, submit-gate review, completion report |
| `references/convergence.md` | Prompt skeletons for the convergence loop, merge worksheet, defect record format, how to ask the user for a decision, completion report template |
| `references/engines.md` | External engine details: model resolution, manifest shape, window modes, measurements and noise filtering |
| `references/host-adapters.md` | Tool mapping across the three hosts and cross-host handling of the wrap-up review |
| `references/workspace.md` | Command-level detail for workspace shapes: Editor start-up and binding, isolation primitives, `_active.md` |
| `references/evidence.md` | Where the rules come from: the paper's seven failure modes, revision history with measured signatures, incident data |
| `schemas/review-findings.schema.json` | Shape of Round 0 findings: evidence, root cause, layer, concrete fix |
| `schemas/review-rebuttal.schema.json` | Shape of the single rebuttal round: one position per finding |
| `scripts/tf.py` | `lock` (PM singleton lock) / `inbox` (pending decisions and task tree across tasks, `--json`) / `metrics` (run metrics, including parallelism) |
| `scripts/test_tf_inbox.py`, `scripts/testdata/taskboards/` | Sample task boards and expected output for `tf.py inbox` |
| `scripts/engine/engine-probe.ps1` | Detects AI CLIs on the machine; `-Live` makes one real call; `-SetMultiVendor allow\|deny\|unset` stores multi-vendor consent |
| `scripts/engine/agent-fleet.ps1` | Runs several external packages in parallel from a manifest; `-Status` polls, `-Collect` moves the output into the task directory once the whole fleet is done |
| `scripts/engine/engine-agent.ps1` | Runs one external package (`-Engine codex\|agy\|claude`, access mode, resume, schema output) |
| `scripts/engine/*-model.ps1` | Per-vendor model resolution (newest model for each difficulty level) |
| `scripts/engine/window-runner.ps1` | Streams an external agent's output in a visible console window (launched by engine-agent, not called by hand) |
| `scripts/engine/contracts/` | Read-only and write contracts prepended to external prompts |
