# ai-workspace-init — 项目 AI 模块初始化与串联适配

[English](README.md) | **中文**

## 作用

一个项目往往同时被好几个 AI 工具打开：Claude Code、Codex、Antigravity，还有 Gemini、Cursor、Copilot、OpenCode 等。每个工具都有自己的 skill 目录、规则格式、hook 协议、MCP 配置和记忆位置。各配一份很快就会分叉。

本 skill 以项目的 `.claude/` 为**唯一源**，谁发起就适配谁：在哪个工具里运行，就让那个工具复用 `.claude/` 里的全部配置；并把各工具的项目记忆接到同一个共享库。

核心设计：

- **按资产选复用方式**：skills、rules、agents、commands、workflows、hooks、MCP 逐类处理，每类选一种方式——
  - `link`：工具读的目录格式与 `.claude/` 相同，直接建 junction；
  - `native`：工具自己就读 `.claude/`；
  - `generator`：项目里有把 `.claude/` 转成该工具格式的脚本（缺失时可由本 skill 部署模板，如自带的 Antigravity 适配器）；
  - `claude-hooks`：工具的 hook 协议与 Claude Code 相同，由 `.claude/settings.json` 生成 hook 桥；
  - `json-key` / `toml-check`：同步或核对 MCP 配置；
  - `route`：以上都不行，就在 `AGENTS.md` 的「自读清单」里列出，模型自己读、自己遵守。
- **工具清单可扩展**：已知工具登记在 `agents.json`（标明哪些在本机实测过）。遇到没登记的工具，按「系统提示 → 本机实况 → 环境变量」的顺序查清约定后用 `register-agent` 登记，查不到的不猜，缺省走 `route`。
- **记忆按 P4 server 共享一份**：同一 P4 server 的所有工作区共用一个记忆库，Claude、Codex 和发起工具读写同一个目录。已有的实体记忆目录先合并、再改名备份、再建链接；同名不同内容不覆盖，放进冲突区等人工合并。
- **两级索引**：一级 `MEMORY.md` 每次会话自动加载，只放常驻主题；二级 `<主题>/_index.md` 用到该主题时才读。扁平索引的旧库可以一键迁移（迁移前整库备份）。
- **一次初始化本机全部工作区**：项目受 P4 管理时，可以找出本机同一 P4 server 的全部工作区，问用户是全部初始化还是只做当前这个。别的工作区里只做本机动作（建链接、接记忆、写登记表），受控文件只在当前工作区改一次、进一个 pending CL，不 sync、不 submit。
- **先预演，再执行，再复核**：`plan` 只读列出要做的事和警告，`apply` 执行，`check` 退出码 0 表示全部到位；脚本做机械部分，AI 做判断部分（范围、冲突、归类、未登记工具的约定）。
- **不动别人的东西**：`CLAUDE.md` 与 `.claude/` 不改；`AGENTS.md` 只写 `<!-- ai-links -->` 块，块外其他工具的说明一律保留；删 junction 只用不会顺着链接删目标的方式。

## 使用方式

### 安装

```powershell
# 用户级（对所有项目生效）
Copy-Item -Recurse ai-workspace-init "$env:USERPROFILE\.claude\skills\ai-workspace-init"
```

### 触发

- 显式：`/ai-workspace-init`
- 自然语言：「初始化 AI 配置」「接入 AI 工具」「适配 codex / antigravity」「复用 .claude 的 skill / hook」「新工作区接 skill 和 memory」「初始化所有工作区」「memory 共享」「合并 memory」「memory 超限」等；在新工作区第一次开会话、某个 AI 工具读不到项目配置或记忆时也适用。

### 脚本

`python -X utf8 scripts/ai_init.py <子命令>`：

| 子命令 | 作用 |
|---|---|
| `workspaces` | 只读：判断是否 P4 工作区，列出本机同一 P4 server 的全部工作区 |
| `plan --agent <工具> [--all]` | 只读预演：项目目录、记忆库名及来源、要写的文件与链接、警告 |
| `apply --agent <工具> [--all] [--regen] [--cl <CL>]` | 执行：资产复用、入口文件、记忆合并与接入、两级索引、登记表、生成器、P4 checkout |
| `check --agent <工具> [--all]` | 复核，退出码 0 表示全部到位 |
| `register-agent <名字> ...` | 登记新工具及其每类资产的复用方式 |
| `memory-index --key <库> [--migrate] [--plan]` | 重建两级索引；`--migrate` 把扁平索引迁成主题目录 |
| `import-candidates` / `mark-imported` | 逐段把 Codex 原生记忆提炼进共享库并记账 |

### 依赖

- Windows（junction）、Python 3；项目受 P4 管理时需要 `p4` 命令行并已登录。
- 非 P4 项目也能用：只初始化当前工作区，跳过 P4 相关步骤。

## 文件结构

| 文件 | 说明 |
|---|---|
| `SKILL.md` | 技能主体：确认发起工具、确认范围、预演、执行、两级索引、收尾待办、复核、报告与纪律 |
| `agents.json` | 已知工具清单：环境变量、用户目录、入口文件、每类资产的复用方式、是否实测 |
| `references/layout.md` | 布局、字段与扩展规则：资产方式、记忆库命名、工作区判定、入口块格式 |
| `references/memory-merge.md` | 记忆合并、冲突处理、主题映射与迁移的做法 |
| `scripts/ai_init.py` | 主脚本（全部子命令） |
| `scripts/selftest.py` | 主脚本的自测，在临时目录里搭假项目跑全流程 |
| `resources/antigravity/` | Antigravity 的 hook 协议适配器与生成脚本模板（项目里缺失时自动部署到 `.agent/`），及其单元测试（部署后在项目里运行） |
