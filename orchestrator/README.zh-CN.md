# orchestrator — 任务落地引擎（项目经理模式）

[English](README.md) | **中文**

> 本技能原名 `taskforce`，1.8.0 版改名为 `orchestrator`。修订史与事故数据里保留了当时的名字。

## 作用

把一个需求从「一句话描述」推进到「可提交的 P4 pending changelist」的编排型 skill。主 agent 只当**项目经理（PM）**：定档、拆包、并行派工、仲裁、验收，自己尽量不写代码；写代码的是宿主侧 subagent 和外援 CLI。全程状态落在任务板文件里，扛得住高频上下文压缩。

核心设计：

- **三端都能当 PM**：Claude Code、Codex CLI、Antigravity CLI 都可以作为宿主跑 PM，各宿主的工具对照（派工、独立审查、隔离派单、收口补审）写在 `references/host-adapters.md`。
- **三家外援混编**：开工先实测本机有哪些 AI CLI 真能用（`claude` / `codex` / `agy` 各真调一次，答出固定口令才算可用），多个可用时问一次用户是否允许多厂商并行并存档。外援默认优先 `agy + claude`，重负载再扩 `codex`；一份 manifest 并行拉起多个包，每个都在可见的控制台窗口里实时输出。
- **按包复杂度选模型**：四档判据（trivial / low / medium / high）对应宿主与三家外援各自的模型，运行时动态解析最新型号；规则是先降档起草、审不过再升档、难点单独拆出来。
- **档位自动挡**：按触及文件数、跨介质层数、契约变更、风险区自动定 S / M / L 档。小需求降到轻量档（一个 dev agent + 一次单审），大需求才展开多波并行；换挡由客观触发器驱动，不凭感觉。
- **派工按拍走，每拍派满**：写 4 / 读 6 / 外援 6 / Editor 1 四条车道，高阶模型合计 ≤ 3。卡住并行的通常是拆包宽度和响应式的单派，不是总数上限。
- **边界靠 prompt，不靠沙箱**：Windows 上 Codex CLI 的只读沙箱会拒绝一切子进程，却仍然正常退出、交出一份空报告。所以 wrapper 在 prompt 顶部自动注入只读契约或写契约（`scripts/engine/contracts/`），手写的派单文件想漏也漏不掉。
- **独立 review 收敛**：reviewer 一律全新、只读、只喂 diff + 验收标准，不喂实现者推理。S 档单审四视角；M / L 档由宿主侧与外援对同一份 diff 各自独立审，再按 JSON schema 做一轮质证：每条 finding 必须带证据、根因、归属层和具体改法，沉默视同同意，没有证据的否决作废，谁都不许开新战场。留下的按固定表归并，只有真僵持才进实证 probe。
- **交叉审核物理隔离**：两侧结论先写到任务目录之外，两边都完成后再搬回来。把「不准看对方结论」换成「够不着对方结论」。
- **状态外置，任务目录在用户级**：任务板落在 `~/.claude/orchestrator/<项目键>/<task-slug>/taskboard.md`（唯一 SSOT），同一项目的所有工作区共用一个任务根。压缩后重读任务板和当前阶段的说明即可断点恢复。
- **分段加载**：`SKILL.md` 只放每回合都用的规则（约 19K 字符），其余按阶段拆到 `references/phase-*.md`，进入阶段前才读。这样压缩后重新挂载的正文放得下。
- **每条接缝都有主**：包与包之间的接口在任务板的接缝登记表里各占一行，登记唯一 owner、契约、一条可机判的验证方式和版本历史。第一波派工前登记表填不满就不派。owner 包在过闸门时验自己的接缝，每个波次边界再扫一遍全表。
- **顺序活不拆，薄包合并**：后一步的含义取决于前一步时，整条链交给一个 agent 做完。规格写不满的薄包并入相邻包。
- **只认证据，不认自报**：闸门结果必须附上时间戳晚于本轮开工的日志，否则先由便宜的 runner 重跑一遍。越界改动靠把实际改动清单和独占声明求差来抓。
- **验证前移**：触及 UI / 场景 / 资产 / 运行时注册的包，在自己的闸门上先过本包冒烟，跑在本工作区自己的 Editor 上。报缺陷必须带真实调用路径的复现和根因证据；同一缺陷第二次修复仍失败就停止派修，交给实证 probe。
- **一个工作区就是一个工程**：先探自己跑在哪种形态（从工作区池写时复制克隆出的 worktree / 传统 P4 单 workspace / 纯 git），再决定隔离原语、早锁与收口方式。worktree 形态下一切读写留在本工作区，和兄弟工作区唯一的耦合是同一条 depot stream。
- **PM 是单例**：开工写一把带进程号的锁（`tf.py lock`），每次 resume 标记后重新核对。原进程还活着，本会话就自报是副本并停下。
- **把要用户拍板的事单独列出来**：任务板有「待用户裁决」表（问题 / 选项 / 建议 / 状态 / 答复），消息第一行写「要你定 N 件事：」。`tf.py inbox` 可以跨任务列出所有还没答复的事项，并按父任务缩进成任务树；`--json` 给工作台插件之类的外部工具读。
- **有预算，因为账户是共享的**：每个派出去的 agent 都带轮次与时间预算，到点就落盘并回报做完了什么、还剩什么；长跑 agent 每完成一个单元就追加落盘，被打断后只重派没落盘的部分。
- **checkout ≠ submit**：收口只把改动聚合进 pending changelist 供复核，提交决定永远归用户（一票否决项）。

