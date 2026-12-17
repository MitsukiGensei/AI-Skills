# orchestrator 实证与依据（SKILL.md 的附录，只在追溯依据时读）

SKILL.md 主干只保留规则与机制；实测数字、论文出处、修订史与事故数据放在这里，避免每一轮都把它们重读一遍。

---

## 1. UCL 2026 七条失效模式 ↔ 本 skill 防线（原 SKILL.md §2.4 表）

真并行是本引擎的产能来源，也是它最容易自毁的地方。下表左列是 UCL 2026
（arXiv 2608.16801，1902 次评分运行 + 244 次密封复现，模型钉死 sonnet-4-6）实测到的
结构性失效，右列是本 skill 里对应的**机制**——不是提醒，是流程里必须踩到的那一步。
**每开一个新 agent（Claude 或 codex）前，把右列自查一遍。**

| 失效模式（实测） | 数字 | 本 skill 的防线 |
|---|---|---|
| **接缝无主则断** | 8 步链：2/4 人 9/10 成功，8 人 **0/10**；10 次运行**每次都讨论了**舍入约定、**每次都没解决** | 接缝登记表每条恰好一个 owner；M/L 档波次 1 派工前登记表为空 = 不许派工（§4.1.3） |
| **薄规格 / 闲置 agent 是通信噪声源** | 8 人分布式里 4 个没拿到规格的 agent 发了**全队 62%** 的消息（13.7 vs 8.4 条/人） | 不派薄包：规格写不满的包并入相邻包；每个 agent 必须持有完整包规格 + 它拥有/消费的接缝行（§2.4 第 2 条、§4.5 派工 prompt） |
| **"协调者"头衔不产生领导力** | 冲突拆分成功率：4 人协调者 8/10 vs 扁平 12/20（p=0.42）；8 人扁平持平或更好；密封复现同样为零效应 | PM 的作用力来自**拆解与登记表**，不来自头衔：矛盾靠 oracle 裁定后写进契约列（§4.1.1），不靠"我是 PM"喊话 |
| **文件通道的收益是有条件的** | 分布式任务强制文件：output token −42%、消息 134→26；**链式任务反而 +10~17%** | orchestrator 本就是链式 + file-first，**因此不再叠加任何新的文件纪律**（§4.1.3）；只有当任务形状是"知识被切碎给多人"时才加文件通道 |
| **够得着的路径就会被够** | 密封复现：80% 打开诱饵测试文件、66% 翻别人的 prompt、61% 读清单——**prompt 里没让它们这么做** | 双引擎评审物理隔离：codex 编队一包一独立目录，review/design 产物默认落任务目录**之外**，全队收工后才 `-Collect`（§4.6 / §5.1） |
| **加人不等于加产能** | 16 人与 8 人消息量持平（47.0 vs 46.8，斜率 0.00）；链式 16 人平均度只有 0.28 | 名额按车道算（SKILL.md §2.4 第 6 条；v1.9.0 前是「每波在跑 agent ≤ 6」）；并行度由**任务形状**决定而非档位；顺序因果链一个 agent 端到端做完（§2.1 / §4.4.3） |
| **单次运行 = 样本量 1** | 开放式协调格 27 格里 13 格跨会话不可复现（指数 1.76 vs 2.44）；链式格几乎完美复现 | 不从 n=1/2 推政策：投机命中率"降半"而非"连续 2 次即停"（§4.3）；失败不原样重试，先诊断再缩规格或换人（§7） |

---

## 1b. 并行度的外部依据（v1.9.0 新增）

