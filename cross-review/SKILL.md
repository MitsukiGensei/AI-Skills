---
name: cross-review
version: 2.1.0
description: 多模型交叉代码审核 —— Claude Code、Codex CLI、Antigravity CLI（Gemini）三端皆可作宿主，开工先对本机 claude / codex / agy CLI 各做一次真实调用、只用实测可用的；可用的厂商有两家以上时，是否多厂商并行由用户一次性许可决定（只问一次，记在用户目录，未许可就只用宿主自家做单侧审核），并行独立审同一批改动，再互相质证到结论收敛，只把经受住交叉检验的问题交给用户。当用户提到交叉审核、交叉审查、交叉 review、双模型审核、三模型审核、多模型审核、互审、让 codex 也审一遍、让 antigravity/gemini 也审一遍、cc 和 codex 对审、cross review、cross-review 时触发。即使用户只说"找几个模型审一下这次改动"或"让另一个模型复核我的 review"，只要意图是用多个不同厂商的模型独立审核并交叉验证，都应触发此 skill。默认只审核不改代码。
---

# cross-review — 多模型交叉代码审核

多个不同厂商的模型（`cc` / `codex` / `agy`）**独立**审同一批改动，再**互相质证**到结论收敛，滤掉单模型的幻觉 finding（听起来专业但代码里走不通）与单模型盲区（一方漏掉、另一方抓到）。

**默认只审核，不改代码。** 用户明确要求后才动手修。

---

## 1. 参数

`/cross-review [目标] [选项]`

| 输入 | 含义 |
|---|---|
| 无参数 | 审当前未提交改动（git 工作区 → 回退 P4 opened） |
| 文件/目录路径 | 只审这些路径 |
| `HEAD~1` / 分支名 / `origin/main` | 审对该 ref 的 diff |
| `engines=<列表>` | 指定参审阵营，逗号分隔，如 `engines=cc,agy`、`engines=cc,codex`、`engines=all`。**默认按 Step 0：多厂商许可为 `allow` 时实测可用的全部开启，否则只用宿主自家**。本参数只能在许可范围内收窄，不能绕过许可 |
| `tier=neon\|carbon` | 强制 Antigravity（Gemini）档位；默认按改动难度自动选（`high` 难度用 `neon`，常规用 `carbon`） |
| `effort=low\|medium\|high\|xhigh\|max` | 覆盖外援推理深度；**默认 `high`** |
| `rounds=N` | 交叉轮上限，默认 3 |
| `nofast` | 关掉 codex 的 fast 加速档（省额度，慢一些） |
| `hidden` | 关闭外援可视终端窗口，改为静默后台运行（默认开可见终端窗口实时直播） |

---

## 2. 三端宿主与外援引擎事实（已实测）

多引擎底座内置于本技能 `scripts/engine/` 目录（[engine-probe.ps1](scripts/engine/engine-probe.ps1)、[engine-agent.ps1](scripts/engine/engine-agent.ps1)），与 `orchestrator` 技能 `scripts/engine/` 下的同名脚本逐字节一致，改一处要同步另一处。

| 引擎（阵营） | 模型解析与档位 | 可视终端与只读/长 Prompt 实测处理 |
|---|---|---|
| `agy`（Google Gemini） | `scripts/engine/agy-model.ps1` 调 `agy models` 动态解析纯 `gemini-*` 模型（严格排除 `claude-*` 与 `orchestrator`，防止同厂商重复）；按难度自动选 `neon` 或 `carbon`，默认后缀 **`high`**（如 `gemini-4-neon-high` / `gemini-4-carbon-high`） | 不传 `-p`，经 stdin 喂 prompt + `--output-format stream-json --json-schema <SchemaFile>`；**不传 `--effort`**（与带深度后缀的 `--model` 冲突）；只读加 `--sandbox --dangerously-skip-permissions --disable-slash-commands` 并注入只读契约（实测 `--sandbox` 拦不住文件工具和 shell 写入，只读靠契约；脚本审计流日志，完成过的写文件工具调用记入回执 `ro_breach` 并判失败）；加 `--add-dir <RUN>`；默认在可见终端窗口实时流式输出 |
| `codex`（OpenAI GPT） | `scripts/engine/codex-model.ps1` 调最新版 `codex.exe debug models` 解析 GPT 旗舰，默认 effort `high`（可按需调高），`service_tier=priority` | `--ignore-user-config` + `--skip-git-repo-check`；Windows 0.153+ 下 `-s read-only` 拦命令时改走 `-ApproveForMe`（`-C <RUN>`）或 `prompt-ro`（注入只读契约）；默认在可见终端窗口直播 |
| `claude`（Anthropic Claude，阵营 `cc`） | `scripts/engine/claude-model.ps1` 解析原生 `claude.exe`（绕开 `.ps1` shim）；`low` 难度选 `sonnet`，否则 `opus`，默认 effort `high` | `-p --output-format stream-json --verbose --include-partial-messages --json-schema <压缩JSON> --no-session-persistence --disable-slash-commands --dangerously-skip-permissions --disallowedTools Edit,Write,NotebookEdit`，另加 `--settings {"disableAllHooks":true}`（外援默认不跑用户级和项目级 hooks，传 `-KeepHooks` 保留）；清除嵌套 `CLAUDECODE` 环境变量后由 `scripts/engine/window-runner.ps1` 驱动 Win32 转义启动，默认在可见终端窗口实时直播 |

