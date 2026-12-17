"""
@author MitsukiGensei
date 2026/10/30
ai_init.py 沙盒自测：AI_INIT_HOME 指向临时目录当作用户目录，不碰真实的 ~/.claude、~/.codex 与 P4。
用法：python -X utf8 selftest.py
"""

import _winapi
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


def remove_sandbox(root):
    """先拆链接再删目录，避免顺着 junction 删到目标。"""
    if not root.exists():
        return
    for p in sorted(root.rglob("*"), key=lambda x: len(x.parts), reverse=True):
        if p.is_junction():
            p.rmdir()
    shutil.rmtree(root)


def build_sandbox(root):
    """假用户目录 + 假项目：实体 memory（新增 / 相同 / 冲突）、已有共享库、旧版 Codex 块、Codex 原生记忆。"""
    remove_sandbox(root)
    home, proj, other = root / "home", root / "proj", root / "other-ws"
    for d in (proj / ".claude/skills/s1", proj / ".agents/skills", other, home / ".claude/skills/u1", home / ".gemini"):
        d.mkdir(parents=True)
    (proj / "CLAUDE.md").write_text("# proj\n", encoding="utf-8")
    (proj / ".claude/skills/s1/SKILL.md").write_text("---\nname: s1\n---\n", encoding="utf-8")
    (proj / "AGENTS.md").write_text("<!-- OPENSPEC:START -->\nspec\n<!-- OPENSPEC:END -->\n\n## local\nkeep me\n", encoding="utf-8")
    _winapi.CreateJunction(str(proj / ".claude/skills/s1"), str(proj / ".agents/skills/old-s1"))
    (proj / ".codex").mkdir()
    (proj / ".codex/setup.py").write_text(
        "import sys\nif '--check' in sys.argv:\n    print('Stale: .codex/hooks.json')\n    sys.exit(1)\n"
        "open('.codex/hooks.json','w').write('{}')\nprint('generated')\n", encoding="utf-8")

    # .claude 里的其他资产：规则（常驻 + 按路径）、子代理、命令、workflow、hooks（python / ps1 / 无法转换的命令）、MCP
    claude = proj / ".claude"
    for d in ("rules", "agents", "commands", "workflows", "hooks"):
        (claude / d).mkdir()
    (claude / "rules/always.md").write_text("# 常驻规则 A\n", encoding="utf-8")
    (claude / "rules/lua.md").write_text("---\npaths:\n  - \"Binary/**/*.lua\"\n---\n# Lua 规则\n", encoding="utf-8")
    (claude / "agents/reviewer.md").write_text("---\nname: reviewer\ndescription: 审代码的子代理\n---\nbody\n", encoding="utf-8")
    (claude / "commands/learn.md").write_text("---\ndescription: 从会话提炼经验\n---\nbody\n", encoding="utf-8")
    (claude / "workflows/audit.js").write_text("export const meta = { name: 'audit', description: '全量审计' }\n", encoding="utf-8")
    (claude / "hooks/mark.py").write_text(
        "import os, sys, json\nfrom pathlib import Path\ndata = json.load(sys.stdin)\n"
        "Path(os.environ['CLAUDE_PROJECT_DIR'], 'hook-ran.txt').write_text(data['tool_name'] + '|' + ' '.join(sys.argv[1:]) + '|' + os.getcwd())\n",
        encoding="utf-8")
    (claude / "hooks/s.ps1").write_text("exit 0\n", encoding="utf-8")
    (claude / "hooks/review-swarm-session.ps1").write_text("exit 0\n", encoding="utf-8")
    (claude / "hooks/review-swarm-session.py").write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
    (claude / "settings.json").write_text(json.dumps({"hooks": {
        "PostToolUse": [{"matcher": "Edit|Write", "hooks": [{"type": "command", "command": 'pythonw "$CLAUDE_PROJECT_DIR/.claude/hooks/mark.py" check'}]}],
        "SessionStart": [{"matcher": "startup", "hooks": [{"type": "command", "command": 'powershell.exe -NoProfile -File "$CLAUDE_PROJECT_DIR/.claude/hooks/s.ps1"'}]}],
        "Stop": [{"hooks": [{"type": "command", "command": "node some-inline-thing.js"}]}]}}), encoding="utf-8")
    (proj / ".mcp.json").write_text(json.dumps({"mcpServers": {"vda": {"command": "node", "args": ["x.js"]}}}), encoding="utf-8")
    (proj / "Binary/sub").mkdir(parents=True)


    def slug(p):
        return re.sub(r"[^A-Za-z0-9]", "-", str(p))


    # 本项目的 Claude memory：实体目录，含新增 / 相同 / 冲突三类
    mem = home / ".claude/projects" / slug(proj) / "memory"
    mem.mkdir(parents=True)
    (mem / "MEMORY.md").write_text("# idx\n- [A](a.md) — new one\n- [Same](same.md) — same\n- [C](conflict.md) — conflict\n", encoding="utf-8")
    (mem / "a.md").write_text("---\nname: a\n---\nA body\n", encoding="utf-8")
    (mem / "same.md").write_text("same body\r\n", encoding="utf-8")
    (mem / "conflict.md").write_text("project version\n", encoding="utf-8")
    (mem.parent / "s.jsonl").write_text(json.dumps({"cwd": str(proj)}) + "\n", encoding="utf-8")

    # 已有共享库 demo
    lib = home / ".claude/shared-memory/demo"
    lib.mkdir(parents=True)
    (lib / "MEMORY.md").write_text("# Memory Index\n- [Same](same.md) — same\n- [C](conflict.md) — c\n- [Old](old.md) — old\n", encoding="utf-8")
    (lib / "same.md").write_text("same body\n", encoding="utf-8")
    (lib / "conflict.md").write_text("library version\n", encoding="utf-8")
    (lib / "old.md").write_text("old\n", encoding="utf-8")
    (lib / "orphan.md").write_text("orphan\n", encoding="utf-8")

    # 另一个已接入的工作区（用于从会话记录还原路径）
    omem = home / ".claude/projects" / slug(other)
    omem.mkdir(parents=True)
    _winapi.CreateJunction(str(lib), str(omem / "memory"))
    (omem / "x.jsonl").write_text(json.dumps({"cwd": str(other)}) + "\n", encoding="utf-8")

    # Codex：旧的 demo 块 + 无关块，CRLF
    codex = home / ".codex"
    (codex / "memories/extensions/ad_hoc/notes").mkdir(parents=True)
    (codex / "AGENTS.md").write_bytes(
        "# mine\r\n<!-- demo-shared-memory:begin -->\r\nold demo\r\n<!-- demo-shared-memory:end -->\r\n"
        "<!-- zz-shared-memory:begin -->\r\nkeep\r\n<!-- zz-shared-memory:end -->\r\n".encode("utf-8"))
    (codex / "memories/MEMORY.md").write_text(
        f"# Task Group: Proj work\napplies_to: cwd={proj}; reuse\nbody1\n\n"
        "# Task Group: Elsewhere\napplies_to: cwd=D:\\elsewhere\\x; reuse\nbody2\n", encoding="utf-8")
    (codex / "memories/extensions/ad_hoc/notes/n1.md").write_text("# note one\nno cwd here\n", encoding="utf-8")



