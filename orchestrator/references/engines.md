# 外援编队与多引擎派单细则（SKILL.md §4.6 / §4.7 的附录）

外援底座内置于本技能 `scripts/engine/` 目录（[engine-probe.ps1](../scripts/engine/engine-probe.ps1)、[engine-agent.ps1](../scripts/engine/engine-agent.ps1)、[agent-fleet.ps1](../scripts/engine/agent-fleet.ps1)），下文 `<skill>` 指代本技能安装目录。

---

## 1. 引擎探测与派单优先级（一票执行）

开工第一步跑带实测的可用性探测（SKILL.md §3）：

```powershell
& "<skill>\scripts\engine\engine-probe.ps1" -Live                       # 三个 CLI 各用最低档模型真调一次，并行，默认 90 秒超时
& "<skill>\scripts\engine\engine-probe.ps1" -SetMultiVendor allow|deny   # 记录用户对「多厂商并行」的一次性决定；unset = 忘掉、下次再问
```

回包一行 JSON：`installed`（装了的）、`available`（带 `-Live` 时 = 实测答对的）、`engines.<名>.live`（`ok` / `failed` / `timeout` / `not-installed`）与 `live_error`、
`engines.<名>.lowest`（实测用的最低档型号）、`multi_vendor.consent`（`allow` / `deny` / `unset`）与 `multi_vendor.ask_user`。
不带 `-Live` 只做静态检查（装没装、有没有凭证文件），**不能据此判断可用**——登录过期、额度用尽、key 失效都查不出来。
决定存在 `%USERPROFILE%\.claude\orchestrator\engines.json`，所有工作区共用。2026-12-11 本机实测三个 CLI 均 `ok`，耗时 4–10 秒。

根据实测的 `available` 列表、`consent = allow` 与当前宿主阵营决定外援组合：

1. **默认主搭档：优先 `agy + cc`**
   - Claude Code 作宿主 → 外援优先派 **`agy`**（Google Gemini）。
   - Antigravity（Gemini 模型）作宿主 → 外援优先派 **`claude`**（Anthropic Claude）。
   - Antigravity（选用了 `claude-*` 模型）作宿主 → 宿主属于 `cc` 阵营，外援优先派 **`agy`**（纯 Gemini，`scripts/engine/agy-model.ps1` 自动排除 `claude-*` 与 `orchestrator`）。
   - Codex CLI 作宿主 → 外援优先同时派 **`agy` + `claude`**。
2. **扩派 `codex` 的触发条件（重负载扩编）**
   - 当波次并行包多（同波待派外援/独立包 ≥ 3 个）、`agy` / `cc` 并发或额度吃紧、或 L 档核心包需要**三引擎独立审查/双端对等设计起草**时，将可用池中的 **`codex`** 纳入 `agent-fleet.ps1` 混编执行。
3. **可用性降级**
   - 若 `agy` 或 `claude` 某一方不可用而 `codex` 可用，自动用 `codex` 顶替异厂商位置并写入任务板；若全部外援均不可用，任务板记 `XREVIEW-DEGRADED: no-external-engine`，绝不静默吞掉。

---

## 2. 难度判定与各引擎恒定配置

每次派单先判定工作包复杂度（`difficulty`），再映射到各引擎默认参数（外援模型均在运行时动态解析，技能里不写死代号）：

四档 `difficulty` 与 SKILL.md §2.5 的复杂度一一对应：`trivial`（琐碎）/ `low`（机械）/ `medium`（常规）/ `high`（高阶）。下表只列后两档的参数；
前两档：`trivial` → `agy` hydrogen-low（effort 恒 low；目录里没有 hydrogen 时回落 carbon-low）｜`codex` 最新 sol 档（luna 档在 `codex exec` 里调不了工具，2026-12-11 实测一次编造答案、一次回"无法访问文件"，只用于开工的登录实测）｜`claude` haiku；`low` → `agy` carbon（配 `effort: medium`）｜`codex` 最新 sol 档｜`claude` sonnet。
**agy 的 Orchestrator 多模型池（可选，仅写包）**：规格写死的常规档长写包可在 manifest 里显式写 `"model": "gemini-pro-orchestrator"`。2026-12-11 对比（同一份 6 文件实现任务，68 条隐藏测试，每组 2 次）：四组全部 68/68；墙钟 carbon-high 478 / 498 秒，orchestrator(Carbon) 223 / 204 秒，neon-high 222 / 248 秒，orchestrator-neon 190 / 242 秒。即常规档换用它约快一倍，高阶档没有差别；任务偏易，质量差异测不出来，所以不改默认。`role=review|design` 的 agy 包写非纯 Gemini 型号会被 `agent-fleet.ps1` 拒绝。
`codex` 以前不分难度一律旗舰，v1.10.0 起 `trivial` / `low` 都走 sol，`medium` / `high` 仍是旗舰；目录里没有对应档时回落旗舰。

