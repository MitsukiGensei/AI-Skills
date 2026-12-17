# 布局与扩展规则

## 1. 落点总览

| 位置 | 内容 | 谁写 |
|---|---|---|
| `<项目>/.claude/` | skills、rules、agents、commands、workflows、hooks（`settings.json`）的唯一源 | 项目流程（P4 受控） |
| `<项目>/.mcp.json` | MCP 服务的唯一源 | 项目流程 |
| `<项目>/<工具目录>` | junction → `.claude/<资产>`（如 `.agents/skills/_claude`） | 本 skill；本机产物，p4ignore 覆盖 |
| `<项目>/<工具设置文件>` | hook 桥（`hooks` 键）、MCP 同步（`mcpServers` 等键） | 本 skill 生成；P4 受控，进 CL |
| `<项目>/AGENTS.md` 等入口文件 | `<!-- ai-links:begin/end -->` 块 | 本 skill；P4 受控，进 CL |
| `<项目>/.codex/`、`<项目>/.agent/` 等生成物 | 项目生成脚本产出的 hooks 清单、agent 定义、规则路由（如 `.codex/setup.py`、`.agent/setup.py`） | 项目生成脚本（缺失时可由 `resources/<工具>/` 模板自动部署） |
| `~/.claude/shared-memory/<库>/MEMORY.md` | 一级索引：常驻条目 + 主题目录 | `memory-index` 生成 |
| `~/.claude/shared-memory/<库>/<主题>/` | `_index.md` 二级索引 + 该主题的条目 | 各 AI 工具 |
| `~/.claude/projects/<slug>/memory` | junction → 共享库 | 本 skill |
| `~/<工具目录>/shared-memory/<库>` | junction → 共享库（如 `~/.codex/shared-memory/game`） | 本 skill |
| 工具的用户级全局指令文件 | `<!-- shared-memory:begin/end -->` 块（如 `~/.codex/AGENTS.md`） | 本 skill |
| `~/.claude/shared-memory/registry.json` | P4PORT → 库名；库 → 工作区列表、补充说明 | 本 skill；`hint` 可手填 |
| `~/.claude/shared-memory/.merge/<库>/` | 冲突副本、Codex 导入记录、分组→主题映射 | 本 skill |
| `~/.claude/shared-memory/.backup/<库>-<时间>/` | 迁移两级索引前的整库备份 | 本 skill |

## 2. 资产与复用方式

| 资产 | 源 | 能用的方式 |
|---|---|---|
| skills | `.claude/skills/` | link（Agent Skills 格式通用，基本都能链）/ native |
| rules | `.claude/rules/` | link（格式一致时）/ native / generator / route |
| agents | `.claude/agents/` | link / native / generator / route |
| commands | `.claude/commands/` | link / native / route |
| workflows | `.claude/workflows/` | route（Claude Code 的 Workflow 脚本，其他工具不能直接跑） |
| hooks | `.claude/settings.json` | generator / claude-hooks / route |
| MCP | `.mcp.json` | json-key / toml-check / route |

