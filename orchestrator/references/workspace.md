# orchestrator 工作区与 Editor 细则（SKILL.md §3 / §4.1.2 的命令级细节，用到时读）

## 1. Editor 绑定与自行启动（SKILL.md §3）

- **Editor 绑定（每工作区一个，不排队）**：每个 worktree 开自己的 Unity（首开要等完整导入 `Library/`）。Editor bridge 端口
  自动扫 8090–8100 并按项目路径登记到 Editor bridge 的 registry.json；RuntimeTestServer 自动扫 18091–18100 并把端口写进
  本工程 `Library/runtime_test_server.port`；`Editor bridge 客户端` / `editor-cli` 都按 **cwd 所属项目** 匹配实例。所以：
  ① 任何要碰 Editor 的 agent，cwd 必须在本工作区内；② 进 Play / 改资产前先 `editor-cli verify-project pattern=<本 worktree 目录名>`
  （或读 registry 核对 `path`），dataPath 不匹配一律停手；③ 本工作区 Editor 未开 → **PM 自行启动，不请用户开**（用户裁决 2026-09-07）：先 `tasklist` / registry 确认本工作区确无实例，
  再 `Start-Process '<Hub>\\Editor\\<ProjectSettings/ProjectVersion.txt 的版本>\\Editor\\Unity.exe' -ArgumentList '-projectPath "<工作区根>" <Editor bridge 冷启动参数>'`，
  然后用 `Bash run_in_background` 起一个 `until` 循环等 Editor bridge 的 registry.json 出现本工作区路径（进程退出 / 超时 25 min 同样要退出并报告），
  期间继续做纯文本可做的部分，登记后再 `verify-project`。首开要等 Library 导入，可能很久；同机已有多个 Editor 时照开（内存由用户负责）。
  **仍不借别的 worktree 的 Editor、不排队。** 只有启动失败（进程退出 / 超时 / 许可证）才记 `UNVERIFIED-EDITOR` 并向用户报告原因。
  「同机只能一个 Editor / 8090・18091 端口固定」是旧规则，已失效（2026-09-02 实测三个 worktree 三个 Editor 同时在线：8090 / 8091 / 8092）。
  ④ **归属不是会话常量**：Editor 卡死 → 心跳停 → 被兄弟 Editor 从 registry 清掉 → 端口解析漂移。每一轮 Play 前、每次 Editor 超时/无输出后重跑 `editor-cli health` 核 `editorInstanceId`；看到 `EDITOR_NOT_BOUND` / `WRONG_PROJECT` / `RUNTIME_NOT_BOUND` 停手，禁止换端口继续（实证 evidence.md §3.2 第 8 条）。

## 2. 并行隔离原语（SKILL.md §4.1 第 2 条）

   - **CoW worktree（独立工程）** → 派到**另一个独立 CoW worktree**（再领一个预热成员，各自 client，
     秒级、不传字节）：`<池 CLI> worktree create --repo id:<repoId> --name <包名> --no-parent
     --agent claude|codex|antigravity --prompt "<派工 prompt>" --json`。`--repo` **必须显式给 id**（`<池 CLI> repo list` 查；
     池 CLI 目前不能从 池化 worktree 目录推断 parent，`--worktree active` 会 `selector_not_found`）。
     该 worktree 的包仍登记在本 PM 的任务板（执行者列写 `pool:<worktree 名>`），用 `<池 CLI> terminal read/send`
     或 `ListAgents`/`SendMessage` 收报；它的改动在**它自己的 client / CL** 里，§6 收口时单独列 CL 号，
     不能 reopen 到主 CL。
   - **P4 单 workspace 且 git overlay=有** → 允许 `isolation: "worktree"`（Claude Code git worktree）。
     注意它不是 P4 client：worktree 里的 `p4` 命令仍走父目录 `.p4config` 的 client，而文件不在其 view 内，
     只适合纯读 / 产出物落回主工作区的包。
   - **P4 单 workspace 且无 git**、或任何池化克隆（无 `.git`）→ `isolation: "worktree"` 直接报错，**只能串行**。

## 3. 机器级 `_active.md`（SKILL.md §3 同期任务探测）

**`_active.md` 在任务根下，一个项目一份**：`~/.claude/orchestrator/<项目键>/_active.md`，不在工作区里，也不再按 P4PORT + stream 分文件
（同一台服务器被写成过两个名字，登记拆成两份、机器级计数各算各的）。行里的 client 已能区分 stream；不同 stream 的行只计 agent 额度，
不求文件交集。它只做两件事：跨 worktree 的独占文件可见性、机器级 agent 计数。**不再登记 Editor 占用**（每工作区自己的 Editor），
旧行里的 `editor=` 列读到就忽略。`ListAgents` 列的是本机全部会话（跨 worktree），`SendMessage` 照常可达，但按上文只在两种情况用。
