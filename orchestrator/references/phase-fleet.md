# orchestrator 外援编队（SKILL.md §4.6 / §4.7）

> SKILL.md 的分段正文，进入该阶段时整篇读一次；上下文被压缩后按当前阶段重读。章节号与 SKILL.md 的交叉引用一致。

### 4.6 外援编队（`agy` / `claude` / `codex` 多引擎并行，终端可见）

外援编队吃**独立额度池**；用**混合编队**一次 launch K 个并行，不要串行等。只用开工时实测可用、且用户已允许多厂商（§3）的引擎，**默认优先搭配 `agy + cc`**（互为异厂商）；并行包 ≥ 3、主力额度紧张或 L 档需要三端齐审 / 双端设计时再扩派 `codex`。模型按每个包的 `difficulty` 运行时解析（§2.5），外援默认在可见终端窗口实时输出（配置见 [references/engines.md](references/engines.md)）。
**三步**：① 每包一个 prompt 文件 → ② 写 manifest（字段见 engines.md §3；`repoRoot` 必须是**本**工作区根绝对路径，`workDir` 是 `<任务目录>/fleet` 绝对路径）→ ③ 后台 launch + 轮询：

```powershell
# ① launch —— 必须后台运行（脚本自身阻塞到全队收工）
& "<skill>\scripts\engine\agent-fleet.ps1" -Manifest <manifest>
# ② 轮询 —— 只读，不干扰在跑的 agent
& "<skill>\scripts\engine\agent-fleet.ps1" -Status  -FleetFile <task-dir>\fleet\fleet-<id>.json
# ③ 收口 —— 全队 done 后一次性把产物搬进任务目录
& "<skill>\scripts\engine\agent-fleet.ps1" -Collect -FleetFile <...> -Into <task-dir>\xreview
```

**编队纪律**（细节与实测签名见 engines.md §4）：
- **一包一目录**；`role=review|design` 产物落任务目录之外的 sealed 区，收工后 `-Collect` 才搬进来。
- **外援车道 ≤ 6（脚本硬顶），不占宿主名额**（§2.4 第 6 条）：同一回合就绪的外援包进**同一份 manifest**、`maxParallel` 写成包数，不要一包一个 fleet；
  写包同时在跑 ≤ 3。宿主写车道或高阶名额满时，过了 §4.7 三条准入的就绪 dev 包优先投外援。加人前先过 §2.4 第 1 / 2 条。
- **访问档**：不写文件的包 `prompt-ro`（wrapper 注入只读契约），要改文件的包 `write`（注入写契约，仅限规格已写死的包）。
  ⚠️ `prompt-ro` 是契约级只读——三个引擎都没有可靠的只读沙箱（codex 的 `sandbox-ro` 脚本直接拒跑），所以 `role=review|design|probe` 的包收包后也跑一次 §4.7 第 1 条的越界检查。
- **fleetFile 路径写进任务板**「外援编队」区，压缩后靠 `-Status` 恢复全队状态。
- **失败不原样重投**：读 `stderr_log` 定性（噪声与真失败判别见 engines.md §4）→ 缩包规格或改派可用引擎/宿主 agent；
  全部外援起不来 → 明告用户"外援降级"，不静默吞掉。

### 4.7 外援派单开发（`agy` / `codex` / `claude`）与主 agent 复核

规格清晰的包可派给外援。**三条准入全中才派**：① 规格已写死（接口 / 独占文件 / 验收标准可机判）；
② 能独立长跑、不需要快速多轮往返；③ 不依赖本宿主独占工具链（如 Editor bridge / `editor-cli` / 自动化测试 skill）。
边探索边改、需频繁追问、依赖 Editor 交互的包留给本宿主 agent。

**派单 prompt** 与宿主 dev agent 同一套（§4.5；骨架见 convergence.md §6）。写权限包的边界由 wrapper 契约兜底，
**但 prompt 里仍要把独占清单列全**——契约只说边界在哪，清单才说边界是什么。

**主 agent 复核（一票否决，五条全过才收）**，外援产出不因模型强而免检：

| # | 复核项 | 怎么做 | 不过怎么办 |
|---|---|---|---|
| 1 | **越界** | `p4 opened` / `git diff --name-only` 与独占清单求差 | 非空即整包打回 |
| 2 | **闸门** | 不采信自报：要 log 路径 + mtime 晚于该包 launch 时刻 | 缺证据派低阶 runner 复跑 |
| 3 | **独立 review** | 走 §5.1；**永不由同源引擎自评**（如 `agy` 写的包不由 `agy` 审，`codex` 写的包不由 `codex` 审） | 按 §5.2 处置 |
| 4 | **根因优先** | 抽查 nil 守卫 / try-catch / 特例分支绕过——外援看不到项目历史，最容易在这里打补丁 | 按方向性错误处理 |
| 5 | **流日志审计** | 写权限包读一遍 `stdout.log` / `stderr.log` 流日志（thinking / stream-json），确认没顺手动清单外的东西 | 越界即打回 + 降级为宿主重写 |

**外援重修**：`codex` 无会话续接，细节修复 = 重投一个带 finding 全文 + 上一轮改动清单的修复包（`agy` / `claude` 的写包可在修复包里写 `resumeId`——取上一轮回执的 `conversation_id`——续接原会话；只读包不留会话，只能重投）；方向性错误 = 换本宿主或异厂商重写。