- `.claude/scripts/`、`.claude/tools/` 由 skill 与 hook 按 `.claude/...` 路径引用，在项目根运行即可，不用链接。
- **route** 是兜底：AGENTS.md 的「自读清单」列出每条规则（常驻 / 按路径触发）、每个子代理、每个命令、每个 workflow、按事件分组的 hooks 和 MCP 服务，模型自己读、自己遵守。AGENTS.md 其他位置已有完整规则路由表时（如项目自带的 codex 适配块），只写一句指过去，不重复。
- **claude-hooks（hook 桥）**：把 `settings.json` 里每条 `python "$CLAUDE_PROJECT_DIR/<脚本>"` / `powershell -File "$CLAUDE_PROJECT_DIR/<脚本>.ps1"` 改写成：从当前目录往上找到含 `.claude/settings.json` 的项目根 → 补 `CLAUDE_PROJECT_DIR` → 进项目根 → 跑同一个脚本，stdin 原样交给它。脚本只有一份，在 `.claude/` 里。matcher 里的工具名按 `tool_map` 替换，`event_map` 改事件名或去掉该工具没有的事件。转换不了的命令会报出来。前提是工具的 hook 协议与 Claude Code 相同；不同的要写适配器（如 Codex 的 `.codex/hook_adapter.py`、Antigravity 的 `.agent/hook_adapter.py`），登记为 generator。
- **generator** 登记了但项目里没有该脚本时：若 `generator` 配置了 `template_dir` 与 `template_files`（模板存放在本 skill 的 `resources/<工具>/` 下），`ai_init` 会自动把模板部署到项目目录并生成配置；否则自动退回 route。
- **Antigravity 适配固化约定**（`resources/antigravity/`）：
  - **Skills 链接**：Antigravity 对 `skills/` 目录只做单层扫描（不展开 `.agents/skills/_claude` 二级目录），而 `.agents/skills/` 在 depot 中有受控文件；因此 Antigravity 使用同样原生支持的 `.agent/skills` → `.claude/skills`（与 Codex 的 `.agents/skills/_claude` 互不干扰）。注意不要同时在 `.agent/` 和 `.agents/` 下放置同名 `hooks.json`，否则 Antigravity 会把两边合并导致每次事件执行两遍。
  - **Hooks 协议适配（`.agent/hook_adapter.py` + `.agent/setup.py`）**：将 Antigravity 的 camelCase 事件（`conversationId`、`hookEventName`、`toolCall.{id,name,args}`、`transcriptPath`）转为 Claude Code 的 snake_case 事件（`edit_file`→`Edit` 并在 `PostToolUse` 合成 `structuredPatch`、`write_file`→`Write`、`read_file`→`Read`、`run_command`→`Bash`/`PowerShell` 并提取字面量 `Get-Content` 为 `Read`、`invoke_subagent`→`Agent`）。`PreToolUse` 阻断返回 `{"decision": "deny", "reason": "..."}`；`PreToolUse` / `PostToolUse` 产出的 `additionalContext` 与 `systemMessage` 因 Antigravity 工具钩子不支持直接注入上下文，由适配器暂存进会话队列并在紧随其后的 `PostInvocation` / `PreInvocation`（`--flush-queue`）通过 `injectSteps` 注入；`Stop` 事件自动将 Antigravity 的 `transcript.jsonl`（`PLANNER_RESPONSE`）转为 Claude 兼容格式供 `stop-check` / `turn-leak-detect` / `review-receipt` 消费。
  - **局部说明块**：在 `AGENTS.md` 中新增 Antigravity 本地适配说明时，使用独立的 `<!-- antigravity-local:begin/end -->` 块追加，不得修改或删减 `codex-local` 等其他工具的既有段落。

## 3. 链接粒度：只链 depot 里没有文件的目录

junction 指向 `.claude` 后，P4 看到的是 `.claude` 里的文件。所以：

- **链接位置在 depot 里必须没有受控文件。** 否则 `p4 sync` 会把该位置的 depot 文件写进 `.claude/`，`p4 reconcile` 再把它们当成 `.claude/` 的新增。
- 工具目录本身有受控内容时，往下链一层子目录。Codex 的 `.agents/skills/` 在 depot 里有私有 skill，所以链的是 `.agents/skills/_claude`；Codex 递归扫描，效果相同。
- **不要把工具配置目录整个链到 `.claude`**（如 `.codex` → `.claude`）。实例：曾有工作区这样做，`.codex/` 的 depot 文件被 sync 写进了 `.claude/`，`p4 status` 报 `.claude\README.md - reconcile to add //streams/common/AIConfig/Client/.claude/README.md`。`check` 会对每个链接路径的上级目录和 `conflict_dirs` 做这项检查。
- 链接位置必须被 p4ignore 覆盖（`p4 ignores -i <链接>/x` 报 ignored）。没覆盖时往离链接最近的 P4IGNORE 文件追加一行；找不到 P4IGNORE 文件就不建链接。

## 4. 记忆库的归属

- 库名按 P4 server 定：同一 P4PORT 的所有工作区（主工作区、参考工作区、工作区池里的 worktree…）共用一个库。
- 判定顺序：`--key` → 登记表里 P4PORT 对应的库 → 本项目 Claude memory 已链到的库 → 由 P4PORT 主机名推导（去掉 `p4`、`perforce`、`commit` 等词，如 `game-p4.example.com:1666` → `game`）。
- 非 P4 项目必须用 `--key` 指定。
- 工作区专属事实（P4 client 名、盘符、Editor 绑定）放进专门的常驻主题，标题写明适用的工作区；共享后别的工作区也会读到。
- Claude Code 的记忆扫描会递归子目录（2026-10-30 读 2.x 源码核实：`readdir {recursive: true}`，跳过以 `.` 开头的目录），所以主题子目录里的条目照样参与 recall；但 recall 只取修改时间最近的 200 个文件，与索引怎么组织无关。

## 5. agents.json 字段

| 字段 | 含义 |
|---|---|
| `label` | 显示名，入口块表格用 |
| `verified` | 是否在本机实测过；`register-agent` 登记的一律为 false |
| `env` | 本工具注入子进程的环境变量名，`--agent auto` 据此识别 |
| `home` | 用户级目录（`~/` 写法）；不存在就当没装，跳过用户级接入 |
| `source` | 只有 Claude Code 为 true：它就是源 |
| `assets` | `{资产: {mode, path / file / key, tool_map, event_map}}`，没写的资产按 route |
| `generator` | 项目生成脚本及 `--check` 参数，供 `generator` 方式使用 |
| `entry_file` | 项目级入口文件名；非 `AGENTS.md` 时缺了会新建一个指向 `CLAUDE.md` / `AGENTS.md` 的入口 |
| `user_skill_link` | 用户级 skill 目录，链到 `~/.claude/skills`；已是实体目录就保留 |
| `conflict_dirs` | 不允许整个链到 `.claude` 的项目内目录（链接路径的上级会自动检查，这里补其余的） |
| `memory.mode` | `claude-projects`（Claude 专用）/ `entry-block`（写全局指令文件）/ `manual`（只能手工配，给出 `note`） |
| `memory.link_root` | 该工具读共享库用的 junction 所在目录 |
| `memory.entry` | 用户级全局指令文件 |
| `memory.native` | 工具原生记忆的描述，写进说明块提醒别去改它 |
| `after` | 接入后提醒用户做的事 |