**可见终端怎么开**：屏幕上有 Windows Terminal 窗口时开新标签页；没有就用 `conhost.exe` 开独立控制台窗口。宿主由无控制台的启动器拉起时，`wt` 和 `Start-Process powershell` 都不会出窗口，所以不再走这两条。回执 `window` 字段记实际方式：`wt-tab` / `console-window`（另带 `window_visible`）/ `hidden` / `headless-fallback`（没开出窗口，已退回后台运行）。

### 宿主角色与模型厂商判定

下面各宿主"外援拉 X 与 Y"的前提都是 Step 0 定下的多厂商许可为 `allow`；许可为 `deny` 或可用厂商只有宿主自家时，只做本宿主阵营的单侧审核。

- **Claude Code 作宿主**：`cc` 侧优先使用原生只读 subagent（不传 `model` 参数，继承当前会话模型）；`agy` 与 `codex` 经 `engine-agent.ps1` 并行后台拉起（终端可见）。
- **Antigravity CLI 作宿主**：先识别当前会话模型厂商——若当前使用的是 `gemini-*`，则本宿主属于 `agy` 阵营，使用 `invoke_subagent`（`TypeName="research"` 或 `self` + 只读约束写 `<RUN>\agy-r1.json`），外援拉 `claude` 与 `codex`；**若当前会话选的是 `claude-*` 模型，本宿主归为 `cc` 阵营**，外援拉 `agy`（纯 Gemini）与 `codex`，严禁再用 `claude` 自己审自己。
- **Codex CLI 作宿主**：可使用本宿主只读审查，外援通过 `engine-agent.ps1` 并行拉起 `agy` 与 `claude`（或全部三端均经脚本并行调度）。

---

## 3. 流程

下文用 `<RUN>` 指代 `run_dir`，`<SKILL>` 指代本技能目录：从 cwd 往上找到含 `.claude\skills\cross-review` 的那一级（项目级安装），找不到就用 `%USERPROFILE%\.claude\skills\cross-review`（用户级安装），不写死盘符，`<ENGINE>` 指代 `<SKILL>\scripts\engine`。

### Step 0 — 实测本机 AI CLI & 定多厂商许可 & 建包 & 判难度

**同时执行**引擎实测与审核包生成（由主会话亲自跑，不派子代理）：

```powershell
& "<SKILL>\scripts\engine\engine-probe.ps1" -Live
& "<SKILL>\scripts\make-packet.ps1" -RepoRoot "<仓库根>"
# 带目标时追加： -Paths a.lua,b.cs   或   -Ref HEAD~1
```

1. **实测可用引擎**：`-Live` 检查 `claude` / `codex` / `agy` 三个 CLI 装没装，对装了的各用最低档模型（claude `haiku`、codex 最新 `luna` 档、agy 最新 `hydrogen-low`）并行做一次真实往返，要在 90 秒内答对固定口令才算可用。装了但没登录、额度用尽、API key 失效，只有真调一次才看得出。
   - 只认回包 `available` 里的引擎（= 实测答对）。`engines.<名>.live` 为 `failed` / `timeout` 的，把 `live_error` 里的原因告诉用户，本次不用它；不替用户登录，也不改 key。
   - 宿主自家阵营始终算一家（本宿主原生子代理即可审，不依赖自家 CLI 的实测结果）；其他厂商只认实测可用的。
