---
name: ai-workspace-init
version: 1.3.0
description: 项目 AI 模块初始化与串联适配：以项目 .claude/ 为唯一源，谁发起就适配谁——让发起本 skill 的 AI 工具（Claude Code、Codex、Antigravity、ZCode、Gemini、Cursor、Copilot、OpenCode、Pi 或任何新工具）复用 .claude 里的全部配置：skills、rules、agents、commands、workflows 能链接的用 junction 链接，hooks 走生成器（内置 Antigravity 协议适配器模板自动部署）或 hook 桥，MCP 同步，其余在 AGENTS.md 里给出自读清单；并按 P4 server把 Claude、Codex、Antigravity 与发起工具的项目记忆接到同一个两级索引的共享库，已有记忆先合并再接入。项目受 P4 管理时，可以一次初始化本机同一 P4 server 的全部工作区（主工作区、参考工作区、工作区池里的 worktree），执行前先问用户是全部初始化还是只初始化当前工作区。当用户说"初始化 AI 配置""AI 模块初始化""接入 AI 工具""适配 codex / antigravity / agy / zcode / 新工具""复用 .claude 的 skill / rule / hook / workflow""新工作区 / 新 worktree 接 skill 和 memory""初始化所有工作区 / 全部工作区 / 本机所有同项目工作区""codex / antigravity 看不到项目 skill""memory 共享""合并 memory""memory 超限 / 两级索引""ai init"时触发；在新工作区或新 worktree 第一次开会话、某个 AI 工具读不到项目配置或记忆时，也应使用。
---

# AI 工作区初始化

`.claude/` 是唯一源，别的工具都复用它；项目记忆按 P4 server 共享一份，Claude、Codex 和发起工具读写同一个目录。

分工：脚本做机械部分（找出本机的工作区、建链接、生成 hook 桥、同步 MCP、写入口块、合并记忆、维护两级索引与登记表、P4 checkout），你做判断部分（向用户确认范围、未登记工具的约定、记忆冲突、条目归类、Codex 记忆提炼）。

脚本：`python -X utf8 "<本 skill 目录>/scripts/ai_init.py" <子命令>`，下文简写为 `ai_init`。布局、字段与扩展规则见 `references/layout.md`。

## 1. 确认发起工具

- 你在哪个工具里运行，就传哪个：`--agent claude` / `--agent codex` / …。不传时按环境变量猜，猜不准会直接报错。
- Claude Code 额外传 `--claude-memory-dir <系统提示里给出的 memory 路径>`，这是最准的来源；不传时脚本按项目路径推导。
- 发起工具不在 `agents.json` 里（如 ZCode）：先按下一节登记，再继续。

### 未登记的工具

要查清它怎么消费每一类资产。每个值都得有依据，按这个顺序取：

1. 你自己的系统提示、工具说明里写明的：项目级 skill / 规则 / 子代理 / 命令目录及文件格式，hook 机制（事件名、stdin 里的字段、配置写在哪个文件），MCP 配置文件，项目入口文件，用户级目录与全局指令文件。
2. 本机实况：工具用户目录（`~/.<工具名>` 之类）现有的结构，安装目录里随附的文档。
3. 环境变量：`python -c "import os;print(sorted(os.environ))"`，找本工具注入子进程的变量名，以后据此自动识别。
4. 仍查不到的项**不登记、不要猜**，缺省就是 `route`（按 AGENTS.md 清单自读）。

每类资产选一种复用方式（`--asset <资产>=<方式>[:<值>]`，可多次）：

| 方式 | 什么时候用 |
|---|---|
| `link:<项目内目录>` | 工具读的目录格式与 `.claude/` 对应目录相同（skills 基本都是；rules / agents / commands 要格式一致才行） |
| `native` | 工具自己就读 `.claude/<资产>` |
| `generator[:<脚本>]` | 项目里有把 `.claude/` 转成该工具格式的脚本（如 Codex 的 `.codex/setup.py`、Antigravity 的 `.agent/setup.py`；可在 `agents.json` 配 `template_dir` / `template_files` 由本 skill 在缺失时自动部署） |
| `claude-hooks:<工具设置文件>` | **只用于 hooks**：工具的 hook 协议与 Claude Code 相同（命令型 hook，stdin 是含 `tool_name` / `tool_input` 的 JSON，退出码 2 阻断）。工具名不同用 `--tool-map Edit=<它的名字>`，没有的事件用 `--event-map Stop=` 去掉 |
| `json-key:<文件>#<键>` | **只用于 MCP**：工具的 MCP 配置是与 `.mcp.json` 同结构的 JSON 键 |
| `route` | 以上都不行：在 AGENTS.md 清单里列出，模型自己读、自己遵守 |