S = Path(__file__).resolve().parent / "ai_init.py"
AGENTS = S.parent.parent / "agents.json"
T = Path(tempfile.gettempdir()).resolve() / "ai-workspace-init-selftest"
build_sandbox(T)
os.environ["AI_INIT_HOME"] = str(T / "home")
for _v in ("CLAUDECODE", "CODEX_SESSION_ID", "CODEX_SANDBOX", "CODEX_CI", "CODEX_MANAGED_PACKAGE_ROOT",
           "GEMINI_CLI", "CURSOR_AGENT", "COPILOT_CLI", "OPENCODE", "ANTIGRAVITY_AGENT", "CLAUDE_PROJECT_DIR"):
    os.environ.pop(_v, None)
fails = []


def run(*args, expect=0, show=True, extra_env=None):
    saved = {}
    for k, v in (extra_env or {}).items():
        saved[k] = os.environ.get(k)
        os.environ[k] = v
    try:
        r = subprocess.run([sys.executable, "-X", "utf8", str(S), *args], cwd=T / "proj",
                           capture_output=True, text=True, encoding="utf-8")
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    out = r.stdout + r.stderr
    if show:
        print(f"\n$ {' '.join(args)}  (rc={r.returncode})\n{out}")
    if expect is not None and r.returncode != expect:
        fails.append(f"{args} rc={r.returncode} expected {expect}")
    return out


