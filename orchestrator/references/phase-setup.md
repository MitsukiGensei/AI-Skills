# orchestrator 开工准备（SKILL.md §3 的开工细则）

> SKILL.md 的分段正文，进入该阶段时整篇读一次；上下文被压缩后按当前阶段重读。章节号与 SKILL.md 的交叉引用一致。

## 任务目录细则

- **项目键**：读 `~/.claude/orchestrator/projects.md`（一行一个项目：`<项目键> | <判据子串>`），用 `p4 -ztag info` 的 `serverName` /
  `serverAddress` 与 P4PORT 主机名去匹配，任一包含判据即命中（仅 git 项目匹配远端 repo 名）。未命中 = 新项目：键取 P4PORT 主机名首段
  去掉 `-p4` / `-perforce` 后缀（仅 git 取 repo 名），**先追加登记一行再用**。不按 stream / client / 工作区路径分目录。
- **路径一律写绝对路径**：任务目录不在工作区里，subagent / codex 的 cwd 是工作区根，相对路径 `packets/…` 解析不到。
  Git Bash 下取 `T="$(cygpath -m "$USERPROFILE")/.claude/orchestrator/<项目键>"`（`C:/Users/…` 形式，bash 与 python 都认）。
- **slug 在任务根内唯一**：建目录前先 `ls <任务根>`，重名就加后缀（日期或需求文档 token），不复用别的任务的目录。
- **父任务**：本任务承接另一个任务时（交接单或 `handoff.md` 出自它、用户说「接着上次的 X 做」、它的完成报告把这件事列为「建议另开任务」），
  在任务板头部「父任务」行写它的 slug 和承接的是哪一条；没有就写「无」。只记直接父任务，同期活动的任务不算。
- **任务归属**：任务属于任务板「基线 · 工作区形态」行记的那个工作区根 / client——代码改动、WIP CL、Editor 都在那边。
  cwd 不在该根下的会话对这个任务目录**只读**（当 prior 用，§4.1.1）。
- **跨工作区接手**（用户要求在本工作区接着做别的工作区开的任务）：先只读核对原工作区有没有没提交的东西——`p4 -c <原 client> opened`
  + 任务板里的 CL 状态。还有未提交改动，或本工作区还没 sync 到那些 CL（核 haveRev）→ 停下报告，由用户决定；都已到位 → 过 PM 锁守卫，
  把「工作区形态」行改成本工作区，并在「档位轨迹」记一行 `接手：<原根> → <本根>`。

**能力探测**（开工时做，结果记进任务板「基线」）：`p4 info` / `git status` 定版本控制；是否有 自动化测试 skill、lint 工具、`code-reviewer` agent；
按 [references/host-adapters.md](references/host-adapters.md) 识别当前宿主与原语映射。**有则用、无则降级**——降级的是"用哪套工具/规则"，**独立 review 永不降级**。

**本机 AI CLI 实测与多厂商许可（开工必做，一票执行）**：跑 `<skill>/scripts/engine/engine-probe.ps1 -Live`
（`<skill>` = 项目内 `.claude\skills\orchestrator`，项目内没有时用 `%USERPROFILE%\.claude\skills\orchestrator`）。它检查 `claude` / `codex` / `agy` 三个 CLI 装没装，
并各用最低档模型（haiku / luna / hydrogen-low）并行做一次真实往返——装了但没登录、额度用尽、API key 失效的，只有真调一次才看得出。
- **只认回包里 `available` 的引擎**（= 实测答对）。`live` 是 `failed` / `timeout` 的，把 `live_error` 记进任务板，本任务不用它；不替用户去登录或改 key。
- **`multi_vendor.ask_user` 为 true**（可用 CLI ≥ 2 且用户还没表过态）→ 开工回合用 AskUserQuestion 问**一次**：
  「本机可用 <列表>，是否允许把工作包并行派给多个厂商的模型？」并说明各厂商各自计费 / 占各自额度、派出去的需求与代码会发给对应厂商。
  得到回答后跑 `engine-probe.ps1 -SetMultiVendor allow|deny`，写进用户目录的 `~/.claude/orchestrator/engines.json`——所有工作区共用，**以后不再问**。
  用户不在场：本次按 `deny` 推进、不写文件，下次仍会问。
- `consent` = `allow` → 外援车道可用（§4.6），按 §2.5 给每个外援包定 `difficulty`；`deny` → 等同 `--no-fleet`，全部由宿主 agent 承担，
  任务板记 `XREVIEW-DEGRADED: multi-vendor-denied`。用户改主意时说一声即可（`-SetMultiVendor allow|deny|unset`）。
- 可用 CLI 只有宿主自己一个 → 不问，按 `--no-fleet` 走。

**工作区形态探测**（能力探测的一部分；三种形态都是合法输入，结论写任务板「基线 · 工作区形态」行，
后面 §3 同期任务探测 / §4.1.2 隔离原语 / §4.5 早锁 / §6 收口都按它分流）：

| 判据（按序） | 形态 | 含义 |
|---|---|---|
| `p4 info` 通 **且** client root 下有 `<池标记文件>`（工作区池工具的标记文件，或它注入的 worktree-id 环境变量非空） | **CoW worktree（独立工程）** | 工作区池工具 从预热池克隆出的 worktree：**自己的 P4 client、have 表、opened 列表、`Library/` 与 Unity Editor**，与同机其他 worktree 只共享 depot stream 和用户级任务根。cwd 在 root 内的 `p4` 命令经 `.p4config` 都落到本 client；**通常没有 `.git`** |
| `p4 info` 通，无池标记文件 | **P4 单 workspace** | 传统工作区；`git rev-parse --show-toplevel` 成功则再记「git overlay=有」 |
| `p4 info` 不通、`git status` 通 | **仅 git** | 非 P4 项目 |