2. **多厂商许可（只问一次）**：许可记在用户目录的 `%USERPROFILE%\.claude\orchestrator\engines.json`，与 `orchestrator` 技能共用同一个文件：同一个问题，用户答一次，两个技能都认。该文件不进工作区、不进 P4。回包 `multi_vendor` 给出 `consent`（`allow` / `deny` / `unset`）与 `ask_user`。
   - `ask_user` 为 true（实测可用 ≥ 2 且用户没表过态），或宿主自家 CLI 实测失败、但另有其他厂商实测可用且 `consent` 为 `unset` → 用提问工具（Claude Code 用 `AskUserQuestion`，其他宿主用各自的提问原语）问**一次**：「本机实测可用 <列表>，是否允许以后并行使用多个 AI 厂商的模型？」并说明：各厂商各自计费、占各自的额度；审核包和待审代码会发给对应厂商；这个回答是长期的，记在用户目录的 `%USERPROFILE%\.claude\orchestrator\engines.json`，cross-review 与 orchestrator 共用（orchestrator 读到允许后会把开发包也派给其他厂商），以后两个技能都不再问，随时可用 `-SetMultiVendor allow|deny|unset` 改。
   - 得到回答后跑 `& "<ENGINE>\engine-probe.ps1" -SetMultiVendor allow`（或 `deny`）记下，以后不再问。
   - 用户不在场（非交互会话，或本技能被别的技能当作一步调用、问不到人）→ 本次按 `deny` 走，不写文件，下次仍会问。
   - 用户想改主意时说一声即可：主会话跑 `-SetMultiVendor allow` / `-SetMultiVendor deny` 改成另一种，或 `-SetMultiVendor unset` 清掉（下次重新问）。
3. **确定参审引擎**：

   | 情况 | 参审引擎 |
   |---|---|
   | 许可 `allow` | 实测可用的全部开启（3 家可用即 `cc + codex + agy` 三方，2 家即双引擎） |
   | 许可 `deny`，或用户不在场 | 只用宿主自家，明确告知用户「多厂商未许可，本次为单侧审核」 |
   | 可用厂商只有宿主自家（不问） | 只用宿主自家，明确告知用户「本机没有其他可用的 AI CLI，降级为单侧审核」 |

   - 传了 `engines=...` 时，只在上表结果里收窄：取其与参审引擎的交集，缺失的要明说。
   - `engines=` 不算多厂商表态：许可未定时照样按第 2 条问；许可为 `deny` 时 `engines=` 里宿主以外的厂商一律不生效，告诉用户「多厂商未许可，`engines=` 里的 <X> 本次不用」。用户要用，就请他改许可（他在当前对话里明说允许，主会话先跑 `-SetMultiVendor allow` 再继续）。
4. **检查审核包**：
   - `ok:false` 且 `error` 为 `"no changes found"` → 问用户要审什么，不乱找目录。
   - `truncated:true` → 最终报告明说 diff 被截断。
5. **判定难度（决定 `agy` 用 `neon` 还是 `carbon`）**：
   - **常规 / 中低难度（`-Difficulty medium` → `carbon` + `high`）**：`file_count <= 3` 且 `diff_bytes < 15000`，且不触及高风险核心区（核心战斗/确定性逻辑、网络协议、存档/支付、打包/构建链路、跨层架构重构）。
   - **高难度（`-Difficulty high` → `neon` + `high`）**：`file_count >= 4`，或 `diff_bytes >= 15000`，或触及跨模块/生命周期/并发/高风险区，或用户显式要求 `tier=neon`。

### Step 1 — 首轮：全部已启用引擎并行独立审核

**必须在同一条消息里同时发出全部引擎的调用**，否则就是串行、白等时间。

1. 为每个需要走外部 CLI 的引擎写 prompt 文件 `<RUN>\<engine>-r1.md`（若本宿主走原生子代理，也喂完全相同的题目），内容 = 拼接：
   - `<SKILL>\references\review-rubric.md` 全文
   - 统一头部：
     ```
     你的阵营：<cc | codex | agy>。finding id 用 <阵营>-01、<阵营>-02 …
     审核包：<RUN>\packet.md（先完整读它）
     仓库根：<仓库根>（你在这个目录下，可只读访问任意文件）
     严格按 output schema 输出 JSON。
     ```
