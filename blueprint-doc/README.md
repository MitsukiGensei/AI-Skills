# blueprint-doc — Technical blueprint documents

**English** | [中文](README.zh-CN.md)

## What it does

Turns a framework, system or pipeline already implemented in the current project into a "technical blueprint" that another project can follow to rebuild the same thing. It has two kinds of readers: engineers who later build something similar, and an AI that implements from the document.

Documents are stored in the user's Quark Drive under `AI技术文档/<document title>/` (the folder name means "AI technical docs"). Each part is a self-contained single HTML file (diagrams are inline SVG, no external resources, readable offline).

Three hard requirements run through the whole document:

1. **De-identified**: describe only how it is built and why; project-specific names (project, namespaces, config tables, protocols, class and function names) are replaced with generic ones.
2. **No real code**: everything is written as C#-style pseudocode, even when the source is Lua, shader code or another language.
3. **Reproducible**: an AI should be able to implement the whole framework from the document alone.

De-identification and reproducibility pull against each other. The answer is **rename, don't remove structure**: algorithms, data layouts, state machines, execution order and numeric parameters are all kept (parameters as reference values, with what affects them); only the names change.

One more rule is about where content goes: **update an existing document first**. Before writing, the skill looks in the drive for a document about the same framework or its upstream/downstream, and revises or extends it; it creates a new one only when nothing fits — one up-to-date document per topic.

## Workflow

1. **Scope**: reuse the system already discussed in the conversation; ask only when it is genuinely ambiguous.
2. **Find an existing document first**: the one the user names → one in memory → list the drive folder, pull candidates and read them; decide to update or create based on "same framework / part or downstream of it / related domain / unrelated".
3. **Gather evidence**: record how strong the basis for each section is (read line by line / distilled from docs / design completion / not covered), and keep two lists of real names (manual and automatic) in a temp directory.
4. **Write section by section**: copy each part from the template and follow the module template — conclusion, data structures, lifecycle, main-flow pseudocode, parameters, interfaces, design notes, pitfalls; draw the overview diagram last and render it in light and dark with a headless browser to check.
5. **Four self-checks**: HTML structure check, de-identification scan (zero hits), pseudocode conventions, completeness checklist.
6. **Blind reproduction review**: a subagent that sees only the document, not the source, plays "the engineer implementing this in another project" and lists where it would get stuck; each gap is filled.
7. **Upload and hand over**: upload the whole document once after every check passes; on update the old version is moved to `_历史版本/<timestamp>/` (version history). The handover states the evidence levels and scan results honestly and never claims "perfectly reproducible".

## Usage

### Install

```powershell
Copy-Item -Recurse blueprint-doc "$env:USERPROFILE\.claude\skills\blueprint-doc"
```

### Trigger

Phrases such as "write this into the tech docs", "technical write-up", "technical blueprint", "de-identified doc", "document how XX is implemented for other projects", "turn it into a reproducible guide", "add it to that earlier doc", "blueprint doc"; also when revising or extending a blueprint produced earlier.

### Dependencies

- Python 3.
- The official Quark Drive skill `quarkclouddrive`, installed at `~/.claude/skills/quarkclouddrive` and authorized (`scripts/quark_docs.py` calls its CLI). Without it the document is still written locally and the local path is handed over.
- Microsoft Edge or Google Chrome (headless) for the render check.

## Files

| File | Description |
|---|---|
| `SKILL.md` | The skill body: requirements, goal, workflow, common mistakes |
| `references/doc-structure.md` | Standard document outline, module template and completeness questions |
| `references/desensitize-and-pseudocode.md` | De-identification rules and how to write the pseudocode, with examples |
| `references/quark-drive-recipes.md` | Drive folder conventions, HTML rules, storage commands, diagram rules and known pitfalls |
| `assets/doc-template.html` | Template for each part: auto table of contents, scroll highlighting, code colouring, light / dark themes |
| `scripts/quark_docs.py` | Drive access: `ls` / `pull` / `push [--replace] [--dry-run]` |
| `scripts/collect_identifiers.py` | Collects identifiers defined in the source files read, producing the automatic real-name list |
| `scripts/desensitize_scan.py` | De-identification and pseudocode scan: real names, paths, links, commit ids, non-C# code blocks |
| `scripts/check_html.py` | HTML structure check: closed tags, unescaped angle brackets, duplicate ids, external resources, leftover placeholders |
| `scripts/render_svg.py` | Renders the inline SVG diagrams to PNG with headless Edge / Chrome to check how they look |