| 来源 | 实测 / 原文 | 本 skill 的对应 |
|---|---|---|
| Kim et al., *Towards a Science of Scaling Agent Systems*（Google Research，arXiv 2512.08296v3，260 个配置） | 可并行任务多 agent **+73%~+81%**，顺序任务 **−39%~−70%**；错误放大：无协调的独立并行 17.2×，集中式 orchestrator 4.4×；固定预算下超过 3–4 个 agent 单 agent 推理质量明显下降；实验以 3 个子 agent 为主，最多探到 9 | 并行度看任务形状（§2.1）；所有产出过 PM 闸门与独立 review，不做无协调并行；写车道 ≤ 4（§2.4 第 6 条） |
| Anthropic, *How we built our multi-agent research system*（2025-06） | 伸缩规则写进 lead 的 prompt（简单 1 个、对比 2–4 个、复杂 10+）；lead 一次并行拉起 3–5 个；同步等一批是瓶颈；子 agent 产出落外部存储、只回轻量引用；编码任务的可并行度低于研究任务 | 形状 → 派几个写在 §2.1；派工按拍（§1）；≤ 8 行状态块 + 报告落盘（§3） |
| Claude Code sub-agents 文档（2026-12 读取） | 单会话默认至少可同时跑 20 个 subagent，默认后台运行、完成后通知；很多 subagent 各回详细结果会占大量上下文 | 平台容量不是瓶颈，名额由额度与任务形状定；回报收窄 |
| Antigravity `/swarm` 文档 | 不设 worker 上限；brief 写明拥有什么、不得碰什么、完成标准；配额耗尽时暂停而非重试 | 派工 prompt 的独占清单与验收标准（§4.5）；撞限不重试、车道减半（§2.4 第 6 条） |

没有任何来源给出「一个 lead 能有效管几个 worker」的定量数字；读车道 6、机器级 12、撞限减半都是经验初值，按 `tf.py metrics` 的 `parallel:` 行回看调整。
本机取数（2026-12-11，11 月以来 7 个会话）：派工消息 79% 只派 1 个；平均并发 1.3–5.1；任务板「本任务 6/6」出现不到 1%、「opus/fable 3/3」约 18%；
单派里约 62% 是 review / 复审；派出的 agent 约 60% 是 opus。结论：卡住并行的是拆包宽度、响应式单派与高阶名额，不是总数上限。
完整研究见 项目内研究报告 `<研究目录>/2026-12-11-orchestrator-parallelism.md`。

---

## 2. 修订史与实测签名（v1.1.0–v1.15.0，原 SKILL.md §参考）

- Destefanis & Aste, *When Agents Coordinate: Measuring Coordination in Multi-Agent AI Coding*,
  UCL, 2026 — https://arxiv.org/abs/2608.16801 （1902 次评分运行 + 244 次密封复现，模型钉死
  sonnet-4-6）。v1.1.0（2026-08-27）依据其四个结构性发现（接缝无主则断 / 闲置 agent 制造 62%
  通信 / 文件通道的条件收益 / 单次运行 = 样本量 1）与本地 16 次 taskforce 运行实证，修订
  §2.1 §3 §4.1 §4.3 §4.4 §4.5 §5.0 §5.1 §5.4 §6 §7。
  v1.2.0（2026-08-31）把这些发现固化成 **§2.4 七条防线**（每开一个 agent 前自查），并在
  真并行落地（§4.6 codex 编队 / §4.7 派单开发 + 复核 / §5.2 交叉收敛协议）时逐条对齐：
  越界翻看 → 编队一包一目录 + sealed 区；协调者头衔无效 → 归并规则机械化、PM 只在修法冲突时
  一次拍板；加人不等于加产能 → 并行上限与"规格写满了吗"前置自查。
- v1.2.1（2026-09-01）：§0 增「交接」入口模式——接收其他 skill（首个是 P4 团队 skill `profiler-analysis` Step 5）
  产出的交接单，定档起点 / recon / 收口约束由交接单预填；方向恒为"团队 skill → user 级 taskforce 带降级链"，
  本 skill 不反向引用调用方。
- v1.3.0（2026-09-01）：复盘同日并行的两个 L 档任务（`task-d` 5h+ / `task-e` 3h+，
  用户评价"很简单的任务跑了很久"）。墙钟大头不在写代码（两边各约 1h）：单 Editor 被两任务串行争用
  （一方纯等 55 分钟）、运行时验证放最后且单 agent 串行 16 项（4 轮 Play、2h20m）、缺陷未钉根因连修 3 次 +
  假缺陷派修再撤回、两会话 47 个 agent 几乎全 opus 同时撞 session limit、跨会话误 `p4 revert`、同源文档
  全量重 recon、一句话需求自动展开成 L 档。修订：§2.1 范围先于档位（MVP）、§3 独占资源登记 + 任务板
  Editor/在跑行、§4.1.1 recon 用 Explore + delta、§4.2 额度预算 + 增量落盘、§4.4 在跑计数、§4.5 P4 归属
  守卫 + Editor 状态、§5.0 冒烟入闸门、§5.3 闭环复审降 sonnet、§5.4 终验矛盾直接 verifier、
  §5.5 运行时验证前移 / 分片 / 缺陷先钉根因、§7 等待与中断协议；`references/convergence.md` §7 缺陷记录格式。