2. 同一条消息里并行派发：
   - **本宿主阵营**（Claude `Agent` 或 Antigravity `invoke_subagent`）：只读执行，把结果写成纯 JSON（UTF-8 无 BOM）存到 `<RUN>\<host>-r1.json`。
   - **所有外部引擎**（PowerShell，**必须后台并行执行**，默认弹出可见终端窗口；用户传了 `hidden` 时才加 `-Hidden`）：
     ```powershell
     & "<SKILL>\scripts\engine\engine-agent.ps1" `
         -Engine <agy|codex|claude> `
         -PromptFile "<RUN>\<engine>-r1.md" `
         -SchemaFile "<SKILL>\references\schema-review.json" `
         -OutFile "<RUN>\<engine>-r1.json" `
         -RepoRoot "<仓库根>" `
         -Difficulty <medium|high> -Effort <high|...> -Label "<engine>-r1"
     ```
     （若用户给了 `tier=neon|carbon` 追加 `-Tier ...`；用户给了 `nofast` 对 codex 追加 `-NoFast`。）
3. 全部返回后读取 `<RUN>\*-r1.json`。任一引擎失败见 §6 降级。

### Step 2 — 配对去重（主 agent 自己算，别派 agent）

把各引擎首轮 finding 做机械配对，写入 `<RUN>\pairing.md`：

- **同文件 + 行号相差 ≤ 3 + 根因描述同一件事** 视为同一问题：
  - **2 方模式**：双发命中 → 直接进 `accepted`（严重度取较高者）；其余进 `contested`。
  - **3 方模式（`cc + codex + agy`）**：
    - `3/3` 全命中 → 直接 `accepted`（标注 `三发命中`，取最高严重度）。
    - `2/3` 双发命中 → 直接 `accepted`（标注 `双发命中 [A+B]`，不再占用交叉轮）。
    - `1/3` 独发 → 进 `contested` 池，交给**另外两个阵营**并行质证。

### Step 3 — 交叉质证轮（循环，上限 `rounds`，默认 3）

**每轮都是全部参审引擎同一条消息并行发出**。

第 r 轮，把当前 `contested` 池里**非本阵营提出**（或仍未收敛且需要本阵营表态/辩护）的 finding 交给对应引擎：

- prompt = `crosscheck-rubric.md` 全文 + 头部（阵营、`packet.md` 路径、仓库根、第几轮、`new_findings` 是否允许非空）+ **待判定 finding 完整 JSON** +（第 3 轮起）**其他阵营上一轮的 `verdict` 与 `reason` 原文**。
- schema 用 `schema-crosscheck.json`，外部引擎走 `engine-agent.ps1` 输出 `<RUN>\<engine>-r{r}.json`。
- **`new_findings` 只在第一个交叉轮（r=2）允许非空**，后面必须是空数组。r=2 新增的 finding 进入 `contested` 池参与后续轮次（交由未提出该 finding 的其余阵营判定）。

### Step 4 — 收敛判定（主 agent 自己算，别派 agent）

每条 `contested` finding 把各参审引擎最新表态映射成**立场**：

| 表态 | 立场 |
|---|---|
| 提出方（首轮）/ `AGREE` | `KEEP@<严重度>` |
| `REJECT` | `DROP` |
| `AMEND` | `KEEP@<amended_severity>` |

- **2 方模式**：
  - `2 DROP` → **dropped**（只计数，不进正文）。
  - `2 KEEP` 且严重度相同 → **accepted**。
  - `2 KEEP` 但严重度不同 → 再跑一轮；仍不一致则取**较高严重度**收敛为 `accepted` 并标注。
  - `1 KEEP + 1 DROP` → 进下一轮。
- **3 方模式**：
  - `3 KEEP` → **accepted**（严重度不一致再辩 1 轮，仍不一致取较高/中位并标注）。
  - `3 DROP` → **dropped**。
  - `1 KEEP + 2 DROP` → 若提出方在看到另外两方的代码反证后仍维持 `KEEP` 而未能推翻反证，可再辩一轮或直接按 `1:2` 记为 `dropped`（附保留意见）。
  - `2 KEEP + 1 DROP` → 带各方最新论据进下一轮；到达上限仍为 `2:1` 时不静默丢弃，进入报告「未收敛分歧 / 多数确认（2/3）」供用户裁决。

**每轮结束打印进度**：`第 r 轮：accepted N / dropped M / contested K`。
`contested` 为空立即提前结束；达到 `rounds` 上限仍有 `contested` 则进报告未收敛区。

### Step 5 — 交付用户

写 `<RUN>\final-report.md` 并在回复里呈现（长报告贴摘要 + 表格 + 路径）：

