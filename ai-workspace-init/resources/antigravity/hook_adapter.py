"""
@author MitsukiGensei
date 2026/12/01
Antigravity lifecycle hook adapter for shared .claude/hooks and .claude/skills scripts.

Translates Antigravity hook payloads (camelCase: conversationId, hookEventName,
toolCall.{id,name,args}, stepIdx, transcriptPath) into Claude Code hook events
(snake_case: session_id, hook_event_name, tool_name, tool_input, tool_response,
transcript_path), runs the target shared hook script, and converts its exit code,
stdout JSON, and stderr into Antigravity's hook response contract:
  - PreToolUse:    {"decision": "allow" | "deny", "reason": "..."}
                   Advisory context is queued for the next PreInvocation / PostInvocation
                   because PreToolUse in Antigravity does not have an injectSteps field.
  - PostToolUse:   {} (advisory / lint messages queued for the next PostInvocation)
  - SessionStart:  {"injectSteps": [{"systemMessage": ...}]}
  - PreInvocation: {"injectSteps": [{"systemMessage": ...}]}
  - PostInvocation:{"injectSteps": [{"systemMessage": ...}]}
  - Stop:          {"decision": ""} (warnings queued or injected as user_markdown)
"""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent.parent
READ_HOOKS = {"doc-first-gate.py", "autogen-freshness-gate.py", "log-knowledge-read.py"}
VALUE_PARAMS = {"encoding", "tail", "totalcount", "head", "first", "last", "readcount", "delimiter",
                "stream", "filter", "include", "exclude"}
QUEUE_DIR = Path(tempfile.gettempdir()) / "agy-hook-queue"


def _queue_file(session_id):
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(session_id or "default"))[:80]
    return QUEUE_DIR / f"{safe}.json"


def enqueue_messages(session_id, contexts=(), systems=()):
    """Save advisory context / system messages from PreToolUse or PostToolUse to be injected at PostInvocation."""
    if not contexts and not systems:
        return
    path = _queue_file(session_id)
    try:
        QUEUE_DIR.mkdir(parents=True, exist_ok=True)
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"contexts": [], "systems": []}
    except (OSError, ValueError):
        data = {"contexts": [], "systems": []}
    for c in contexts:
        if c and c not in data["contexts"]:
            data["contexts"].append(c)
    for s in systems:
        if s and s not in data["systems"]:
            data["systems"].append(s)
    try:
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def drain_messages(session_id):
    """Pop all queued (contexts, systems) for this session."""
    path = _queue_file(session_id)
    if not path.is_file():
        return [], []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        path.unlink(missing_ok=True)
        return data.get("contexts") or [], data.get("systems") or []
    except (OSError, ValueError):
        return [], []


def make_inject_steps(contexts=(), systems=()):
    """Build Antigravity injectSteps array from model contexts and user-only system messages."""
    steps = []
    if contexts:
        steps.append({"systemMessage": {"systemMessage": "\n".join(dict.fromkeys(contexts))}})
    for msg in dict.fromkeys(systems):
        if msg:
            steps.append({"systemMessage": {"systemMessage": "", "metadata": {"user_markdown": msg}}})
    return steps


def get_content_paths(command):
    """Extract literal file paths from Get-Content calls in PowerShell commands."""
    for match in re.finditer(r"(?im)(?:^|[;\n({=])\s*Get-Content\b([^;|\n)}]*)", command):
        args = match.group(1)
        if any(char in args for char in "$`@"):
            continue
        tokens = re.findall(r'''"[^"]*"|'[^']*'|,|[^\s,'"]+''', args)
        index = 0
        while index < len(tokens):
            token = tokens[index]
            index += 1
            if token.startswith("-") and len(token) > 1:
                if ":" not in token and token[1:].lower() in VALUE_PARAMS:
                    index += 1
                    while index + 1 < len(tokens) and tokens[index] == ",":
                        index += 2
            elif token != ",":
                yield token.strip("'\"")