- v1.4.0（2026-09-01）：适配 工作区池工具 / 池化 worktree **P4 多 client 工作区**（ReFS 卷上从预热池 CoW 克隆出的 worktree，
  同机同 stream 多个 P4 client 并存、无 `.git`），同时保持 P4 单 workspace / 仅 git 形态原有行为：§3 工作区形态探测 +
  任务板「工作区形态」行 + `_active.md` 迁到机器级按 server+stream 分文件；§4.1.2 隔离原语按形态分流（多 client →
  独立 CoW worktree；`isolation: "worktree"` 仅限有 git overlay 的单 workspace）；§4.5 早锁（多 client 必做）；
  §4.6 manifest 示例去硬编码路径 + codex stderr 噪声过滤；§5.0 越界检查并入 `p4 diff -f -sa`；§6 多 client 收口三步。
  实测签名（2026-09-01，`<池根>\workspaces\<项目>\<worktree>`）：client root 下 `.p4config` 逐目录路由正确、
  `池化 worktree verify` 通过、`codex exec --skip-git-repo-check -C <root>` 在未信任路径正常执行，不带该 flag 直接拒跑；
  `<池 CLI> worktree current/show --worktree active` 在 池化 worktree 目录返回 `selector_not_found`（派单须显式 `--repo id:`）。
- 实测签名（2026-09-07，codex-cli 0.153.4 / gpt-6-astra；2026-08-31 0.150.1 / gpt-5.6-sol 同）：`exec` 下 `effort=ultra` 正常收敛；
  gpt-6-astra 在 codex-cli ≤ 0.150.1 被 400 拒绝（"requires a newer version of Codex"），须 `npm i -g @openai/codex` 升到 0.153.4+
  （旧注释"ultra 在 exec 下不可用"已作废）；`-s read-only` **拒绝一切子进程**
  （`dir` 亦 `blocked by policy`）却仍 exit 0，只读评审必须走 `prompt-ro`（§4.6）。
- v1.5.0（2026-09-02）：复盘同日并行的三个 CoW worktree 任务（`task-a` / `task-b` / `task-c`，
  10:35–12:36 撞 session limit，零收口；数据见本文 §3）。根因：① 工作区池工具 在 11:20 / 11:27 用同一 transcript 重起进程而
  原进程未退出，三个 PM 各被复制成 2–3 份，副本按中断协议重派同一批 subagent；② 三个 fable PM 0 次 compact、上下文 460–520K；
  ③ recon 全用 general-purpose 而非 Explore；④「单 Editor 排队」假设已过期（三个 worktree 三个 Editor 同时在线）。
  修订：§3 重写为「CoW worktree = 独立工程」（边界 / 每工作区 Editor 绑定 / 只剩 depot 耦合）+ PM 单例锁与 resume 守卫；
  §1 PM 只在本工作区活动 + 上下文预算；§2.1 审计型需求两段式；§2.4 表格移 evidence.md；§4.1.1 recon 一律 Explore + delta 限本工作区；
  §4.2 机器级预算 + PM 模型 + agent 预算行；§4.4 / §4.5 prompt 读文件纪律 + Editor 绑定；§5.1 机械包恒 S 审 + reviewer ≤ dev；
  §5.5 / §6 / §7 去掉 Editor 排队、中断协议先过锁；`references/convergence.md` §7.1 前置改为 Editor 绑定验证。
- v1.5.1（2026-09-07）：用户裁决「Editor 未开时由 agent 自行启动，不推给用户」——§3 ③ / §4.5 / §5.5 / §7 / 任务板模板同步；`UNVERIFIED-EDITOR` 只在启动失败时使用。
- v1.6.0（2026-10-13）：用户裁决「任务文档（含交接文档）从工作区里的 `.taskforce/` 改到用户级目录，同项目各工作区合并共用」。§3 落点改为
  `~/.claude/taskforce/<项目键>/<slug>/` + 项目键登记表 `projects.md` + 任务归属与跨工作区接手；`_active.md` 并入任务根（一个项目一份）；
  PM 锁随任务目录跨工作区生效；§1 / §3 边界与 §4.1.1 delta 放开读共享任务根（prior 不是现状）；§4.5 派工 prompt 带任务目录绝对路径。
  原项目六处 `.taskforce/` 的 54 个目录当日迁入，当时的迁移清单 `_migrated-2026-10-13.md` 已不存在（2026-11-30 核实）。