## 6. 两个标记块

- `ai-links`（项目入口文件）：不含个人路径，团队共用。工具×资产表的行取自 `agents.json`，加上入口文件里已有、本机清单没有的工具行，所以不同人跑出来的表只增不减。写入后 AGENTS.md 超过 32KiB 会报警（Codex `project_doc_max_bytes` 默认值）。
- `shared-memory`（用户级全局指令文件）：含个人绝对路径，只写在用户目录。列出登记表里的所有库，说明判定、两级索引的读写、适用范围和原生记忆的边界。旧版按库单独写的 `<库>-shared-memory` 块会被它替换。

## 7. 多工作区（`--all` / `--workspace`）

- **哪些算「本机同一 P4 server 的工作区」**：`p4 clients -u <当前用户>` 里，`Host` 为空或等于本机、`Root` 在本机存在、且 `Root` 下与当前项目同一相对位置（例如 `Client`）有 `.claude/` + `CLAUDE.md` 的；再并上登记表里该记忆库已登记的路径。别的机器上的 client（`Host` 是别的主机名，或根目录是另一种系统的路径写法）不算。
- **兄弟项目不算**：一个 client 根目录下可能有好几个各带 `.claude/` 的项目（例如 `Client`、`Builder`、`DesignDocs`、`Tools`），配置源各不相同，只取与当前项目同位置的那一个。
- **认 client**：工作区池工具建出的工作区根目录有 `.p4config`，p4 自己认得；直接用 P4V 的主工作区没有，脚本处理它时把 `P4CLIENT` 设成清单里的 client 名。p4 判断当前目录看的是环境变量 `PWD`，脚本每次调 p4 都把它同步成目标目录。认到的 client 根目录不包含该项目时，整个工作区跳过，不当成非 P4 项目直接写。
- **别的工作区里只做本机产物**：junction（p4ignore 已覆盖才建）、Claude 项目 memory 接入、登记表。P4 受控文件不写、不 checkout、不开 CL，生成器只跑 `--check`；有差异记 `[SYNC]`，原因分三种：落后 head / depot 最新版里也没有（当前工作区的 CL 未提交）/ 在另一条 stream 上。
- **只做一次的步骤**：用户级 skill 链接、各工具的记忆入口与全局指令块、登记表、两级索引重建和体检。全局指令块里的「已登记工作区」因此会一次补全。
- **输出**：每个工作区一段，别的工作区只列有动作的行和按原因合并的 `[SYNC]` 行；带去重键的待办（记忆库级、工具级）全局列一次，其余待办前面标工作区短名（路径末两级）。

## 8. 自测

改了脚本后跑 `python -X utf8 scripts/selftest.py`，退出码 0 即全部通过。它把环境变量 `AI_INIT_HOME` 指向临时沙盒，脚本就把沙盒当用户目录，真实的 `~/.claude`、`~/.codex` 和 P4 都不会被碰到；跑完自动删掉沙盒。覆盖：各类资产的链接与自读清单、hook 桥生成并真跑一次（从子目录出发找到项目根）、MCP 同步与核对、实体 memory 合并、两级索引迁移（有 / 无分组、跨主题链接、待归类）与重建、旧块迁移、二次 apply 无动作、Codex 记忆候选、`register-agent` 后按新工具接入与自动识别、整目录 junction 被检出、入口文件 UTF-8 无 BOM + CRLF。

多工作区在沙盒里用 `--workspace` 覆盖（两个非 P4 项目各自建链接、接记忆、登记，二次 apply 无动作），「别的 P4 工作区受控文件只报告不写」用假的 P4 信息直接驱动 `ProjectWriter` 覆盖。`--all` 的工作区发现要连真实 server：改了 `discover_workspaces` 后在真实工作区跑一次 `workspaces` 和 `plan --all`（都只读），核对清单里没有别的机器的 client、每个工作区认到的 client 与清单一致。

P4 路径（建 CL → checkout → 回滚）沙盒测不到；动了 `ProjectWriter` 时，在真实工作区对一个未打开的受控文件手工做一次 edit + revert + `p4 change -d`，确认 `fstat` 解析与 CL 归属正确。