## 这些协作规则从哪来

1.1.0 版（2026-08-27）依据 UCL 的论文《When Agents Coordinate: Measuring Coordination in Multi-Agent AI Coding》（Destefanis & Aste, 2026，[arXiv:2608.16801](https://arxiv.org/abs/2608.16801)）——它测量了 1,902 次多 agent 编码运行——再结合我们自己多次 taskforce 运行的观察，修订了派工、闸门与审核规则。影响规则的几条发现，用大白话说：

- **团队在没人管的接缝上断掉。** 一个 8 步的链式任务，2 人和 4 人团队 10 次成功 9 次，8 人团队 10 次全败。败因每次都是某条约定（那次是舍入规则）落在两个 owner 之间无人持有——每个团队都讨论过，没有一个解决。所以有了「每条接缝恰好一个 owner」的登记表。
- **没活干的 agent 制造了大部分通信。** 8 人团队里，4 个没有自己规格的 agent 发出了 62% 的消息。所以「宁少勿闲」：薄包合并，不为并行度好看去拆。
- **顺序活最好在一个脑子里和解。** 把「后一步含义取决于前一步」的活切给两个 agent，两半约定就得靠消息来回谈；一个 agent 端到端做，脑内就对上了。所以顺序因果链不再拆包。
- **文件协作只在消息成为瓶颈时才划算。** 共享文件策略在消息密集的 8 人场景里省了约 42% 的输出 token，但在链式任务上反而多花 10–17%。taskforce 本来就是文件优先，所以契约变更只加一行登记 + 一行指针消息，不再叠加任何新的文件纪律。
- **够得着就会去看。** 在 sealed 复现里，80% 的运行去翻了没让它们看的评分材料，66% 读了其他 agent 的私有 prompt。所以交叉审核的结论写到对方物理上够不着的地方，而不是靠一句「禁止读」。
- **单次运行只是样本量 1。** 同一配置跑两次，消息量可以差 15 倍。所以投机记录改为「某领域被方向性拒绝 → 该领域投机比例降半」，而不是「两次即停」；卡死的 agent 也不允许不带诊断地原样重试。

1.2.0 版（2026-08-31）把这些发现固化成一张**每开一个新 agent 前先自查**的清单，并在落地真并行时逐条对齐：codex 编队一包一独立目录、审核产物在全队收工前封存在任务目录之外（够得着的路径就会被够）；归并规则机械化、PM 只在修法冲突时一次拍板（"协调者"头衔测不出任何领导力）；加人之前先过并行上限和"这个包的规格写满了吗"（16 个 agent 的消息量和 8 个一样多）。

1.3.0 到 1.5.0 版（2026-09-01/02）的改动不来自论文，来自我们自己的复盘：一次任务把 Editor 验证全堆在最后，4 轮 Play 占掉 45% 的墙钟；以及某天三个并行任务同时撞上账户 session limit、零收口。代价记在 `references/evidence.md`，改出来的结果就是上面那几条运行时验证、工作区形态、PM 锁与预算规则。

1.6.0 到 1.15.0 版（2026-10 至 2026-12）同样来自自己的使用：任务目录挪到用户级、同项目各工作区共用；改名 orchestrator；外援从只用 Codex 扩到三家混编并支持三端宿主；用本机 7 个会话的派工数据提高有效并行度；为了让压缩后的重新挂载放得下，把 `SKILL.md` 拆成分段加载；最后补上用户拍板项与任务树的结构。每一版的依据和实测签名都在 `references/evidence.md`。

## 使用方式

### 安装

把本目录整体复制到技能目录（用户级或项目级二选一）：

```powershell
# 用户级（对所有项目生效）
Copy-Item -Recurse orchestrator "$env:USERPROFILE\.claude\skills\orchestrator"

# 项目级（仅对某个项目生效）
Copy-Item -Recurse orchestrator "<项目根>\.claude\skills\orchestrator"
```

Codex CLI / Antigravity CLI 作宿主时，按各自读取 skill 的方式指向同一个目录即可（见 `references/host-adapters.md`）。

### 触发

- 显式：`/orchestrator <需求描述或需求文档路径>`
- 自然语言：提到「落地需求」「把这个功能做完」「组一个开发小队」「拆任务并行开发」「让 codex / antigravity / claude 一起干」等，只要意图是把一个需求实施到可交付并闭环质量，都会自动触发。
- 交接：另一个 skill 已经做完分析并产出交接单时，把交接单路径作为参数传入，定档与 recon 由交接单预填。

### 参数

| 参数 | 默认 | 说明 |
|---|---|---|
| `--verify` | 关 | 收敛验证模式：改动已做好（手改 / 其他工具产出），跳过定档与拆包，直接对当前未提交改动跑 review 收敛 + 收口 |
| `--no-test` | 关 | 廉价闸门跳过自动化测试（仅静态闸门） |
| `--no-checkout` | 关 | 跳过 P4 收口 |
| `--engine=LIST` | `auto` | 外援策略：`auto`（实测可用且用户已允许多厂商后，优先 `agy + cc`，重负载扩 `codex`）/ `agy` / `cc` / `codex` / `all`；用户记录为 `deny` 时不生效 |
| `--fleet=N` | 按包数 | 外援车道并行上限（脚本硬顶 6，不占宿主名额） |
| `--no-fleet` | 关 | 不用外援：开发全由宿主 agent 承担，review 退化为单引擎（任务板记 `XREVIEW-DEGRADED`） |

档位不设参数——自动判定，用户一句话（如「这个走 L」「WP-05 按 S 审」）即可手动覆盖。

### 依赖

- **必需**：一个能派 subagent 的宿主（Claude Code 的 Agent / SendMessage，或 Codex CLI / Antigravity CLI 的对应能力）；Python 3（`scripts/tf.py`）。
- **可选，有则用、无则降级**：外援 CLI（`claude` / `codex` / `agy`，登录后可用；`engine-probe.ps1 -Live` 实测）、专用审查 agent、自动化测试与 lint 闸门、P4 checkout skill、工作区池工具、Unity Editor bridge。
- 外援脚本假定 Windows + PowerShell 5.1，并刻意保持纯 ASCII：PowerShell 5.1 会把无 BOM 的 `.ps1` 按 ANSI 代码页解码，脚本里的非 ASCII 字面量会变成乱码——所以 prompt 契约的正文放在 `scripts/engine/contracts/*.md`，由脚本以显式 UTF-8 读回。

## 文件结构

| 文件 | 说明 |
|---|---|
| `SKILL.md` | 技能主体：每回合都用的规则（PM 契约、档位、包复杂度 → 模型、任务板模板、锁守卫、派工、长程节奏、参数）和分段加载路由表 |
| `references/phase-setup.md` | 开工：项目键与任务目录、能力探测、AI CLI 实测与多厂商许可、工作区形态、Editor 绑定、PM 锁、同期任务探测 |
| `references/phase-plan.md` | 钉需求与拆包：recon、独占文件、接缝所有权、粒度、投机起草 |
| `references/phase-fleet.md` | 外援编队与派单准入、复核 |
| `references/phase-review.md` | 预扫描与闸门、review 分级、交叉收敛、升级、运行时验证 |
| `references/phase-closeout.md` | 收口：文档同步、归入 pending CL、提交门补审、完成报告 |
| `references/convergence.md` | 收敛回路的 prompt 骨架、归并工作表、缺陷记录格式、请用户拍板的写法与完成报告模板 |
| `references/engines.md` | 外援引擎细节：模型解析、manifest 形态、窗口方式、实测数据与噪声过滤 |
| `references/host-adapters.md` | 三端宿主的工具对照与收口补审的跨宿主处理 |
| `references/workspace.md` | 工作区形态的命令级细节：Editor 启动与绑定、隔离原语、`_active.md` |
| `references/evidence.md` | 规则的来处：论文七条失效模式对照、带实测签名的修订史、事故数据 |
| `schemas/review-findings.schema.json` | Round 0 findings 的形状：证据、根因、归属层、具体改法 |
| `schemas/review-rebuttal.schema.json` | 唯一一轮质证的形状：对每条 finding 一个表态 |
| `scripts/tf.py` | `lock`（PM 单例锁）/ `inbox`（跨任务列出待裁决项与任务树，`--json`）/ `metrics`（运行度量，含并行度） |
| `scripts/test_tf_inbox.py`、`scripts/testdata/taskboards/` | `tf.py inbox` 的样例任务板与期望输出 |
| `scripts/engine/engine-probe.ps1` | 探测本机 AI CLI；`-Live` 真调一次；`-SetMultiVendor allow\|deny\|unset` 存多厂商许可 |
| `scripts/engine/agent-fleet.ps1` | 按 manifest 并行跑多个外援包；`-Status` 轮询，`-Collect` 全队收工后把产物搬回任务目录 |
| `scripts/engine/engine-agent.ps1` | 跑一个外援包（`-Engine codex\|agy\|claude`，访问档、续接、schema 输出） |
| `scripts/engine/*-model.ps1` | 三家各自的模型解析（按难度档取最新型号） |
| `scripts/engine/window-runner.ps1` | 在可见控制台窗口里直播外援输出（由 engine-agent 拉起，不手动调用） |
| `scripts/engine/contracts/` | 注入外援 prompt 顶部的只读契约与写契约 |