- v1.6.1（2026-11-30）：依据 项目内研究报告 `<研究目录>/2026-11-30-antigravity-swarm-taskforce.md` 的 P0 修订——§1 改板小脚本失配须非零退出；§3 写板搭车下一次派工、回合结束前落盘，压缩后 `Read` 当前阶段章节（正文压缩后只重挂前约 20,000 字符），/compact 只在请用户拍板时提示；§5.1 diff 判空，Claude 侧 terse + 修法 + 归属层、codex 侧 JSON；§5.2 R1 按机判跳过、单侧 BLOCK 直进 verifier（每包一个 verifier 批量裁，BLOCK 不溢出成已知风险），归并表分「R0 默认 / 仅 R1」；§5.3 窄口径复审改用 general-purpose；§6 收口补齐提交门记录（.lua/.cs，按 code-reviewer 档位表）；新增 `scripts/tf.py metrics`（运行度量，按 message.id 去重，运行结束后手动跑）。
- v1.7.0（2026-12-03）：全面升级为三端引擎——新增 `references/host-adapters.md` 支持 Claude Code / Antigravity CLI / Codex CLI 三端作 PM 宿主；外援升级为 `agy` / `claude` / `codex` 混合编队（`scripts/engine/`，运行时动态解析最新模型，默认优先 `agy + cc`、重负载扩派 `codex`，且默认弹可见控制台窗口实时输出）；`scripts/tf.py` 扩展三端 PM 单例锁与用量统计；并移除对包外 `_engine` 目录的硬依赖，实现自包含打包。
- v1.8.0（2026-12-11）：用户裁决「skill 改名为 `orchestrator`，并搬进项目」。skill 目录 `skills/taskforce/` → `skills/orchestrator/`，项目内 `.claude/skills/orchestrator/`（P4 受控）与 user 级 `~/.claude/skills/orchestrator/` 各一份、内容一致；任务根 `~/.claude/taskforce/` → `~/.claude/orchestrator/`（两个路径经目录联接指向同一处，旧文档与 memory 里的旧路径仍可解析）；sealed 区 `taskforce-sealed` → `orchestrator-sealed`；WIP CL 描述前缀同步改名；`tf.py` 文件名不变，`metrics` 同时识别新旧两个 skill 名的注入记录。本条之前的修订史与事故数据保留当时的名字 `taskforce`。
- v1.9.0（2026-12-11）：依据 项目内研究报告 `<研究目录>/2026-12-11-orchestrator-parallelism.md`（Google / Anthropic 多 agent 研究 + 本机 7 个会话取数，建设 / 对抗双轨审查）提高有效并行度——§1「派工按拍走，每拍派满」取代「能并行的放同一条消息」；§2.1 任务形状行改成「形状 → 派几个」，删去「能由一个 opus 完成的不派第二个」；§2.4 第 6 条把「每波 ≤ 6 / 高阶 ≤ 3」改为写 4 / 读 6 / 外援 6 / Editor 1 四条车道（高阶合计仍 ≤ 3，机器级宿主 8 → 12），并成为并行上限的唯一出处；任务板「在跑」行改「派工拍」行、工作包表加「前置」列；subagent 回报从 ≤ 30 行改为 ≤ 8 行状态块 + 报告落盘；§5.1 review 过闸即派、diff 按包独占清单取；§7 等待期预写后继包派工单；外援同回合的包进同一份 manifest；`tf.py metrics` 新增 `parallel:` 行。审查后没有采纳：二级 lead（嵌套 subagent）、agent teams、总数上限提到 12 以上、recon 拆片上限放宽；Workflow 承接机械大批量核对留待有样本后再评。
- v1.10.0（2026-12-11）：用户要求两条——① 任务开始先判定本机有哪些 AI CLI 且**实测**可用，多个可用时问一次是否多厂商并行并存档；② 派单按包复杂度动态选模型是本引擎最核心的能力。落地：`engine-probe.ps1` 新增 `-Live`（claude haiku / codex luna / agy carbon-low 并行真调一次，答出固定口令才算可用）与 `-SetMultiVendor allow|deny|unset`（存 `~/.claude/orchestrator/engines.json`）；SKILL.md §3 能力探测改写为「本机 AI CLI 实测与多厂商许可」，任务板基线加「引擎」行；新增 §2.5「包复杂度 → 模型」（四档判据 + 宿主与三家外援的对照 + 先降 / 再升 / 拆难点三条动态规则），原 §4.2 的模型表并入；外援 `difficulty` 增加 `trivial` 档，`codex` 从「一律旗舰」改为 trivial → luna、low → sol、medium / high → 旗舰（`codex-model.ps1` / `claude-model.ps1` / `agy-model.ps1` / `engine-agent.ps1`）。实测签名：本机三个 CLI `-Live` 均 ok（4.1 / 7.0 / 9.8 秒）；四档解析结果 haiku｜carbon-low｜gpt-6-luna、sonnet｜carbon｜gpt-6.2-sol、opus｜carbon-high｜gpt-6.2-astra、opus｜neon-high｜gpt-6.2-astra。没有实测的：CLI 未登录 / key 失效时的 `failed` 分支（本机三个都是登录状态）。
- v1.11.0（2026-12-11）：用户要求精简。SKILL.md 43.5K → 37.6K 字符：删正文里的实证旁白、已失效旧规则说明与旧参数 / 旧路径兼容说明；合并重复规则（工作区边界、Editor 自启、根因优先、不派薄包、PM 模型各留一处）；Editor 启动命令、隔离原语命令、`_active.md` 细节移到 references/workspace.md。删 references/codex.md、scripts/codex-*.ps1 四个旧薄包装、顶层 contracts/（与 scripts/engine/contracts 重复）、本文件 §4 的 v1.4.0 原文备份。规则本身未改。
- v1.12.0（2026-12-11）：用户问精简后是否仍超出压缩重挂范围、能否分段按需加载。SKILL.md 37.6K → 18.4K 字符，只留每回合都用的规则（§0–§2、任务板模板与压缩纪律、锁守卫、§4.2 / §4.4 / §4.5、§7、参数）加一张「分段加载」路由表；其余原文不改，按阶段拆到 references/phase-setup.md（开工探测）、phase-plan.md（§4.1 / §4.3）、phase-fleet.md（§4.6 / §4.7）、phase-review.md（§5）、phase-closeout.md（§6）。未实跑：分段后各阶段文件是否每次都被读到，要靠后续任务观察。
- v1.12.1（2026-12-11）：分段后的纸面演练（两个只读 opus agent：冷启动走全程、压缩后从 review 阶段恢复）。两次都按路由表读到了对应阶段文件。按演练列出的问题改：phase-review 的必读时机提前到首次派工前；开工顺序写成「定目录 → 加锁 → 其余探测」；补 lock check 的 OWNER / UNLOCKED、压缩不算 resume 标记、resume.md 丢失重建；任务板模板加 WIP CL 行；§2.5 理清「机械档不再投机降档」「reviewer 模型不高于 dev 判定档」「恒按 S 审只限无新业务逻辑的包」；review 产物按包命名并规定外援收工前宿主结论不进任务目录；§4.1 第 4 条去掉与第 3 条矛盾的「造桩」。
- v1.12.2（2026-12-11）：外援派工实测。6 包混编（claude / codex / agy 各 2，maxParallel 6）27 秒全部完成；codex(sol) 与 agy(carbon-medium) 写包在临时目录各写对一个文件。发现 codex 的 luna 档调不了工具（读文件一次编造、一次拒绝），`trivial` 改为与 `low` 同走 sol，luna 只留给 engine-probe 的登录实测。
- v1.13.0（2026-12-11）：跟进 agy 的审查，逐条核实后修：① 外援续接断链——agent-fleet.ps1 不读 manifest 的 `resumeId`、回执不带 `conversation_id`，claude 写包带 `--no-session-persistence` 无法续接；修后实测 claude / agy 写包第二轮都接回原会话。② agy 模型过滤把 hydrogen 档滤掉——放开 hydrogen，`trivial` 改走 hydrogen-low（实测能读文件，12 秒）。③ tf.py 找不到宿主进程时锁在瞬时父进程上——改为锁最近的非 shell 祖先进程（该分支本机走不到，未实测）。④ agent-fleet 缺省引擎 codex → agy。⑤ 文档残留（≤30 行回报、Editor 登记、codex 降级 / REJECT）与任务板模板「恢复须知」行。未采纳或暂缓：agy 的 orchestrator 多模型池、AGY 宿主 run_workflow、Claude Agent Teams、claude CLI 预算 / 降级参数，见当次会话结论。
- v1.13.1（2026-12-11）：agy Orchestrator 多模型池对比实验（数据见 engines.md §2）。结论：常规档写包可显式选用（约快一倍），不改默认；agent-fleet.ps1 新增守卫，agy 的 review / design 包只接受纯 Gemini 型号。
- v1.14.0（2026-12-15）：依据 项目内研究报告 `<研究目录>/2026-12-15-orchestrator-inbox-task-tree.md`（飞书文章《不要淹死在聊天框里》源深读 + 本机 20 张任务板取数；建议未经对抗审查，用户要求直接落地）补 PM 对用户这一段的结构。① 任务板「已知风险 / 待用户裁决」拆成「待用户裁决」表（问题 / 提出 / 状态 / 答复，状态 open / 已答 / 撤回）和「已知风险 / 假设 / 备忘」区——取数：该区 161 行里写给用户定的 24 行，其中 20 行看不出答没答；② convergence.md 新增 §8 请用户拍板的写法（标题即问题、现在的做法、为什么要你定、选项各改多大、建议、参考），消息第一行写「要你定 N 件事」，波次播报与完成报告同此；③ 任务板头部加「父任务」行，phase-setup 写填法，§4.1.1 delta 先读父任务——取数：20 张板 6 张有承接关系、写法 4 种、最长 3 层；④ `tf.py inbox <任务根>` 跨任务列出 open 的待裁决项并按父任务缩进，挂在同期任务探测上，退场条件写在脚本注释里；旧格式任务板不解析，只报张数；⑤ 任务板头部加「用户原话」行，开工确认把原话和 PM 补的背景与假设分开列。区名沿用「待用户裁决」，references 里原有引用不用改。SKILL.md 18.6K → 18.8K 字符。自测：`tf.py inbox` 用 9 张假任务板覆盖父子三层、父任务缺失、成环、旧格式、表头缺列、转义竖线、CRLF / LF；纸面演练一次（sonnet agent 只读改后的 skill，走到开工确认并模拟用户答复）：任务板与确认消息符合新模板，答复前解析出 2 件 open、答复后 0 件。演练另报出 5 处本次范围外的既有含糊点（S 档跨介质时的档位判定、「都达标的取舍」算不算要问、「顺便看看」类需求怎么处理、S 档不开 recon 时独占文件路径谁来查、已知现状不足以判断独占冲突），未改。
- v1.14.1（2026-12-15）：用户问 v1.14.0 的拍板项能不能接到 工作区池工具的「AI 工作总台」。查本机总台插件：会话停下时它读最后一条消息，按文字认「要你定 N 件事：」「要你做：」并在名片上挂横幅（带冒号才认）。v1.14.0 定的第一行没有冒号，用插件本体的识别函数实测返回 null。改 convergence.md §8：第一行写「要你定 N 件事：」加各件事的问题，只要用户动手的事写「要你做：」，注明这是总台认的格式；完成报告模板、phase-closeout、SKILL.md §7 波次播报同步。另加一句：允许用 AskUserQuestion 的三种情况下，工程里有带 `ask` 子命令的决策卡工具 时先建决策卡，用户可在总台里直接点选。没有新增机制，没有改总台插件。自测：演练 agent 按改后的 §8 重写三条消息，识别函数的结果是确认消息识别为「要你定 2 件事」并带出两个问题、没有事要定的波次播报不触发、完成报告识别为「要你做」。未验证：总台界面上横幅的实际样子没有截屏；不属于任何群的决策卡在总台里答复后送回会话这一段没有实跑；总台插件改了识别写法时这里要跟着改，没有自动检查。任务树没有接进总台（总台按会话出名片，没有任务父子这一层）。详见研究报告「落地状态 · 接入 AI 工作总台」。
- v1.15.0（2026-12-15）：用户要求总台里的「要你定 N 件事」带上每一件拍板项，并在总台里加一个「任务板」面板（右键小人打开，内容是待用户裁决和任务树），先改本 skill 再改总台插件。本 skill 这边：① 「待用户裁决」表加「选项」「建议」两列，convergence.md §8 写明各列写法（选项写成「字母 + 空格 + 标签：一句后果」，用 `<br>` 隔开；要用户填值的留空）；② §8 写明用户在总台面板里答复后会收到的消息格式与处理（改成已答后继续；slug、件号或状态对不上不采用）；③ `tf.py inbox` 解析选项、建议、工作包表、头部的任务档 / 目标 / 用户原话和 pm-lock.json，新增 `--json`（schema 1）；④ `scripts/testdata/taskboards/` 一组样例任务板加 `expected.json`，`scripts/test_tf_inbox.py` 对答案——总台插件自己解析任务板（它不运行工作区里的脚本），两边用同一组样例对同一份答案；⑤ PM 锁的 sessionId 补上 Antigravity 的会话 id。旧的五列表照常解析（列按表头名字找）。自测：样例对答案通过；v1.14.0 的 9 张假任务板与真实任务根（21 张，其中 1 张带锁）解析正常。总台插件一侧的改动不在本仓库，见研究报告「落地状态」。