def structured_patch_for_replacement(content, target, replacement):
    """Build Claude Edit tool_response.structuredPatch from PostToolUse edit_file arguments."""
    if not target or not replacement or replacement not in content:
        return None
    idx = content.find(replacement)
    start_line = content[:idx].count("\n") + 1
    old_lines = ["-" + l for l in target.splitlines()]
    new_lines = ["+" + l for l in replacement.splitlines()]
    return [{"newStart": start_line, "lines": old_lines + new_lines}]


def normalize_events(raw_event, script_name):
    """Convert an Antigravity hook event into one or more Claude Code hook events."""
    event_name = raw_event.get("hookEventName") or raw_event.get("hook_event_name") or ""
    session_id = raw_event.get("conversationId") or raw_event.get("session_id") or "antigravity"
    cwd = raw_event.get("cwd") or str(ROOT)
    transcript = raw_event.get("transcriptPath") or raw_event.get("transcript_path") or ""

    base = {
        "session_id": session_id,
        "cwd": cwd,
        "hook_event_name": event_name,
        "transcript_path": transcript,
    }
    if raw_event.get("agent_id"):
        base["agent_id"] = raw_event["agent_id"]
    if raw_event.get("agent_type"):
        base["agent_type"] = raw_event["agent_type"]

    if event_name not in ("PreToolUse", "PostToolUse"):
        if event_name == "SessionStart":
            base["source"] = raw_event.get("source") or "startup"
        yield base
        return

    tc = raw_event.get("toolCall") or {}
    tool_name = tc.get("name") or raw_event.get("tool_name") or ""
    args = tc.get("args") if isinstance(tc.get("args"), dict) else (raw_event.get("tool_input") or {})
    tool_id = tc.get("id") or raw_event.get("tool_use_id") or ""
    if tool_id:
        base["tool_use_id"] = tool_id

    if tool_name == "edit_file":
        path = args.get("Path") or args.get("file_path") or ""
        target = args.get("Target") if "Target" in args else args.get("old_string", "")
        replacement = args.get("Replacement") if "Replacement" in args else args.get("new_string", "")
        ev = dict(base, tool_name="Edit", tool_input={
            "file_path": str(path),
            "old_string": target,
            "new_string": replacement,
        })
        if event_name == "PostToolUse" and path:
            resolved = (Path(cwd) / path).resolve()
            if resolved.is_file():
                try:
                    content = resolved.read_text(encoding="utf-8", errors="replace")
                    patch = structured_patch_for_replacement(content, target, replacement)
                    if patch:
                        ev["tool_response"] = {"type": "update", "structuredPatch": patch}
                except OSError:
                    pass
        yield ev

    elif tool_name == "write_file":
        path = args.get("Path") or args.get("file_path") or ""
        content = args.get("Content") if "Content" in args else args.get("content", "")
        ev = dict(base, tool_name="Write", tool_input={
            "file_path": str(path),
            "content": content,
        })
        if event_name == "PostToolUse":
            ev["tool_response"] = {"type": "create"}
        yield ev

    elif tool_name == "read_file":
        path = args.get("Path") or args.get("file_path") or ""
        ti = {"file_path": str(path)}
        if args.get("StartLine") is not None:
            ti["offset"] = args["StartLine"]
        if args.get("EndLine") is not None and args.get("StartLine") is not None:
            ti["limit"] = max(1, int(args["EndLine"]) - int(args["StartLine"]) + 1)
        yield dict(base, tool_name="Read", tool_input=ti)

    elif tool_name == "run_command":
        cmd = args.get("CommandLine") if "CommandLine" in args else (args.get("command") or "")
        if script_name in READ_HOOKS:
            # Literal Get-Content in PowerShell counts as Read for knowledge tracking / autogen freshness
            yielded_read = False
            for path in get_content_paths(cmd):
                if not path or any(char in path for char in "*?[]"):
                    continue
                resolved = (Path(cwd) / path).resolve()
                if resolved.is_file():
                    yielded_read = True
                    yield dict(base, tool_name="Read", tool_input={"file_path": str(resolved)})
            if script_name == "doc-first-gate.py":
                yield dict(base, tool_name="Bash", tool_input={"command": cmd})
            elif not yielded_read and script_name != "log-knowledge-read.py":
                yield dict(base, tool_name="Bash", tool_input={"command": cmd})
        else:
            # Other Bash|PowerShell gates (project-specific gates)
            # On Windows Antigravity runs PowerShell by default; pass PowerShell for detached_bg_gate
            mapped_tool = "PowerShell" if script_name == "detached_bg_gate.py" and os.name == "nt" else "Bash"
            yield dict(base, tool_name=mapped_tool, tool_input={"command": cmd})

    elif tool_name == "invoke_subagent":
        sub_type = args.get("TypeName") or args.get("subagent_type") or ""
        yield dict(base, tool_name="Agent", tool_input={
            "subagent_type": sub_type,
            "prompt": args.get("Prompt") or args.get("prompt") or "",
        })

    else:
        yield dict(base, tool_name=tool_name, tool_input=args)