def check(cond, msg):
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


out = run("apply", "--agent", "codex", "--key", "demo", show=False)
check("[DONE] Codex skills：建 junction .agents/skills/_claude" in out, "codex skill junction created")
check(".codex/config.toml 缺 .mcp.json 里的 MCP 服务 vda" in out, "codex MCP drift reported")
agents_md = (T / "proj/AGENTS.md").read_text(encoding="utf-8")
check("| Codex | `AGENTS.md` | 链接 `.agents/skills/_claude` | 生成（`.codex/setup.py`） |" in agents_md, "matrix row for codex")
for needle, msg in [("`.claude/rules/always.md`：常驻规则 A", "resident rule routed"),
                    ("`.claude/rules/lua.md`：路径 `Binary/**/*.lua`", "path-scoped rule routed"),
                    ("`.claude/agents/reviewer.md`：审代码的子代理", "agent routed"),
                    ("`/learn`：从会话提炼经验", "command routed"),
                    ("`.claude/workflows/audit.js`：全量审计", "workflow routed"),
                    ("PostToolUse（Edit|Write）：mark", "hooks listed"),
                    ("`vda`", "mcp listed")]:
    check(needle in agents_md, msg)
check(len([l for l in out.splitlines() if re.match(r"\s+\d+\. ", l) and "conflicts" in l]) == 1, "conflict todo reported once")
reg = (T / "home/.claude/shared-memory/registry.json").read_text(encoding="utf-8")
check("other-ws" in reg, "workspace discovered from session log")

out = run("apply", "--agent", "codex", "--key", "demo")
check("[DONE]" not in out, "second apply is idempotent (no DONE lines)")

out = run("check", "--agent", "codex", "--key", "demo", expect=1, show=False)
check("[PLAN]" not in out, "check after apply has nothing to plan")

out = run("import-candidates", "--key", "demo")
ids = re.findall(r"^  ([0-9a-f]{10})  \[(\w+)/(\w+)\]", out, re.M)
check(len(ids) == 2 and {k for _, k, _ in ids} == {"memory", "note"}, "two candidates: matched task group + scope-less note")
check("Elsewhere" not in out, "task group from other workspace filtered out")
shown = run("import-candidates", "--key", "demo", "--show", ids[0][0], show=False)
check("body1" in shown or "no cwd" in shown, "--show prints full text")
run("mark-imported", "--key", "demo", ids[0][0], "--note", "test")
out = run("import-candidates", "--key", "demo", show=False)
check(ids[0][0] not in out and ids[1][0] in out, "marked item no longer listed")