---

## 2b. 其他实证签名（从 SKILL.md 正文移出，按日期）

- **2026-08-20 stale 闸门自报**：WP-03 自报"编译 PASS"是 stale 查询，被相邻包实测撞出 FAIL → SKILL.md §5.0「闸门结果不采信自报，要 log 路径 + mtime」。
- **2026-08-20 接缝错配对每个 agent 都不可见**：一个共享 prefab 被某包改动后炸穿了另一模块的相机，"全部前序轮次零感知"，到终验才发现 → §5.4 接缝扫描 + 终验。
- **2026-08-24 codex 抄对侧结论**：codex 把同目录已存在的 Claude 侧结论文件 逐字抄成自己的结论，显式禁读写了仍被违反 → §5.1 双引擎产物物理隔离（"够不着"）。
- **2026-09-01 误 revert 兄弟 CL**：共享 workspace 下误 `p4 revert` 兄弟 CL 的 `WorldMapModule.lua`，对方丢一行 Drequire → 闭环复审报"进大世界必崩" → 两边各返工一轮
  → §4.5 P4 归属守卫（`p4 revert` 只许 `-a -c <本任务 CL>`；`change N ≠ 本任务 CL` 一律不动）。
- **2026-09-01 终验与复审矛盾开辩论**：fable 终验判 `CardStatusCtrl` 控制器不存在 vs r2 复审判存在 → WP-C 反驳 → PM 再亲自查，三段往返本可一次 runtime probe 定案 → §5.4 直接派 verifier。
- **2026-09-01 运行时验证形态**（原 SKILL.md §5.5「问题形态」）：

  **问题形态**（实证 2026-09-01 `task-d`）：全部代码收敛后才派一个 agent 在一次 Play 里
  串行跑 16 项；每发现一个缺陷 = 派修 + 重进 Play 复测一整轮（10–30 分钟）；共 4 轮 Play、2h20m，
  占任务总墙钟 45%。其中 emoji 面板一个缺陷**连改 3 次都不对**（显式 AddSubView → 换 Find 根节点 →
  真根因是 handler 未包 `checkModuleStep`，每次错修烧一轮复测）；驻防面板"首开崩"是验证 agent 自己的
  调用约定错（`func(H, params)` vs `func(params)`）造出的**假缺陷**，派修 → 复测 → 撤回白烧一轮。

