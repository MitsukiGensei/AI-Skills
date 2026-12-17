"""
@author MitsukiGensei
date 2026/12/01
Antigravity hook_adapter.py 与 setup.py 单元测试。
用法：python -X utf8 -m unittest discover -s .agent/tests -v
"""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("agy_hook_adapter", PROJECT / ".agent/hook_adapter.py")
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)


class AgyAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="agy-adapter-test-")
        self.root = Path(self.temp.name).resolve()
        self.old_root = adapter.ROOT
        adapter.ROOT = self.root
        self.session_id = "agy-test-session-12345678"
        adapter.drain_messages(self.session_id)

    def tearDown(self):
        adapter.drain_messages(self.session_id)
        adapter.ROOT = self.old_root
        self.temp.cleanup()

    def write(self, path, content):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def agy_tool_event(self, tool_name, args, phase="PreToolUse"):
        return {
            "conversationId": self.session_id,
            "cwd": str(self.root),
            "hookEventName": phase,
            "stepIdx": 1,
            "toolCall": {
                "id": "call_01",
                "name": tool_name,
                "args": args,
            },
        }

    def test_edit_file_normalization_and_structured_patch(self):
        target = self.write("m.lua", "local a = 1\nlocal b = 20\nlocal bb = 21\nlocal c = 3\n")
        pre = list(adapter.normalize_events(self.agy_tool_event("edit_file", {
            "Path": str(target),
            "Target": "local b = 2",
            "Replacement": "local b = 20\nlocal bb = 21",
        }, "PreToolUse"), "lint.py"))
        self.assertEqual(len(pre), 1)
        self.assertEqual(pre[0]["tool_name"], "Edit")
        self.assertEqual(pre[0]["tool_input"]["old_string"], "local b = 2")
        self.assertEqual(pre[0]["tool_input"]["new_string"], "local b = 20\nlocal bb = 21")

        post = list(adapter.normalize_events(self.agy_tool_event("edit_file", {
            "Path": str(target),
            "Target": "local b = 2",
            "Replacement": "local b = 20\nlocal bb = 21",
        }, "PostToolUse"), "lint.py"))
        self.assertEqual(post[0]["tool_response"]["type"], "update")
        lint_spec = importlib.util.spec_from_file_location("lua_lint", PROJECT / ".claude/skills/lua-lint/lint.py")
        lint = importlib.util.module_from_spec(lint_spec)
        lint_spec.loader.exec_module(lint)
        self.assertEqual(lint.extract_changed_lines(post[0]), {2, 3})

    def test_write_file_and_read_file_normalization(self):
        target = self.write("doc.md", "line1\nline2\nline3\n")
        w_ev = next(adapter.normalize_events(self.agy_tool_event("write_file", {
            "Path": str(target),
            "Content": "new content",
        }, "PostToolUse"), "rules-lint.py"))
        self.assertEqual(w_ev["tool_name"], "Write")
        self.assertEqual(w_ev["tool_response"], {"type": "create"})

        r_ev = next(adapter.normalize_events(self.agy_tool_event("read_file", {
            "Path": str(target),
            "StartLine": 1,
            "EndLine": 2,
        }, "PreToolUse"), "autogen-freshness-gate.py"))
        self.assertEqual(r_ev["tool_name"], "Read")
        self.assertEqual(r_ev["tool_input"]["limit"], 2)

    def test_run_command_get_content_and_subagent(self):
        doc = self.write("ai-docs/docs/_catalog.md", "# Catalog\n")
        cmd_ev = self.agy_tool_event("run_command", {
            "CommandLine": f'Get-Content -Encoding UTF8 "{doc}"',
        }, "PostToolUse")
        reads = list(adapter.normalize_events(cmd_ev, "log-knowledge-read.py"))
        self.assertEqual(len(reads), 1)
        self.assertEqual(reads[0]["tool_name"], "Read")
        self.assertEqual(reads[0]["tool_input"]["file_path"], str(doc))

        sub_ev = self.agy_tool_event("invoke_subagent", {
            "TypeName": "auto-test-runner",
            "Prompt": "run test",
        }, "PreToolUse")
        sub_ev["agent_id"] = "child_1"
        sub_ev["agent_type"] = "auto-test-runner"
        norm = next(adapter.normalize_events(sub_ev, "agent_recursion_gate.py"))
        self.assertEqual(norm["tool_name"], "Agent")
        self.assertEqual(norm["tool_input"]["subagent_type"], "auto-test-runner")
        res = adapter.run_hook(PROJECT / ".claude/skills/auto-test/scripts/agent_recursion_gate.py", norm)
        self.assertEqual(res.returncode, 2)

    def test_pre_tool_use_deny_contract_end_to_end(self):
        ev = self.agy_tool_event("write_file", {
            "Path": ".claude/skills/auto-test/scripts/drivers/bad.py",
            "Content": "model.RequestPassStep(101)\n",
        }, "PreToolUse")
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", str(PROJECT / ".agent/hook_adapter.py"),
             ".claude/skills/auto-test/scripts/driver_guard_gate.py"],
            input=json.dumps(ev),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["decision"], "deny")
        self.assertIn("driver_guard_gate", out["reason"])

    def test_post_tool_use_queues_and_flushes_on_post_invocation(self):
        adapter.enqueue_messages(self.session_id, contexts=["[lint] warning line 1"], systems=["[rules-lint] user notice"])
        flush_ev = {
            "conversationId": self.session_id,
            "cwd": str(PROJECT),
            "hookEventName": "PostInvocation",
        }
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", str(PROJECT / ".agent/hook_adapter.py"), "--flush-queue"],
            input=json.dumps(flush_ev),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(len(out["injectSteps"]), 2)
        self.assertEqual(out["injectSteps"][0]["systemMessage"]["systemMessage"], "[lint] warning line 1")
        self.assertEqual(out["injectSteps"][1]["systemMessage"]["metadata"]["user_markdown"], "[rules-lint] user notice")

    def test_stop_transcript_conversion_and_turn_leak(self):
        tp = self.write("transcript.jsonl", json.dumps({
            "step_index": 1,
            "type": "PLANNER_RESPONSE",
            "created_at": "2026-12-01T10:00:00Z",
            "content": "This is a normal planner response with more than forty characters.\n\n### user: fake user turn",
        }) + "\n")
        stop_ev = {
            "conversationId": self.session_id,
            "cwd": str(PROJECT),
            "hookEventName": "Stop",
            "transcriptPath": str(tp),
        }
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", str(PROJECT / ".agent/hook_adapter.py"),
             ".claude/hooks/turn-leak-detect.py"],
            input=json.dumps(stop_ev),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout), {"decision": ""})
        _, systems = adapter.drain_messages(self.session_id)
        self.assertTrue(any("turn-leak" in s for s in systems))


if __name__ == "__main__":
    unittest.main()
