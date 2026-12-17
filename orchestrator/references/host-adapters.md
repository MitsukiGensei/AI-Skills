# orchestrator 三宿主适配表（Claude Code / Antigravity CLI / Codex CLI）

本文件是 `SKILL.md` §3 / §4.2 / §4.5 / §6 的宿主映射附录。PM 在**能力探测**阶段识别当前宿主后按本表调用原生原语；任务调度逻辑、接缝登记、隔离与收敛规则三端完全一致。

---

## 1. 宿主与厂商识别

| 宿主环境 | 识别依据 | 默认宿主阵营 |
|---|---|---|
| **Claude Code** | 拥有 `Agent` / `SendMessage` 工具，或注入了 `CLAUDE_PID` | `cc`（Anthropic Claude） |
| **Antigravity CLI (`agy`)** | 拥有 `invoke_subagent` / `send_message` 工具，日志位于 `~/.gemini/antigravity-cli/` | 若当前会话模型是 `gemini-*` → `agy`（Google Gemini）；**若当前会话选的是 `claude-*` 模型 → 归为 `cc` 阵营**（外援优先配纯 Gemini `agy`，避免 Claude 自审） |
| **Codex CLI** | 运行在 Codex 终端/会话中，无上述两者工具 | `codex`（OpenAI GPT） |

---

## 2. 动作原语映射表

| orchestrator 抽象动作 | Claude Code 宿主 | Antigravity CLI 宿主 | Codex CLI 宿主 |
|---|---|---|---|
| **PM 单例锁** | `python <skill>/scripts/tf.py lock acquire \| check \| release <task-dir>` | 同左（自动沿父进程树定位 `agy.exe` PID） | 同左（自动沿父进程树定位 `codex.exe` PID） |
| **侦察 (`recon`)** | `Agent(subagent_type="Explore", model="sonnet")` | `invoke_subagent(TypeName="research", Model="flash")` | 原生只读子代理 或 `agent-fleet.ps1`（`agy`/`claude` `role=probe`） |
| **琐碎机械 / 接缝扫描** | `Agent(subagent_type="general-purpose", model="haiku")` | `invoke_subagent(TypeName="self", Model="flash_lite")` | `agent-fleet.ps1`（`agy` `carbon-low` 或 `claude` `haiku`） |
| **常规开发 (`dev`)** | `Agent(subagent_type="general-purpose", model="sonnet"\|"opus")` | `invoke_subagent(TypeName="self", Model="flash"\|"inherit")` | 原生子代理 或 `agent-fleet.ps1`（`agy` `carbon/neon-high` / `claude` `sonnet/opus`） |
| **高阶架构 / 终验** | `Agent(subagent_type="general-purpose", model="fable")` | `invoke_subagent(TypeName="self", Model="pro")` | `agent-fleet.ps1`（`agy` `neon-high` / `claude` `opus` 或 `fable`） |
| **同包续跑 / 派修** | `SendMessage(agentId)` | `send_message(conversationId)` | 原生续跑 或 `agent-fleet.ps1` 重投修复包（`agy`/`claude` 支持 `-ResumeId`） |
| **独立审查（本宿主侧）** | `Agent(subagent_type="code-reviewer", model="opus")` | `invoke_subagent(TypeName="self", Model="pro")`（按 `.claude/agents/code-reviewer.md` + 只读约束审；注意保持独立、不喂 dev 推理） | `agent-fleet.ps1` 派异厂商（优先 `agy` + `claude`） |
| **独立审查（外援侧）** | `agent-fleet.ps1`（优先 `agy`；重负载/关键包加 `codex`） | `agent-fleet.ps1`（优先 `claude`；重负载/关键包加 `codex`；若宿主用 `claude-*` 模型则优先 `agy`） | `agent-fleet.ps1`（优先 `agy` + `claude`） |
| **CoW worktree 隔离派单** | `<池 CLI> worktree create --repo id:<repoId> --name <包> --no-parent --agent claude --prompt ... --json` | `--agent antigravity` | `--agent codex` |
| **原生 `/swarm` 禁止项** | N/A | **严禁**未经用户明确要求 `/swarm` 而自行调用 `swarm` 工具——orchestrator 已有自己的任务板、接缝登记表与隔离审机制，统一走 `invoke_subagent` + `agent-fleet.ps1` | N/A |

---

## 3. §6 收口提交门（`review-receipt.py`）跨宿主处理

当目标工程存在 `.claude/hooks/review-receipt.py` 时：

1. **Claude Code 宿主**：照 `SKILL.md` §6 原流程执行 `python .claude/hooks/review-receipt.py summary <CL>`，对缺口文件派 `code-reviewer`（输出 `REVIEW-RECEIPT` 尾行由 `SubagentStop` 自动登记）。
2. **Antigravity CLI / Codex CLI 宿主**：
   - 运行 `python .claude/hooks/review-receipt.py summary <CL>`。
   - 若存在未审或审后修改的 `.lua` / `.cs` 文件，优先通过 `scripts/engine/engine-agent.ps1 -Engine claude`（若 `claude` 可用）跑一次标准只读 `receipt review`（prompt 要求按 `.claude/agents/code-reviewer.md` 与 `review-core.md` 审并输出 `REVIEW-RECEIPT` 尾行）；外置 `claude` 默认关闭 hooks，不会自动登记（要让项目 hooks 生效需加 `-KeepHooks`）；这种情况或没有 `claude` 时，在审查通过后由 PM 按 `review-receipt.py stash-add --entry code-reviewer --files ...` 补写本地暂存记录（**前提：确实已完成完整规则审查且无未解 BLOCK**，绝不给未审文件刷绿）。