---

## 3. 事故数据：2026-09-02 三个 CoW worktree 并行任务

三个 worktree（`<池根>\workspaces\<项目>\taskforce-…-{A,B,C}`）各起一个 `/taskforce` 会话，
需求同形：「拆解策划案 → 逐条验证 → 查漏补缺（→ checkout）」。10:35 开工，12:36 三会话同时撞 session limit，15:11 恢复后又撞。
三个任务全部定 L 档、零收口。数据来自 `~/.claude/projects/<ws>/<session>.jsonl` 与 `subagents/*.jsonl` 的 usage 字段。

### 3.1 用量（PM 全部是 claude-fable-5-1；subagent 为 opus-5 / sonnet-5）

| 会话 | PM 轮次 | PM cache-read | PM cache-write | PM output | PM 上下文峰值 | compact 次数 | subagent 数 | subagent cache-read | subagent output |
|---|---|---|---|---|---|---|---|---|---|
| wt-A `task-a` | 339 | 112.9M | 4.2M | 0.94M | 520K | 0 | 12 | 481M | 1.26M |
| wt-B `task-b` | 314 | 96.2M | 3.0M | 0.78M | 463K | 0 | 23 | 446M | 1.30M |
| wt-C `task-c` | 253 | 82.8M | 1.2M | 0.45M | 517K | 0 | 11 | 433M | 0.83M |
| 合计 | 906 | 292M | 8.4M | 2.17M | — | 0 | 46 | 1.36B | 3.39M |