```markdown
# 交叉审核报告

- 目标：<source> · <file_count> 个文件 · <RUN>
- 参审引擎：<逐引擎列出 engine / model / tier / effort / elapsed_s，取回执真实字段>
- 多厂商许可：<allow | deny | 用户不在场，本次按 deny> · 实测可用：<列表>（不可用的写 <引擎>：<live_error 摘要>）
- 难度判定：<medium (carbon) | high (neon)>（依据）
- 轮次：首轮 + N 个交叉轮
- 结论：一致确认 X 条（BLOCK a / WARN b / INFO c）；否决 Y 条；未收敛/多数分歧 Z 条

## 一、一致确认的问题

### [BLOCK] <title>
- 位置：`file:line`
- 来源：<三发命中 / 双发命中 [A+B] / A 提出 + 其余认可>
- 问题：<detail>
- 触发场景：<failure_scenario>
- 修改建议：<suggestion>

（按 BLOCK → WARN → INFO 排序）

## 二、未收敛分歧 / 多数确认（需你裁决）
| # | 位置 | 争点 | cc 立场 | codex 立场 | agy 立场 |
|---|---|---|---|---|---|

## 三、已否决（仅供参考，不必处理）
| 原 id | 位置 | 提出方 | 被否决的理由 |

## 四、下一步
问题清单以上。要我按第一节的建议动手修吗？（可指定只修 BLOCK）
```

**到此停手**，等用户指示。不要顺手开修。

---

## 4. 硬约束

- **所有参审引擎首轮必须拿到完全相同的 rubric 和 packet**。
- **同轮全部引擎永远并行**：每轮所有调用放同一条消息。
- **首轮完全隔离**：绝不把一侧结论提前透露给另一侧。
- **收敛判定由主 agent 用规则算**，不派额外裁判 agent，主 agent 自己也不插手加 finding。
- **审核者只读**：三个外部引擎的只读都以 `engine-agent.ps1` 注入的只读契约为准，硬拦截只有一部分：`claude` 禁用 `Edit` / `Write` / `NotebookEdit`，`agy` 和 `codex` 没有可用的只读沙箱。`agy` 完成过写文件工具调用时，回执带 `ro_breach` 并判失败。shell 写入脚本看不出来，所以每轮收齐后对比一次工作区（`git status --porcelain` 或 `p4 opened`），和建包时不一致就按越界处理。宿主原生子代理用 prompt 与只读工具约束。
- **外部引擎终端默认可见**：`claude` / `codex` / `agy` 作为外援时默认都在可见终端窗口实时输出过程（开法见 §2），仅在用户显式要求 `hidden` 时才静默。回执 `window` 是 `headless-fallback` 时告诉用户这一轮没开出窗口。

---

## 5. 失败降级

| 情况 | 处理 |
|---|---|
| `engine-probe.ps1 -Live` 实测某引擎不可用（`live` 为 `failed` / `timeout`） | 剔除该引擎，把 `live_error` 里的原因告诉用户（例："codex 实测失败：未登录，本次降级为 cc + agy 双引擎"）；不替用户登录或改 key。只剩宿主自家时明告"降级为单侧审核" |
| 多厂商许可为 `deny`，或用户不在场 | 只用宿主自家，明告"多厂商未许可，本次为单侧审核"，报告头部写明 |
| 某外部引擎运行返回 `ok:false` | 读 `stderr_log` 定性（鉴权失效 / 模型冲突 / 超时 / schema 解析失败）；首轮即挂且无法快速重跑时，其余可用引擎继续完成流程并在报告头部标注降级，不空转 |
| 回执 `ro_breach` 非空（exit 8） | 该引擎在只读包里写了文件。产物仍留在 `out`：先按 `ro_breach` 列出的路径核对并还原工作区，再决定采用这份结论还是重跑，报告头部写明 |
| 本宿主原生 subagent 没写出 JSON | 让它重写；仍失败则由主 agent 仅做纯格式化落盘，不增删判断 |
| 全部引擎首轮都 0 finding | 直接结束，报告"各方独立审核均无发现" |

---

## 6. 产物

`<RUN>` 下留全套证据链：

```text
packet.md                 各方共同的题目
cc-r1.json                CC 首轮（+ .stdout.log / .stderr.log）
codex-r1.json             codex 首轮（+ .stdout.log / .stderr.log）
agy-r1.json               agy 首轮（+ .stdout.log / .stderr.log）
pairing.md                首轮命中配对
*-r2.json …               各交叉轮表态
final-report.md           最终交付
```
