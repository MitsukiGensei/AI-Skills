"""
@author MitsukiGensei
date 2026/12/01
Antigravity 项目适配生成脚本：从 .claude/settings.json 生成 .agent/hooks.json 与 .agents/hooks.json，
并维护 .agent/skills → .claude/skills 的 junction。

用法：
  python -X utf8 .agent/setup.py               生成 .agent/hooks.json 与 .agents/hooks.json
  python -X utf8 .agent/setup.py --check       只比对生成结果与磁盘文件，不一致时退出码为 1
  python -X utf8 .agent/setup.py --link-skills 顺带建立 .agent/skills → .claude/skills 的 junction
"""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parent.parent
# Antigravity 在 Windows 上通过 cmd /c 执行 hook，在 macOS / Linux 上通过 sh -c 执行。
# 使用双引号包裹 python -c，内部只用单引号，保证在 cmd.exe 与 POSIX sh 下都能原样执行，
# 且不包含任何个人绝对路径。
ADAPTER = ('python -X utf8 -c "from pathlib import Path; import runpy; '
           "p=next(p for p in [Path.cwd(),*Path.cwd().parents] "
           "if (p/'.agent/hook_adapter.py').is_file()); "
           "runpy.run_path(str(p/'.agent/hook_adapter.py'),run_name='__main__')\"")
PS1_SCRIPT_MAP = {".claude/hooks/review-swarm-session.ps1": ".claude/hooks/review-swarm-session.py"}
READ_HOOKS = {"doc-first-gate.py", "autogen-freshness-gate.py", "log-knowledge-read.py"}
PROJECT_DIR = r"\$(?:CLAUDE_PROJECT_DIR|\{CLAUDE_PROJECT_DIR\})"
TOOL_MAP = {
    "Edit": "edit_file",
    "MultiEdit": "edit_file",
    "Write": "write_file",
    "Read": "read_file",
    "Grep": "run_command",
    "Glob": "run_command",
    "Bash": "run_command",
    "PowerShell": "run_command",
    "Agent": "invoke_subagent",
}


def to_crlf(text):
    return text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8")


def write_text(path, text):
    data = to_crlf(text)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    actual = path.read_bytes()
    actual.decode("utf-8")
    assert not actual.startswith(b"\xef\xbb\xbf")
    assert actual.count(b"\n") == actual.count(b"\r\n") and b"\r" not in actual.replace(b"\r\n", b"")


def launch(script, args=""):
    tail = f' "{script}"{args}'
    return {"type": "command", "command": ADAPTER + tail, "timeout": 180}


def handler_command(handler):
    parts = [handler["command"]]
    if handler.get("args"):
        if re.search(r"[\s\"']", handler["command"]):
            raise ValueError("exec hook command must be a single executable: " + handler["command"])
        if any(re.search(r"\$CLAUDE_PROJECT_DIR", arg) for arg in handler["args"]):
            raise ValueError("exec hook args must use ${CLAUDE_PROJECT_DIR}: " + json.dumps(handler["args"]))
    for arg in handler.get("args") or []:
        parts.append(f'"{arg}"' if re.search(r"\s|CLAUDE_PROJECT_DIR", arg) else arg)
    return " ".join(parts)


def map_matcher(matcher, extra=None):
    tools = [t for t in matcher.split("|") if t]
    if extra:
        for t in extra.split("|"):
            if t and t not in tools:
                tools.append(t)
    mapped = list(dict.fromkeys(TOOL_MAP.get(t, t) for t in tools))
    return "|".join(mapped)


def build_hooks(source):
    spec = {
        "enabled": True,
        "SessionStart": [],
        "PreInvocation": [
            launch("--flush-queue"),
        ],
        "PostInvocation": [
            launch("--flush-queue"),
        ],
        "PreToolUse": [],
        "PostToolUse": [],
        "Stop": [],
    }
    for event, groups in source.get("hooks", {}).items():
        if event not in ("PreToolUse", "PostToolUse", "Stop", "SessionStart"):
            # SubagentStop / PreCompact are not native Antigravity hook events
            continue
        for group in groups:
            handlers = []
            raw_matcher = group.get("matcher", "")
            extra_matcher = None
            for handler in group.get("hooks", []):
                command = handler_command(handler)
                ps1 = re.fullmatch(r'powershell\.exe .*-File "' + PROJECT_DIR + r'/(\.claude/hooks/[^"\r\n]+\.ps1)"', command)
                if ps1:
                    py_script = PS1_SCRIPT_MAP.get(ps1.group(1))
                    if not py_script or not (ROOT / py_script).is_file():
                        raise FileNotFoundError(ps1.group(1))
                    generated = launch(py_script)
                else:
                    match = re.fullmatch(r'pythonw? "' + PROJECT_DIR + r'/(\.claude/[^"\r\n]+\.py)"(.*)', command)
                    if not match:
                        raise ValueError("Unsupported shared hook command: " + command)
                    script, args = match.groups()
                    if not (ROOT / script).is_file():
                        raise FileNotFoundError(script)
                    generated = launch(script, args)
                    if Path(script).name in READ_HOOKS and raw_matcher:
                        extra_matcher = "Bash"
                if generated not in handlers:
                    handlers.append(generated)
            if not handlers:
                continue
            if event in ("PreToolUse", "PostToolUse"):
                spec[event].append({
                    "matcher": map_matcher(raw_matcher or "*", extra_matcher),
                    "hooks": handlers,
                })
            else:
                for h in handlers:
                    if h not in spec[event]:
                        spec[event].append(h)

    # auto-test phase2 entry prerequisite check (same as .codex/setup.py)
    if (ROOT / ".claude/skills/auto-test/scripts/phase2_gate.py").is_file():
        spec["PreToolUse"].append({
            "matcher": "run_command",
            "hooks": [launch(".claude/skills/auto-test/scripts/phase2_gate.py")],
        })
    return {"project-claude-hooks": spec}


def outputs():
    source = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
    content = json.dumps(build_hooks(source), ensure_ascii=False, indent=2) + "\n"
    return {
        ROOT / ".agent/hooks.json": content,
    }


def generate(check=False):
    stale = []
    for path, text in outputs().items():
        if check:
            if not path.is_file() or path.read_bytes() != to_crlf(text):
                stale.append(path.relative_to(ROOT).as_posix())
        else:
            write_text(path, text)
    if check:
        for name in stale:
            print("Stale: " + name)
        print("Antigravity config is up to date." if not stale else "Run: python -X utf8 .agent/setup.py")
    return not stale


def link_skills(root=ROOT):
    """Ensure .agent/skills is a junction pointing to .claude/skills."""
    source = (root / ".claude/skills").resolve()
    target = root / ".agent/skills"
    target.parent.mkdir(parents=True, exist_ok=True)
    if os.path.isjunction(target) or target.is_symlink():
        if target.resolve() == source:
            print("Skills already linked: .agent/skills -> .claude/skills")
            return
    if target.exists():
        raise RuntimeError(f"{target} exists and does not point to {source}; remove it first")
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(source), str(target))
    else:
        os.symlink(source, target, target_is_directory=True)
    print("Linked .agent/skills -> .claude/skills; restart Antigravity sessions to load skills.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--link-skills", action="store_true")
    parser.add_argument("--check", action="store_true", help="只比对生成结果与磁盘文件，不一致时退出码为 1")
    args = parser.parse_args()
    if args.check:
        sys.exit(0 if generate(check=True) else 1)
    generate()
    if args.link_skills:
        link_skills()