### 3.2 根因链

1. **PM 进程被复制**（11:20 与 11:27 两次，工作区池工具 用同一 transcript 重起 `claude`，原进程未退出）：wt-A 三份、wt-B 两份、wt-C 两份。
   副本看到 harness 的「No completion record was found for N background agents from the previous session」，按 §7 中断协议给
   **同一批 subagent id** 发「续跑」——WP-DATA / WP-EDIT / WP-BAR 各被驱动 2–3 次；wt-B 的 WP-A / WP-B / WP-C 各被派两份，
   多出 5 个重复 recon 与一个「对比两套 WP-B 候选」的 opus reviewer；wt-A 两个新文件被两个 WP-BAR 实例交替覆写。
   11:20–12:00 窗口 PM 轮次翻 2–3 倍（wt-A 150 轮 / 40 分钟）。随后 11:37–11:55 三个会话共发 65 条 `SendMessage` 排查「谁是副本」。
2. **PM 上下文无上限**：起步 107K（72KB SKILL.md + lark-doc skill + CLAUDE.md/rules + skill_listing），单调涨到 460–520K，0 次 compact。
   增量来源：Bash 回显 234–253K 字符 / 会话、任务板整篇 heredoc 重写 25–42 次（49–68K 字符）、Agent prompt 27–59K 字符、
   SendMessage 8–31K 字符、wt-C PM 直接 `Read` 94K 字符源码。