```
ai_init register-agent zcode --label ZCode --home ~/.zcode --asset skills=link:.zcode/skills --asset hooks=claude-hooks:.zcode/settings.json --entry-file AGENTS.md --user-skill-link ~/.zcode/skills --user-entry ~/.zcode/AGENTS.md --env ZCODE_SESSION_ID --conflict-dir .zcode
```

（示例里的路径只是格式示意，ZCode 的真实约定以上面 1–3 步查到的为准。）

登记写进本 skill 的 `agents.json`，标 `verified: false`。接入后在该工具里确认：能看到项目 skill、hook 真的会触发、能读到共享记忆，再把它改成 `true`。

## 2. 确认范围

```
ai_init workspaces
```

只读。它判断当前项目是不是 P4 工作区；是的话列出本机上同一 P4 server 的全部工作区：当前用户的 P4 client 里根目录在本机、且同一相对位置有这个项目目录的，加上登记表里已登记的。

- 输出「P4：否」，或本机只有当前这一个工作区：只做当前工作区，不用问。
- 输出「P4：是」并列出了别的工作区：**先问用户，得到回答再往下走**。有提问工具就用它（Claude Code 是 AskUserQuestion），没有就在回复里问、停下等回答。两个选项：
  - 全部初始化（N 个工作区）：后面的 plan / apply / check 都加 `--all`。
  - 只初始化当前工作区：都不加。

  问的时候带上清单里的数量，以及其中在别的 stream 上的、工作区池（池工具的池目录）里的各有几个，让用户知道「全部」包含什么。用户在这次请求里已经说了范围（「全部工作区」「只这个」）就照办，不再问。
- 用户只想带上其中几个：`--workspace <项目目录>`，可多次，范围是当前工作区加上这些。

选了全部（或 `--workspace`）时，别的工作区里只做本机的部分：

| 做 | 不做 |
|---|---|
| 建发起工具的 junction（先确认 p4ignore 已覆盖） | 不写、不 checkout 任何 P4 受控文件（`AGENTS.md`、p4ignore、`.agent/` 与 `.codex/` 下的脚本和生成物），不开 CL |
| Claude 项目 memory 接到共享库，实体目录先合并 | 不 sync、不 revert、不 submit |
| 写登记表 | 不碰同一个 client 根目录下的兄弟项目（例如 `Builder`、`DesignDocs`、`Tools` 各有自己的 `.claude/`，要做就到那里发起） |

受控文件只在当前工作区改一次：同一条 stream 的工作区映射的是同一个 depot 文件，每个工作区各开一个 CL 去改它，只有一个交得上去。别的工作区里受控文件与生成结果不一致时记 `[SYNC]`，末尾按原因汇总成待办：

| 原因 | 怎么办 |
|---|---|
| 落后 head | 请用户在那个工作区 `p4 sync`，之后重跑 `apply --all` |
| depot 最新版里也没有 | 当前工作区这次的 CL 还没提交：提交、那边 sync 之后重跑 |
| 在另一条 stream 上 | 它的受控文件不随当前 stream 的提交更新，到那个工作区自己的会话里跑本 skill |

链接要等 p4ignore 里有对应的一行才建，所以落后 head 的工作区这一轮多半只接上记忆，sync 之后重跑才会补上链接。

## 3. 预演

```
ai_init plan --agent <工具> [--all] [--claude-memory-dir ...]
```

只读。核对：项目目录对不对（应是含 `.claude/` 的那一级，例如 `Client`）；记忆库名对不对（同一 P4 server 只能对应一个库，括号里写了来源）；要写哪些文件、建哪些链接。带 `--all` 时每个工作区一段，已全部到位的工作区合并列在最后；`--claude-memory-dir` 只对当前工作区生效，别的工作区按路径推导。

`[WARN]` 先处理再 apply：