**CoW worktree = 独立工程（一票否决）**：把它当成另一台机器上的另一个项目来编排（命令级细节见 [references/workspace.md](references/workspace.md)）——

- **边界**同 §1。派工 prompt、外援 manifest `repoRoot` 写**本**工作区绝对路径；manifest `workDir` / fleet outDir 写任务目录绝对路径。
- **Editor 绑定（每工作区一个，不排队、不借别的 worktree 的）**：① 要碰 Editor 的 agent，cwd 必须在本工作区内；
  ② 进 Play / 改资产前先 `editor-cli verify-project pattern=<本 worktree 目录名>`，dataPath 不匹配一律停手；
  ③ 本工作区 Editor 未开 → **PM 自行启动，不请用户开**（启动命令与后台等待写法见 workspace.md §1），期间继续做纯文本可做的部分，
  登记后再 `verify-project`；只有启动失败（进程退出 / 超时 / 许可证）才记 `UNVERIFIED-EDITOR` 并向用户报告原因；
  ④ **归属不是会话常量**：每一轮 Play 前、每次 Editor 超时 / 无输出后重跑 `editor-cli health` 核 `editorInstanceId`；
  看到 `EDITOR_NOT_BOUND` / `WRONG_PROJECT` / `RUNTIME_NOT_BOUND` 停手，禁止换端口继续。
- **跨 worktree 只剩一种耦合：同一 depot stream**。派工前跑一次 `p4 opened -a <独占清单>`：命中别的 client 的 CL → 该文件不进本任务独占清单
  （找本任务独占的替代落点，或登记「待用户裁决」），并在任务板与完成报告点名对方 client / CL。**不发起跨会话文件所有权谈判**；
  `SendMessage` 只在两种情况发、一事一句、无冲突不回复：① 必须改对方 CL 里已开的文件；② 对方明确请求。

**PM 单例锁与 resume 守卫（一票否决，三宿主通用）**：工具重启或异常恢复可能在原进程仍存活时用同一 transcript 再起一个进程。用 `scripts/tf.py lock` 写锁与验活（自动定位当前宿主进程 PID）：

```bash
S=".claude/skills/orchestrator/scripts/tf.py"   # 项目内那份，在工作区根下执行
[ -f "$S" ] || S="$(cygpath -m "$USERPROFILE")/.claude/skills/orchestrator/scripts/tf.py"   # 项目内没有时用 user 级
T="$(cygpath -m "$USERPROFILE")/.claude/orchestrator/<项目键>/<slug>"
# 任务目录建好后第一件事（返回 LOCKED 或 DUPLICATE host=... pid=... alive）
python "$S" lock acquire "$T" --root "$PWD"
# 任何 resume 标记之后的第一条命令（返回 OWNER / TAKEOVER / DUPLICATE）
python "$S" lock check "$T"
```

- **resume 标记**（任一出现即触发守卫）：`No completion record was found for … from the previous session`、
  `Continue from where you left off`、`usage limit has reset`、SessionStart:resume。
- `DUPLICATE` → 本会话是副本：**不派工、不发消息给 subagent、不写任务目录 / CL**，向用户回一行
  「同任务原 PM 进程 <host>:<pid> 仍在运行，本会话为副本，已停止；如需接管请先结束该进程」，然后停下。不去和原会话协商。
- `TAKEOVER` → 原进程已死：重跑 `tf.py lock acquire "$T" --root "$PWD"` 接管锁，再按 §7 中断协议读增量落盘、只重派未完成单元。
- 锁在任务目录里，各工作区共用；§6 收口时执行 `tf.py lock release "$T"` 删除。

**同期任务探测**（与能力探测同时做，结果写任务板"基线"区）：开工前跑两条——`ls -lt <任务根>/*/taskboard.md | head`
（同项目各工作区近期活动的任务；属于哪个工作区看各自任务板「工作区形态」行）+ `p4 opened -a`（别的 client / CL 开着哪些文件——
任务板只说明对方打算改什么，**实际开了哪些文件以它为准**）。
再跑 `python "$S" inbox <任务根>`：列出同项目各任务「待用户裁决」表里还是 `open` 的事，按「父任务」行缩进成树。
有输出 → 开工确认消息末尾加一行「另有 N 件在等你：<slug> <问题>」；只提醒，不代答，不改别人的任务板。
然后在**机器级** `_active.md` 登记一行
`<slug> | <client> | <工作区根> | <CL> | <独占文件集> | agents=<opus/fable 数>/<总数>`，CL 与独占文件集开工时留空、首次派工时补上；每次派工 / 收工更新 agents 列，收口时删除。
派工前与它求交集：独占文件重叠 → 按上文「同一 depot stream」处理；agents 列求和用于 §2.4 第 6 条的机器级名额。

`_active.md` 一个项目一份（`<任务根>/_active.md`），只做两件事：跨 worktree 的独占文件可见性、机器级 agent 计数；
不同 stream 的行只计 agent 额度，不求文件交集。