| 引擎 | `difficulty: medium`（常规包 / M 档 review） | `difficulty: high`（高阶：核心开发 / 设计 / 终验） | 默认 effort / 关键参数 |
|---|---|---|---|
| **`agy`** | **`carbon` 档**（如 `gemini-4-carbon-high`） | **`neon` 档**（如 `gemini-4-neon-high`） | 默认 **`high`**（关键 L 档设计/终验可显式 `effort: "xhigh"`）；不传 `--effort` 参数，深度编在 slug 里；stdin 喂 prompt + `stream-json` |
| **`claude`** | `opus` | `opus`（或显式 `model: "fable"`） | 默认 **`high`**；`-p --output-format stream-json --verbose --include-partial-messages --no-session-persistence --disable-slash-commands`，只读时禁用 `Edit,Write,NotebookEdit`；默认 `disableAllHooks`（见 §4） |
| **`codex`** | `gpt-*-astra`（`codex-model.ps1` 解析） | `gpt-*-astra` | 默认 **`high`**（按需 `ultra`/`max`）；`service_tier=priority`、thinking 流开、`--ignore-user-config --skip-git-repo-check` |

**所有外援在控制台命令行中默认可见**：`engine-agent.ps1` 与 `agent-fleet.ps1` 默认为每个外援包开一个**可见终端窗口**实时流式输出工作过程，同时把原始流与错误镜像落盘到 `stdout.log` / `stderr.log`。仅当用户显式指定静音时才传 `-Hidden`。

窗口的开法：屏幕上有 Windows Terminal 窗口时开新标签页（`wt.exe -w 0 new-tab`）；没有就用 `conhost.exe` 开独立控制台窗口。宿主由 工作区池工具 这类无控制台的启动器拉起时，`wt` 和 `Start-Process powershell` 都不会出窗口（2026-12-03 实测），所以不走这两条。每个包的回执 `window` 字段记实际方式：`wt-tab` / `console-window`（另带 `window_visible`）/ `hidden` / `headless-fallback`。看到 `headless-fallback` 说明没开出窗口、已退回后台运行，要告诉用户。

---

## 3. 混合编队 manifest 与三步命令

manifest 落 `<task-dir>/fleet/wave1.json`（兼容旧路径 `<task-dir>/codex/fleet-wave1.json`）；路径用正斜杠；`repoRoot` 填**当前**工作区根绝对路径，`<task-dir>` 用 `~/.claude/orchestrator/<项目键>/<slug>` 绝对路径：

```json
{
  "repoRoot": "<工作区根>",
  "workDir": "<task-dir>/fleet",
  "maxParallel": 3,
  "packets": [
    {
      "id": "wp-03",
      "engine": "agy",
      "role": "dev",
      "difficulty": "high",
      "effort": "high",
      "promptFile": "<task-dir>/fleet/wp-03.md",
      "allowWrite": true,
      "timeoutSec": 3600
    },
    {
      "id": "wp-04",
      "engine": "codex",
      "role": "dev",
      "difficulty": "high",
      "promptFile": "<task-dir>/fleet/wp-04.md",
      "allowWrite": true,
      "timeoutSec": 3600
    },
    {
      "id": "rv-w1-agy",
      "engine": "agy",
      "role": "review",
      "difficulty": "high",
      "effort": "high",
      "promptFile": "<task-dir>/fleet/rv-w1.md",
      "schemaFile": "<skill>/schemas/review-findings.schema.json"
    }
  ]
}
```