backup = AGENTS.read_bytes()
try:
    out = run("register-agent", "zcode", "--label", "ZCode", "--home", "~/.zcode", "--skill-link", ".zcode/skills",
              "--asset", "rules=link:.zcode/rules", "--asset", "commands=link:.zcode/commands",
              "--asset", "hooks=claude-hooks:.zcode/settings.json", "--asset", "mcp=json-key:.zcode/settings.json#mcpServers",
              "--tool-map", "Edit=edit_file", "--event-map", "SessionStart=",
              "--user-skill-link", "~/.zcode/skills", "--user-entry", "~/.zcode/AGENTS.md", "--env", "ZCODE_SESSION",
              "--conflict-dir", ".zcode")
    check("已登记 zcode" in out, "register-agent writes entry")
    run("register-agent", "bad", "--home", "C:/abs", expect=1)
    run("register-agent", "bad", "--home", "~/.bad", "--asset", "hooks=link:.bad/hooks", expect=1, show=False)
    (T / "home/.zcode").mkdir()
    out = run("apply", "--agent", "zcode", "--key", "demo")
    check((T / "proj/.zcode/skills").is_junction(), "zcode project skill junction")
    check((T / "proj/.zcode/rules").is_junction() and (T / "proj/.zcode/commands").is_junction(), "zcode rules/commands junctions")
    zset = json.loads((T / "proj/.zcode/settings.json").read_text(encoding="utf-8"))
    check(set(zset) == {"hooks", "mcpServers"} and "vda" in zset["mcpServers"], "zcode settings has hooks + MCP")
    check(zset["hooks"]["PostToolUse"][0]["matcher"] == "edit_file|Write" and "SessionStart" not in zset["hooks"],
          "tool_map / event_map applied")
    check("跳过 1 条无法转换的命令" in out and "没有 SessionStart 事件" in out, "unconvertible command + dropped event reported")
    # 真跑一次 hook 桥命令：从子目录出发，应找到项目根、补 CLAUDE_PROJECT_DIR、把 stdin 原样交给原脚本
    # 命令固定是 python -X utf8 -c "<代码>"：取出代码按参数列表直接调用，不经 shell
    bridge = zset["hooks"]["PostToolUse"][0]["hooks"][0]["command"]
    prefix = 'python -X utf8 -c "'
    check(bridge.startswith(prefix) and bridge.endswith('"'), "hook bridge command has the expected python -c form")
    code = bridge[len(prefix):-1]
    subprocess.run([sys.executable, "-X", "utf8", "-c", code], cwd=T / "proj/Binary/sub",
                   input='{"tool_name": "edit_file"}', text=True, check=True)
    ran = (T / "proj/hook-ran.txt").read_text(encoding="utf-8") if (T / "proj/hook-ran.txt").is_file() else ""
    check(ran.startswith("edit_file|check|") and Path(ran.split("|")[2]).resolve() == (T / "proj").resolve(),
          f"hook bridge runs original script from project root ({ran})")
    out = run("apply", "--agent", "zcode", "--key", "demo", show=False)
    check("[DONE]" not in out, "zcode re-apply idempotent")
    check((T / "home/.zcode/skills").is_junction(), "zcode user skill junction")
    check((T / "home/.zcode/shared-memory/demo").is_junction(), "zcode memory junction")
    zentry = (T / "home/.zcode/AGENTS.md").read_text(encoding="utf-8")
    check("<!-- shared-memory:begin -->" in zentry and ".zcode/shared-memory/demo/MEMORY.md" in zentry, "zcode user entry block")
    agents_md = (T / "proj/AGENTS.md").read_text(encoding="utf-8")
    check("| ZCode | `AGENTS.md` | 链接 `.zcode/skills` | 链接 `.zcode/rules` | 自读 | 链接 `.zcode/commands` | 自读 | "
          "hook 桥 `.zcode/settings.json` | 同步到 `.zcode/settings.json` |" in agents_md, "project table lists ZCode")
    out = run("plan", "--key", "demo", extra_env={"ZCODE_SESSION": "1"}, show=False)
    check("按环境变量识别发起工具：zcode" in out, "auto-detect via registered env var")
finally:
    AGENTS.write_bytes(backup)

# 换回不含 zcode 的清单再跑：表里的 ZCode 行应保留，不被删掉
out = run("apply", "--agent", "codex", "--key", "demo", show=False)
agents_md = (T / "proj/AGENTS.md").read_text(encoding="utf-8")
check("| ZCode |" in agents_md and agents_md.count("| Codex |") == 1, "rows from other machines are kept, no duplicates")

# 整目录 junction（H: 旧做法）应被检出
shutil.rmtree(T / "proj/.codex")
_winapi.CreateJunction(str(T / "proj/.claude"), str(T / "proj/.codex"))
out = run("check", "--agent", "codex", "--key", "demo", expect=1, show=False)
check(".codex 整个是指向" in out, "whole-dir .codex -> .claude junction is flagged")
os.rmdir(T / "proj/.codex")

# ---- 两级索引：demo 库没有可当主题的分组（只有前言行 + 合并留下的「待归类」段）→ 建默认主题，条目进待归类且保留原钩子
lib = T / "home/.claude/shared-memory/demo"
out = run("memory-index", "--key", "demo", "--migrate", show=False)
level1 = (lib / "MEMORY.md").read_text(encoding="utf-8")
check((lib / "decisions/_index.md").is_file() and "## 待归类" in level1 and "[Old](old.md) — old" in level1,
      "flat lib without sections: default topics + inbox keeps hand-written lines")
check(any((T / "home/.claude/shared-memory/.backup").iterdir()), "migration backup taken")

# ---- 有分组的扁平库：按映射迁移、常驻主题进一级、跨分组链接改成相对路径
flat = T / "home/.claude/shared-memory/flat2"
flat.mkdir()
for name, body in [("rule-a.md", "rule a"), ("tool-a.md", "tool a"), ("shared.md", "shared"), ("orphan2.md", "orphan")]:
    (flat / name).write_text(f"---\nname: {name[:-3]}\ndescription: {body} 说明\n---\n{body}\n", encoding="utf-8")