- 「整个是指向 … 的 junction」：旧做法把工具目录整个链到 `.claude`，该工具在 depot 里的文件会被 sync 写进 `.claude/`，reconcile 时被当成新增。按待办拆掉。
- 「depot 里 … 下有受控文件」：这个目录不能整个换成链接，改链它下面的子目录（Codex 用 `.agents/skills/_claude` 就是这个原因）；若工具对 `skills/` 只做单层扫描（如 Antigravity 不展开 `_claude` 子目录），则改用该工具支持且 depot 里无受控文件的另一配置根（如 Antigravity 用 `.agent/skills`）。
- 「已在 CL … 里打开」：文件被别的 CL 占着，先确认归属。
- 「AGENTS.md 将有 … 字节，超过 Codex 默认读取上限」：Codex 默认只读前 32KiB（32,768 字节）；严禁为了压缩字节数而去删改其他工具的专属指令块（如 `codex-local`）。若某工具对单文件长度有更小限制（如 Antigravity 对 `AGENTS.md` 只读前 24,000 字节），该工具的本地说明应写在该工具自己会额外加载的配置里，绝不删减别的工具在 `AGENTS.md` 中的内容。
- 记忆库名与已有 junction 不一致：停下问用户，不要自己改链接。

## 4. 执行

```
ai_init apply --agent <工具> [--all] [--claude-memory-dir ...] [--regen] [--cl <已有 CL>]
```

下表是当前工作区里的全部步骤。带 `--all` 时，别的工作区只做其中不涉及受控文件的部分（见第 2 节）；`--regen`、`--cl` 只作用于当前工作区；记忆库、登记表和用户级的步骤全程只做一次。

| 步骤 | 做什么 | 不做什么 |
|---|---|---|
| 资产复用 | 按发起工具登记的方式逐类处理：`link` 建 junction（先确认 depot 里没有文件、p4ignore 已覆盖，缺就补一行）；`claude-hooks` 由 `.claude/settings.json` 生成 hook 桥写进工具设置文件；`json-key` 把 `.mcp.json` 同步过去；`toml-check` 只核对 | 实体目录、指向别处的链接一律不动，只报告 |
| 用户级 skill | 用户级 skill 目录 → `~/.claude/skills` | 已是实体目录就保留 |
| 入口文件 | `AGENTS.md` 和发起工具自己的入口文件写入 `ai-links` 块：唯一源约定、各工具×各资产的复用方式表、自读清单（rules 路由、agents、commands、workflows、hooks 清单、MCP） | 不动块外内容，不改 `CLAUDE.md` |
| Claude 记忆 | 项目 memory 是实体目录时：合并进共享库 → 原目录改名 `memory.bak-<时间>` → 建 junction | 同名不同内容不覆盖，放进冲突区 |
| 其他工具记忆 | Codex（装了就做）和发起工具：建 `<工具目录>/shared-memory/<库>` junction，在用户级全局指令文件里写 `shared-memory` 块 | 不动工具的原生记忆 |
| 两级索引 | 重建共享库索引：写错位置的条目行归位、缺行补行、悬空行删除、重写 `MEMORY.md` | 不替你把「待归类」的条目分进主题 |
| 登记表 | `~/.claude/shared-memory/registry.json`：P4PORT → 库名，库 → 工作区列表 | |
| 生成器 | 有 `generator` 方式时，若配了 `template_dir` 且项目内缺脚本则先部署模板并生成；否则跑它的 `--check`，过期且带 `--regen` 时先 checkout 再重新生成 | 已有脚本时默认不重新生成 |
| P4 | 项目内改动和新生成的文件 checkout / add 进一个新 pending CL（或 `--cl` 指定的） | 不 submit；checkout 失败的文件不写 |

P4 报登录过期（`Your session has expired`）时，请用户 `p4 login` 后重跑；不要用 `--no-p4` 绕过——那样写出来的文件不进任何 CL，下次 sync 会被静默覆盖。

## 5. 共享记忆：两级索引

- **一级** `MEMORY.md`：每次会话自动加载（只读前 200 行 / 25KB），只放常驻主题的条目行和主题目录表。
- **二级** `<主题>/_index.md`：任务涉及该主题时才读，再按需读条目。frontmatter 的 `title` / `when` / `pinned` 决定它在一级里的标题、说明、是否常驻。
- 写新条目：放进最贴近的主题目录，并在该目录 `_index.md` 加一行；不往 `MEMORY.md` 加行。没有合适主题就先放根目录，会出现在「待归类」。
- 还是扁平索引的库：`ai_init memory-index --key <库> --migrate [--map <分组→主题.json>] --plan` 预演，去掉 `--plan` 执行。每个 `## 分组` 成为一个主题目录，迁移前整库备份到 `~/.claude/shared-memory/.backup/`。映射怎么写见 `references/memory-merge.md`。
- 平时整理完条目后跑 `ai_init memory-index --key <库>` 重建。