逐包可选字段：`engine`（`agy | claude | codex`，缺省取 `manifest.defaultEngine` 或 `agy`）、`difficulty`（`trivial | low | medium | high`，默认 `high`；按 SKILL.md §2.5 逐包判定，别全留默认）、`tier`（`auto | neon | carbon`）、`effort`（默认 `high`）、`model`（默认 `auto`）、`access`（`auto | sandbox-ro | prompt-ro | write`）、`allowWrite`、`schemaFile`、`addDirs`（数组，可写多个；不存在的目录记入回执 `add_dirs_missing`）、`keepHooks`（仅 `claude`，默认 `false`）、`timeoutSec`（默认 3600）、`outDir`、`repoRoot`。

```powershell
# ① launch —— 必须后台运行（脚本自身阻塞到全队收工，每个包弹可见终端标签页）
& "<skill>\scripts\engine\agent-fleet.ps1" -Manifest "<task-dir>/fleet/wave1.json"
# ② 轮询 —— 只读，不干扰在跑的 agent
& "<skill>\scripts\engine\agent-fleet.ps1" -Status -FleetFile "<task-dir>/fleet/fleet-<id>.json"
# ③ 收口 —— 全队 done 后一次性把产物搬进任务目录
& "<skill>\scripts\engine\agent-fleet.ps1" -Collect -FleetFile "<...>" -Into "<task-dir>/xreview"
```

---

## 4. 编队纪律与实测签名

- **一包一目录 + 物理隔离**：`role=review|design` 产物落 `$env:TEMP\orchestrator-sealed\<fleetId>\<id>`，全队收工后 `-Collect` 才搬进任务目录（`schemaFile` 存在时收集为 `<id>.json`，否则 `<id>.md`）。
- **永不同源互审**：`agy` 写的开发包不由 `agy` 审；`codex` 写的开发包不由 `codex` 审；`claude` 写的开发包不由 `claude` 审。
- **访问档与沙箱坑**：
  - `codex >= 0.150` 下 `-s read-only` 拦截一切子进程却 exit 0 交空报告 → 非写包自动走 `prompt-ro`（注入 `contracts/read-only.md`）；显式要 `sandbox-ro` 时脚本拒跑。
  - `agy` 不写文件走 `--sandbox --dangerously-skip-permissions --disable-slash-commands` + 只读契约；写文件走 `--mode auto --dangerously-skip-permissions --disable-slash-commands` + 写契约；`--add-dir` 自动放行 prompt 文件所在目录，其他目录写进 `addDirs`。
  - **`agy` 的只读只靠契约**：`--sandbox` 和 `--mode plan` 实测都拦不住文件工具和 shell 写入（2026-12-03，agy 1.5.22）；不带 `--dangerously-skip-permissions` 能拦住写，但最终回复为空，不能用。脚本审计流日志：非写包里完成过写文件工具调用（agy 自己状态目录下的除外）→ 回执 `ro_breach` 列出路径、`ok:false`、exit 8，产物保留。shell 写入审计不到，非写包收包后同样对比一次 `p4 opened` / `git status --porcelain`。
  - `claude` 只读走 `--disallowedTools Edit,Write,NotebookEdit` + 只读契约（Bash 仍可写，同样靠契约）；子进程自动剥离嵌套 `CLAUDECODE` 变量。
  - **`claude` 外援默认不跑 hooks**（`--settings {"disableAllHooks":true}`）：用户级 SessionStart 提示会让它去跑清单外的命令、写清单外的文件，宿主的状态上报 hook 也会把它当成用户会话。项目的写入守卫 hook 因此同样不生效，和 `agy` / `codex` 外援一致，越界与规则靠收包复核。确实要项目 hooks 时给该包写 `"keepHooks": true`。
- **契约文本在 `scripts/engine/contracts/*.md`，所有 `.ps1` 保持纯 ASCII**（规避 PS 5.1 ANSI 解码中文乱码）。
- **日志审查**：`agy`（`stream-json`）与 `claude`（`stream-json`）的每步工具调用记录、`codex` 的 thinking 流都完整保存在 `stdout.log` / `stderr.log`，写权限包收包时照 `SKILL.md` §4.7 核验是否越界。
- **codex 噪声过滤**：`rmcp::transport … 127.0.0.1:8080/mcp` 连接失败是 Unity 未开时的本地 MCP 噪声，不影响执行；`Not inside a trusted directory` 才是真失败（wrapper 已带 `--skip-git-repo-check`）。