(flat / "MEMORY.md").write_text("# idx\n## 用户裁决\n- [规则A](rule-a.md) — 钩子A\n- [共享](shared.md) — 钩子S\n"
                                "## 工具\n- [工具A](tool-a.md) — 钩子T\n- 同系列：[共享](shared.md) [工具A](tool-a.md)\n", encoding="utf-8")
(T / "map.json").write_text(json.dumps({"用户裁决": {"dir": "decisions", "title": "用户裁决", "when": "总是适用", "pinned": True},
                                        "工具": {"dir": "tools", "title": "工具", "when": "用工具时"}}, ensure_ascii=False), encoding="utf-8")
out = run("memory-index", "--key", "flat2", "--migrate", "--map", str(T / "map.json"))
level1 = (flat / "MEMORY.md").read_text(encoding="utf-8")
tools = (flat / "tools/_index.md").read_text(encoding="utf-8")
check((flat / "decisions/rule-a.md").is_file() and (flat / "tools/tool-a.md").is_file() and (flat / "decisions/shared.md").is_file(),
      "entries moved into topic folders")
check("- [规则A](decisions/rule-a.md) — 钩子A" in level1 and "[工具](tools/_index.md) | 用工具时 | 1 |" in level1,
      "pinned lines in level 1, other topics as table rows")
check("[共享](../decisions/shared.md) [工具A](tool-a.md)" in tools, "cross-topic link rewritten relative to topic folder")
check("orphan2" in level1 and "## 待归类" in level1, "never-indexed entry listed under 待归类")
# 往两级库合并另一个工作区的实体 memory：按文件名在整库里查同名
mem2 = T / "home/.claude/projects/proj2/memory"
mem2.mkdir(parents=True)
(mem2 / "tool-a.md").write_text("different tool a\n", encoding="utf-8")
(mem2 / "brand-new.md").write_text("---\nname: brand-new\ndescription: 新条目\n---\nn\n", encoding="utf-8")
(mem2 / "MEMORY.md").write_text("- [全新](brand-new.md) — 钩子N\n", encoding="utf-8")
out = run("apply", "--agent", "claude", "--key", "flat2", "--claude-memory-dir", str(mem2), show=False)
level1 = (flat / "MEMORY.md").read_text(encoding="utf-8")
check("冲突 1" in out and (flat / "brand-new.md").is_file() and "[全新](brand-new.md) — 钩子N" in level1,
      "merge into two-level lib: conflict by filename, new entry to inbox with its line")
check(mem2.is_junction(), "claude memory linked after merge")

out = run("plan", "--agent", "nosuch", "--key", "demo", expect=1, show=False)
check("register-agent" in out, "unknown agent points to register-agent")

# ---- Antigravity 模板自动部署与 hook 适配器验证
(T / "home/.gemini/antigravity-cli").mkdir(parents=True, exist_ok=True)
(T / "proj/.claude/settings.json").write_text(json.dumps({"hooks": {
    "PostToolUse": [{"matcher": "Edit|Write", "hooks": [{"type": "command", "command": 'pythonw "$CLAUDE_PROJECT_DIR/.claude/hooks/mark.py" check'}]}],
    "SessionStart": [{"matcher": "startup", "hooks": [{"type": "command", "command": 'powershell.exe -NoProfile -File "$CLAUDE_PROJECT_DIR/.claude/hooks/review-swarm-session.ps1"'}]}]}}), encoding="utf-8")
out = run("apply", "--agent", "antigravity", "--key", "demo", show=False)
check((T / "proj/.agent/skills").is_junction(), "antigravity .agent/skills junction created")
check((T / "proj/.agent/setup.py").is_file() and (T / "proj/.agent/hook_adapter.py").is_file() and (T / "proj/.agent/hooks.json").is_file(),
      "antigravity generator templates seeded and .agent/hooks.json generated")