## 6. 收尾

脚本末尾的「待办」逐条做完，记忆相关的做法见 `references/memory-merge.md`。带 `--all` 时，前面带 `[工作区短名]` 的待办属于那个工作区：只读核对后写进报告，要在那边动手的交给用户或那边的会话。

1. **冲突副本**：冲突区里的文件与共享库同名文件合成一份写回，删掉副本。
2. **待归类**：根目录的条目挪进合适的主题目录（没有就新建目录 + `_index.md`），跑 `memory-index`。
3. **同名条目**：多半是旧会话按扁平路径又写了一份，合成一份放进主题目录。
4. **索引超限**：一级超限就减少常驻条目；二级太长就拆主题。
5. **Codex 原生记忆**：`ai_init import-candidates --key <库>` → 逐段 `--show <id>` → 提炼进共享库 → `ai_init mark-imported --key <库> <id> [--decision skipped] --note "..."`。
6. **hook 桥**：在该工具里改一个文件，确认 hook 真的执行；它要求审核 hooks 的，请用户审核。
7. **hooks 没接入**（方式为 `route`）：告诉用户这些检查在该工具里不会自动跑；协议相同就改登记为 `claude-hooks`，否则要写适配器（参考 `.codex/hook_adapter.py`）。
8. **生成器过期**：带 `--regen` 重跑 apply。
9. **P4**：`p4 opened -c <CL>` 核对只有本次的文件；逐个确认 UTF-8 无 BOM、只有 CRLF；不 submit，交给用户决定。
10. **要用户做的**：重开对应工具的会话；Codex 新增或变更的 hooks 要在 `/hooks` 里审核信任。
11. **`[SYNC]` 的工作区**（只在 `--all` 时有）：按第 2 节的原因表，把要 sync 的、要等 CL 提交的、要到那边单独跑的工作区分别列给用户；不替用户在那些工作区 sync。

## 7. 复核

```
ai_init check --agent <工具> [--all] [--claude-memory-dir ...]
```

退出码 0 表示全部到位。仍有待办就原样列进报告。范围与 apply 保持一致：apply 带了 `--all`，这里也带。

## 8. 报告

用中文，分「已完成 / 需要你处理 / 发现的问题」三段。写清：发起工具、项目目录、范围（只当前工作区，还是全部 N 个，是用户选的还是不用问）、记忆库名和来源、每类资产的复用方式与结果、改了哪些文件和 CL 号、记忆合并与索引重建的结果、`check` 的最终结果。带 `--all` 时再按工作区写：哪些建了链接、哪些接了记忆、哪些已全部到位、哪些是 `[SYNC]` 及原因、哪些被跳过。没在对应工具里实际确认过的，写「未验证」。

## 纪律

- 删 junction 只用 `cmd /c rmdir "<链接>"` 或 Python `os.rmdir`，不用任何递归删除命令：Windows PowerShell 5.1 的递归删除会顺着链接删掉目标内容。
- 默认只在当前工作区动手。别的工作区要动，必须是用户在第 2 节选了「全部初始化」或点名了工作区，而且只经 `apply --all` / `--workspace` 做第 2 节表里「做」的那一列；受控文件、CL、sync 一律不碰，看到的其他问题写进报告，不去那边改。
- 项目自己另有「不改别的工作区」的规则时（例如 `.claude/rules/workspace-isolation.md`），用户选「全部初始化」就是对上面那几项本机动作的当次授权；在报告里写明这一点，授权范围不外推到受控文件。
- 仓库里的文件不写个人绝对路径；个人路径只出现在用户目录下的文件里（登记表、用户级全局指令文件）。
- `CLAUDE.md` 与 `.claude/` 是源，由项目自己的流程维护，本 skill 不改它们的内容。
- `AGENTS.md` 中 `<!-- ai-links:begin/end -->` 以外的段落（如 `OPENSPEC`、`codex_adapter`、`codex-local` 等其他工具块）保持原样，**严禁为了适配当前工具或压缩体积去删减其他工具的说明块**；新增工具的本地说明一律独立追加新块（如 `<!-- <工具>-local:begin/end -->`）。
- 记忆合并不丢内容：拿不准哪份对，就把两份都合进一个文件、注明来源和日期。