3. **recon 用 general-purpose sonnet**（11 个，每个 100–229 轮，`cat` 整文件），≈ 370M cache-read，占 subagent 总量 27%。
4. **dev agent 无预算**：WP-BAR 646 轮（含副本驱动）/ 183M cache-read；WP-A 副本 278 轮 / 69M；WP-02a 284 轮 / 65M。
5. **review 叠加**：wt-A 3 个 dev 包 → 6 个 Claude reviewer + 4 个 codex review 包；「还原两个 Lua 文件」被审出 15 条 BLOCK。
6. **单 Editor 排队假设过期**：三个 worktree 各有 `Library/`，Editor bridge 的 registry.json 同时登记三个 Editor（8090 / 8091 / 8092），
   但任务板仍写「Editor need-play，排队于 task-a 之后 / 候选 worktree-unity 或 <另一个工作区路径>」。
7. **跨工作区泄漏**：wt-A PM 引用 另一个工作区的路径 123 处（搬上一轮 recon 当 prior、合并旧 `_active.md`）；wt-C PM 读别的项目目录的 memory。
8. **Editor 归属漂移**（wt-C，20:50–21:40）：本工程 Editor 8092 在 `asset_refresh` 后主线程卡死 → 心跳停 → 兄弟 Editor 每 5 次心跳的 stale 清理（registry 的 last_active>120s）把 8092 从 Editor bridge 的 registry.json 删掉 → `editor-cli` 的端口解析在路径匹配落空后**硬回退 8090**、runtime 端口在本工程未进 Play 时**硬回退 18091** → `entry_flow`/`lua`/`poll`/`verify-project` 全部跑在 wt-B 工程上，直到 `verify-project` 报 `WRONG_PROJECT: …wt-B…` 才发现；agent 把会话开头一次 `verify-project` 的结论当成了常量。修法：`editor-cli` 去掉两处回退、每进程首次 editor 调用按 `/health.instanceId` 校验归属；规则落到项目的 Unity Editor 规范（多 Editor 实例归属一节） + 自动化测试 / Editor 自动化 skill + 本 skill §3 Editor 绑定 ④。

### 3.3 对应修订

见 SKILL.md §参考 v1.5.0。