agy_hooks = json.loads((T / "proj/.agent/hooks.json").read_text(encoding="utf-8"))["project-claude-hooks"]
agy_cmd = agy_hooks["PostToolUse"][0]["hooks"][0]["command"]
agy_code = agy_cmd[len('python -X utf8 -c "'):agy_cmd.rfind('" "')]
(T / "proj/hook-ran.txt").unlink(missing_ok=True)
subprocess.run([sys.executable, "-X", "utf8", "-c", agy_code, ".claude/hooks/mark.py", "check"],
               cwd=T / "proj/Binary/sub",
               input='{"conversationId":"s1","hookEventName":"PostToolUse","toolCall":{"id":"1","name":"edit_file","args":{"Path":"a.lua","Target":"x","Replacement":"y"}}}',
               text=True, check=True)
agy_ran = (T / "proj/hook-ran.txt").read_text(encoding="utf-8") if (T / "proj/hook-ran.txt").is_file() else ""
check(agy_ran.startswith("Edit|check|"), f"antigravity hook_adapter maps edit_file->Edit and runs script ({agy_ran})")

# ---- 多工作区：workspaces 判 P4、--all 在非 P4 项目里拒绝、--workspace 带上另一个工作区
out = run("workspaces", show=False)
check("P4：否" in out, "workspaces reports non-P4 project")
out = run("plan", "--agent", "codex", "--key", "demo", "--all", expect=1, show=False)
check("--workspace" in out and "不是 P4 工作区" in out, "--all refused outside a P4 workspace, points to --workspace")
proj_b = T / "proj-b"
(proj_b / ".claude/skills/s1").mkdir(parents=True)
(proj_b / "CLAUDE.md").write_text("# proj-b\n", encoding="utf-8")
(proj_b / ".claude/skills/s1/SKILL.md").write_text("---\nname: s1\n---\n", encoding="utf-8")
out = run("apply", "--agent", "codex", "--key", "demo", "--workspace", str(proj_b))
check("===== 当前工作区" in out and "小结：2 个工作区" in out, "multi-workspace report has sections and a workspace count")
check((proj_b / ".agents/skills/_claude").is_junction(), "second workspace gets its own skill junction")
check("<!-- ai-links:begin -->" in (proj_b / "AGENTS.md").read_text(encoding="utf-8"), "non-P4 second workspace gets its entry block")
check((T / "home/.claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(proj_b)) / "memory").is_junction(),
      "second workspace's Claude memory linked to the shared library")
check("proj-b" in (T / "home/.claude/shared-memory/registry.json").read_text(encoding="utf-8"), "second workspace registered")
out = run("apply", "--agent", "codex", "--key", "demo", "--workspace", str(proj_b), show=False)
check("[DONE]" not in out, "multi-workspace re-apply idempotent")

# ---- 其他 P4 工作区的受控文件只报告不写（local_only）：用假的 P4 信息直接驱动 ProjectWriter，不连 server
sys.path.insert(0, str(S.parent))
import ai_init  # noqa: E402  AI_INIT_HOME 已指向沙盒
rep = ai_init.Report(False)
writer = ai_init.ProjectWriter(proj_b, {"unicode": False, "client": "x", "user": "u", "root": str(proj_b)}, False, rep, None, "d",
                               local_only=True, foreign="//streams/other")
before = (proj_b / "AGENTS.md").read_bytes()
try:
    writer.write(proj_b / "AGENTS.md", "changed\n", "test")
    deferred = None
except ai_init.Deferred as exc:
    deferred = exc
    ai_init.unwritten(rep, "AGENTS.md", exc)
check(deferred is not None and deferred.kind == "foreign" and (proj_b / "AGENTS.md").read_bytes() == before,
      "controlled file in another P4 workspace is deferred, not written")
check(rep.deferred == 1 and rep.problems == 0 and rep.lines[0].startswith("[SYNC] AGENTS.md"), "deferral reported as [SYNC], not as a problem")

for f in ["proj/AGENTS.md", "proj-b/AGENTS.md", "home/.codex/AGENTS.md", "home/.zcode/AGENTS.md", "home/.gemini/config/AGENTS.md"]:
    b = (T / f).read_bytes()
    check(not b.startswith(b"\xef\xbb\xbf") and b.count(b"\n") == b.count(b"\r\n"), f"{f} UTF-8 no BOM, CRLF only")
check(AGENTS.read_bytes() == backup, "agents.json restored")
print("\nRESULT:", "ALL PASS" if not fails else f"{len(fails)} FAIL: {fails}")

remove_sandbox(T)
sys.exit(1 if fails else 0)