def convert_agy_transcript(agy_transcript_path, temp_dir):
    """Convert Antigravity transcript.jsonl (PLANNER_RESPONSE) to Claude-format assistant jsonl."""
    if not agy_transcript_path or not os.path.isfile(agy_transcript_path):
        return None
    out_path = Path(temp_dir) / "claude_transcript.jsonl"
    records = []
    try:
        with open(agy_transcript_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                ts = obj.get("created_at")
                if obj.get("type") == "USER_INPUT":
                    records.append(json.dumps({
                        "type": "user",
                        "timestamp": ts,
                        "message": {"content": obj.get("content") or ""},
                    }, ensure_ascii=False))
                elif obj.get("type") == "PLANNER_RESPONSE" and obj.get("content"):
                    records.append(json.dumps({
                        "type": "assistant",
                        "timestamp": ts,
                        "message": {"content": obj.get("content") or ""},
                    }, ensure_ascii=False))
        if not records:
            return None
        out_path.write_text("\n".join(records) + "\n", encoding="utf-8")
        return str(out_path)
    except OSError:
        return None


def last_planner_message(agy_transcript_path):
    """Extract the last PLANNER_RESPONSE content from Antigravity's transcript.jsonl."""
    if not agy_transcript_path or not os.path.isfile(agy_transcript_path):
        return ""
    last = ""
    try:
        with open(agy_transcript_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"PLANNER_RESPONSE"' not in line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if obj.get("type") == "PLANNER_RESPONSE" and obj.get("content"):
                    last = obj["content"]
    except OSError:
        pass
    return last


def run_hook(script, event, args=()):
    os.environ["CLAUDE_PROJECT_DIR"] = str(ROOT)
    os.environ["CLAUDE_CWD"] = str(ROOT)
    os.environ["CLAUDE_SESSION_ID"] = str(event.get("session_id") or "antigravity")
    os.environ["PYTHONUTF8"] = "1"
    os.environ["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(script), *args],
        input=json.dumps(event, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=ROOT,
        timeout=120,
    )


def parse_hook_output(result):
    """Extract (blocked, reason, contexts, systems) from a Claude hook subprocess result."""
    blocked = False
    reasons, contexts, systems = [], [], []
    out_text = (result.stdout or "").strip()
    err_text = (result.stderr or "").strip()

    if result.returncode == 2:
        blocked = True
        if err_text:
            reasons.append(err_text)
        elif out_text:
            reasons.append(out_text)
        return blocked, "\n".join(reasons), contexts, systems

    if result.returncode != 0:
        # Non-zero other than 2: fail-open
        return False, "", contexts, systems

    if err_text:
        # Exit 0 stderr (e.g., doom-loop-detect, generate-doc/detect, requirements-shape-linter)
        # Queue as context so the model is informed on the next turn
        contexts.append(err_text)

    if not out_text:
        return False, "", contexts, systems

    try:
        data = json.loads(out_text)
    except ValueError:
        contexts.append(out_text)
        return False, "", contexts, systems

    if not isinstance(data, dict):
        return False, "", contexts, systems

    specific = data.get("hookSpecificOutput") or {}
    if data.get("decision") == "block" or specific.get("permissionDecision") == "deny":
        blocked = True
        r = specific.get("permissionDecisionReason") or data.get("reason") or data.get("systemMessage") or err_text
        if r:
            reasons.append(r)
        return blocked, "\n".join(reasons), contexts, systems

    if specific.get("additionalContext"):
        contexts.append(specific["additionalContext"])
    if data.get("systemMessage"):
        # phase2_gate puts its warning in systemMessage expecting the model to see it
        if "[auto-test gate]" in data["systemMessage"]:
            contexts.append(data["systemMessage"])
        else:
            systems.append(data["systemMessage"])

    return False, "", contexts, systems


def main():
    try:
        raw_bytes = sys.stdin.buffer.read()
        raw_text = raw_bytes.decode("utf-8-sig", errors="replace").strip()
        raw_event = json.loads(raw_text) if raw_text else {}
    except Exception:
        print("{}")
        return 0

    event_name = raw_event.get("hookEventName") or raw_event.get("hook_event_name") or ""
    session_id = raw_event.get("conversationId") or raw_event.get("session_id") or "antigravity"

    # Special command "--flush-queue": used by PostInvocation / PreInvocation to flush queued messages
    if len(sys.argv) > 1 and sys.argv[1] == "--flush-queue":
        contexts, systems = drain_messages(session_id)
        steps = make_inject_steps(contexts, systems)
        if steps:
            print(json.dumps({"injectSteps": steps}, ensure_ascii=False))
        else:
            print("{}")
        return 0

    if len(sys.argv) < 2:
        print(json.dumps({"decision": "allow"} if event_name == "PreToolUse" else {}))
        return 0

    script = (ROOT / sys.argv[1]).resolve()
    if not script.is_relative_to(ROOT / ".claude") or not script.is_file():
        print(json.dumps({"decision": "allow"} if event_name == "PreToolUse" else {}))
        return 0

    all_contexts, all_systems = [], []
    with tempfile.TemporaryDirectory(prefix="agy-hook-") as temp:
        agy_tp = raw_event.get("transcriptPath") or raw_event.get("transcript_path") or ""
        if event_name == "Stop":
            converted = convert_agy_transcript(agy_tp, temp)
            if converted:
                raw_event = dict(raw_event, transcript_path=converted, transcriptPath=converted)
            if script.name == "review-receipt.py":
                raw_event = dict(raw_event, last_assistant_message=last_planner_message(agy_tp))

        for normalized in normalize_events(raw_event, script.name):
            if event_name == "Stop" and raw_event.get("last_assistant_message"):
                normalized["last_assistant_message"] = raw_event["last_assistant_message"]
            try:
                result = run_hook(script, normalized, sys.argv[2:])
            except Exception:
                continue

            if event_name == "PostToolUse" and result.returncode == 2:
                # In PostToolUse, exit 2 (e.g., lua-lint) means "report lint error to model", not block pre-execution
                err_msg = (result.stderr or result.stdout or "").strip()
                if err_msg:
                    all_contexts.append(err_msg)
                continue

            blocked, reason, contexts, systems = parse_hook_output(result)
            all_contexts.extend(contexts)
            all_systems.extend(systems)
            if blocked and event_name == "PreToolUse":
                print(json.dumps({"decision": "deny", "reason": reason or f"Blocked by {script.name}"}, ensure_ascii=False))
                return 0

    if event_name == "PreToolUse":
        enqueue_messages(session_id, all_contexts, all_systems)
        print(json.dumps({"decision": "allow"}, ensure_ascii=False))
    elif event_name == "PostToolUse":
        enqueue_messages(session_id, all_contexts, all_systems)
        print("{}")
    elif event_name in ("SessionStart", "PreInvocation", "PostInvocation"):
        q_ctx, q_sys = drain_messages(session_id)
        steps = make_inject_steps(q_ctx + all_contexts, q_sys + all_systems)
        if steps:
            print(json.dumps({"injectSteps": steps}, ensure_ascii=False))
        else:
            print("{}")
    elif event_name == "Stop":
        enqueue_messages(session_id, all_contexts, all_systems)
        print(json.dumps({"decision": ""}, ensure_ascii=False))
    else:
        print("{}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
