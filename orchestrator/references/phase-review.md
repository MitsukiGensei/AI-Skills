# orchestrator 质量闭环（SKILL.md §5）

> SKILL.md 的分段正文，进入该阶段时整篇读一次；上下文被压缩后按当前阶段重读。章节号与 SKILL.md 的交叉引用一致。

## 5. 质量闭环（每个工作包必经）

```
dev 完成 → 预扫描 → 廉价闸门 → review（档位定强度）→ 细节问题 → 派回原 agent 修 → 复审 → done
              ↘ 不过就打回原 agent            ↘ 方向性错误 → 升档重写（不进修复循环）
```

### 5.0 预扫描 + 廉价闸门（dev agent 完工前自跑，最便宜的两道）

**预扫描**（grep/Glob 自查，比一个 subagent 读千行文件省两个数量级 token）：
改一处同步全引用 / 无残留旧模式 / 多个产出点一致 / 依赖真实存在（配表行、proto 字段、
资源要 probe 验，不是读码猜）。清单细则见 [references/convergence.md](references/convergence.md)。
它**不替代**独立 review（独立性查的是实现者自己的盲区），但把「机械漏改」类 blocker
在昂贵 subagent 之前消化掉。

**廉价闸门**：lint / 编译 / 相关测试 / 自动化测试（有 Unity 时）/ **自有接缝验证**
（接缝登记表里该包为 owner 的每一行，跑其"机判验证"列：grep 全调用方 / luac / wrapper
重生成编译 / guid 反查）/ **本包运行时冒烟**（触及 UI / 场景 / 资产 / 运行时注册的包，§5.5 规则 1）。
- **闸门结果不采信自报**：回报必须附 log 文件路径 + mtime（晚于本轮 dev 开始时刻），
  否则视为未过闸——由 `haiku` runner 独立复跑后才算数。runner 只复跑静态闸门；缺的是运行时冒烟证据时打回原 dev 补跑。
- **越界检查脚本化**：`p4 opened -c <CL>` **∪** `p4 diff -f -sa`（allwrite 下没 `p4 edit` 就改的文件不会
  出现在 `opened` 里）/ `git diff --name-only` 与独占声明求差，非空即打回，
  不靠 PM 肉眼；契约改动无登记表版本行同样按越界处理。
- **不过闸的直接打回原 agent，不进 review**——免费的精确验证先滤掉注定被拒的草稿。
- **测试失败是回路里的一种 blocker，不是终点**：自动化测试 FAIL 记成 `source=autotest`
  的 blocker 流进 §5.2 修复，下一轮重跑。Unity 不可用 → 降级记 `UNVERIFIED`，不算 fail。

### 5.1 review 分级路由（全流程最贵的环节，按**包档**分流）

先生成本轮 diff 工件（`p4 diff -du` / `git diff`，**按该包独占清单取**，不整个 CL 出一份——别的包可能还没写完）落一个 `.diff` 文件，
**所有 reviewer 的输入 = 这份 diff + 验收标准 + 规则路径**，不让每个 reviewer 各自 Read 整模块。
生成后先 `test -s <diff>`：为空即停、不派 reviewer，多半是 CL 号写错。`p4 diff -du` 不输出 `add` 状态文件的内容——对 `p4 opened` 里 action=add 的文件一律单独生成整文件新增 hunk，并进同一份 diff。

**双引擎独立性隔离（一票否决）**：各路 reviewer 的输入与产物目录物理隔离——外援输入单独复制一份（`fleet/<wp>-input.diff`，按包命名），
外援产物先写到任务目录外、全部完成再搬进 `xreview/`（让对侧结论"够不着"，而不是靠"禁读"）。
外援收工前，宿主侧 findings 正文先放 scratchpad、任务板只记「宿主 R0 完成」，收工后再搬进 `packets/<wp>-r<N>-host.md` 并写板。本轮 diff 固定落 `packets/<wp>-r<N>.diff`。
外援 wrapper 写明**反造假契约**（produce or fail）。PM 收外援结论先验真：输出 mtime 晚于启动、有 stdout/stderr 日志链、
内容与对侧首行不同、codex 包不是 `sandbox-ro`（§4.6）；任一不过即作废重跑。

| 包档 | review 强度 |
|---|---|
| **S**（含琐碎改动：配置、改名、几行胶水） | **1 个** `code-reviewer`（或对应宿主中阶 reviewer）单审，**四个视角写进同一份 prompt**（正确性 / 根因-补丁 / 项目规则 / 需求覆盖），不各开一个 agent |
| **M** | **双引擎并行独立审（优先 `agy + cc`）**：本宿主 reviewer 按本节末 ③ terse 契约出 findings（每条带修法与根因归属层），外援编队 `role=review` 包按 `schemas/review-findings.schema.json` 出 JSON（`agy` 按难度选 `carbon`/`neon`，或不可用时由 `codex` 顶替），再走 §5.2 归并收敛；**包过闸即派 review，不等波尾**，只合并同一回合过闸的相邻小包 |
| **L**（核心/高风险） | M 的双引擎（或三引擎：`agy + cc + codex`），每侧再加一个**不同切入角**（一侧正确性 / 根因，另一侧需求覆盖 / 项目规则），仍是各自独立；**确认轮加 1 个 completeness-critic 单镜头**（"前几轮漏了什么"），不重开全套 |

**包档按内容定，不继承任务档**：从 depot 历史 / 参考工程（w3、sp）**搬运还原**的文件、配表 / 图标搬运、改名、文档同步
= 机械包 → 恒按 **S 审**，哪怕任务是 L 档；只有本任务新写的业务逻辑才吃 M/L 双引擎。
**每波宿主侧 reviewer 数 ≤ 该波 dev agent 数**（外援 reviewer 另计），同一回合过闸的相邻小包合并成一次 review。

**不默认走 `/cross-review`**：它的产出没有机器可归并的表态字段，§5.2 归并规则对它不成立；用户显式要求时才用。

**设计意图保真**：reviewer 只拿 diff + 验收标准，不知设计理由。优先把设计意图**编码进验收标准与接口契约**（需求覆盖视角天然验它）；
编不动的架构约束 / 分层意图 → **只在 L 档核心包**加一个 `fable` 档 **design-conformance reviewer**（输入 = 设计文档 + diff，不喂实现者推理），
它是独立的第 N 个 reviewer，**不是 PM 本人**（§1 锚定偏误）。

**reviewer 硬约束三条写进每份 prompt**（细则与各视角要点见 [references/convergence.md](references/convergence.md) §2）：
① 只读本轮 diff + 命中行直接上下文与直接调用方 + 验收标准 / 规则路径，禁止通读未改模块；
② pre-existing 瑕疵至多 INFO，但「因本次改动才需跟改却漏掉」的点是 BLOCK；
③ terse 输出：`[级别] file:line — 根因一句话 — ≤1 行证据 — 修法 — 归属层 — conf=高|中|低`，与本次改动无关的既有瑕疵在级别后加 `(pre)`；无则 `NO BLOCKERS`；随后一行 `BLOCK: N`。reviewer 是 `code-reviewer` 时，`BLOCK: N` 之后照常输出它的 `REVIEW-RECEIPT` 尾行（行数上限不含此行）。这是宿主侧格式；外援编队按 schema 出 JSON。

### 5.2 交叉收敛协议（快速收敛，严禁各说各话）

双引擎的价值在于**两种偏误不重叠**，不在于开辩论会：收敛 = **机械归并 + 至多一轮质证 + 一次实证裁决**，
任何一步不许退化成"我觉得 / 它觉得"。prompt 骨架与归并工作表见 convergence.md §5。

- **Round 0 独立出结论**（各方互不可见）：外援引擎按 `schemas/review-findings.schema.json` 出 JSON，宿主侧按 §5.1 ③ terse 契约逐条输出；**没有修法（`fix`）的 finding 不算 finding**，
  `fix.layer` 必须给根因归属层（code / config-table / asset / proto / third-party / spec，`bug-fix-workflow.md` §修复归属层级）。
- **Round 1 质证（按需，不再必经）**：先按 R0 机判——① 两侧 BLOCK 全部为双侧命中（同 file:line 同主旨，严重度可不同），或两侧都为 0 BLOCK → 不开 R1，收敛轨迹记 `R1-SKIPPED: <①中哪一种>`；② 有单侧 BLOCK → 该条不经 R1，直接交 verifier（见下文实证裁决）。② 只在多侧都有 R0 产出时适用；外援降级（超时 / failed / `--no-fleet` / 同源外援开发包跳过自审且无替补）时，单侧结论即全部结论，BLOCK 与 WARN 直接 accepted 进修复队列（WARN 只有用户明示接受才改为登记"已知风险"）。不开 R1 时其余条目按下表标「R0 默认」的行归并。只有用户要求双方互辩时才开 R1：按 `schemas/review-rebuttal.schema.json` 逐条 `AGREE / PARTIAL / REJECT`，三条硬约束：
  **未表态视同 AGREE**；**不开新战场**（漏掉的 BLOCK 走 `missed_by_other`，至多 3 条）；**无证据的 REJECT 作废按 AGREE 计**。

**归并规则（机械执行，PM 不参与辩论）**。不开 R1 时只用标「R0 默认」的行；含 AGREE / REJECT / needs-probe 的部分只在开 R1 时适用：

| 两侧状态 | 结论 | 动作 |
|---|---|---|
| 双方都提出（R0 默认）/ 一方提出另一方 AGREE（仅 R1） | **accepted** | 进修复队列 |
| （仅 R1）一方 REJECT 且带代码级证据，另一方无反证 | **dropped** | 任务板记一行 `DISMISSED + 依据` |
| 单侧 BLOCK（R0 默认）；双方各持证据对立或任一方 `needs-probe`（仅 R1） | **争议** | 派 verifier 实证，见下 |
| 同一点严重度或根因不一致（R0 默认，即 PARTIAL） | 按**较低严重度 + 较深根因**收编 | 进修复队列，根因以能被证据支撑的那个为准 |
| 单侧 WARN / INFO（R0 默认；外援降级时不适用，见上文 ②），或仅 WARN / INFO 级争议 | **不进 probe** | 记任务板"已知风险"，不阻塞收敛 |

- **实证裁决是终局**：BLOCK 级争议派一个 `opus` verifier（`general-purpose`，只读，≤ 60 轮）对着代码取证（调用链 / 最小复现 / 测试 / runtime probe），
  产出 `accepted | dropped` + 一行证据，两侧不再表态。**每包每轮 R0 归并至多派一个 verifier**（§5.4 终验矛盾、§5.5 第 2 次修复仍失败时的 verifier 另计；同包再要裁决优先 `SendMessage` 复用它），本包全部 BLOCK 级争议（含单侧 BLOCK）交它批量逐条裁，按 severity × confidence 排序取证（Claude 侧 conf 高 / 中 / 低 按 0.9 / 0.6 / 0.3 折算）；**BLOCK 不得溢出成"已知风险"**，verifier 也定不了的 BLOCK 写进「待用户裁决」，不算收敛。
- **修法冲突（`fix_agreement=different`）PM 一次拍板**：① 根因归属层正确（跨层补偿直接淘汰）→ ② 改动面最小 → ③ 合既有惯例；
  写任务板一行，不再征求两侧意见。
- **时限与降级**：外援侧超时或 `state=failed` → 用单侧结论继续，任务板记 `XREVIEW-DEGRADED: <engine> <原因>`，不空等也不当"没问题"。
- **定性派修（拒绝即升档）**：**细节问题**（边界漏判、命名、局部逻辑）→ 发回**原开发 agent**（Claude 用 `SendMessage`、Antigravity 用 `send_message`；原开发者为外援 CLI 时重投修复包或 `-ResumeId`）；**方向性 / 架构性错误** → **不进修复循环**，按原档或升一档**换 agent 重写该包**，finding 附给
  新 agent 当反面参考；拿不准按方向性处理。投机降档包被方向性拒绝 → 记「投机记录」并触发包档升档（§2.3）。
- **修复根因优先**（§1）。测试类 blocker 按 `bug-fix` 方法论；临时埋点按项目 `bug-fix-workflow.md`（写文件不写 console，
  修复确认后清理并 grep 验无残留）。

### 5.3 收敛判定与升级守卫

**复审降档**：细节修复后**不重跑全量 cross-review**——派一个 `sonnet` reviewer（`general-purpose`，不用 `code-reviewer`：窄口径核对不走团队审查内核，提交门记录由 §6 补审统一补齐；prompt 写明只读、只核对 finding，属 §4.4 第 4 条"general-purpose 只在确需全工具时用"的例外）逐条核对
finding 是否闭环 + 修复 diff 有无引入新问题即可（机械核对不需要 opus；它发现新的结构性问题时
再升 opus 单看那一条）；只有修复本身涉及结构性改动时才重跑 cross-review。

**收敛标准**：无未处置的 BLOCK（仍在争议中的也算未处置，必须先过实证分流）、
WARN 已修或已登记"已知风险"或用户明示接受、性能类 finding 已落实、客观闸门全绿。
**一轮干净即收敛**；仅 **L 档**要求再过一个 completeness-critic 确认轮。

**升级守卫**（命中即停，把卡点写进任务板"待用户裁决"并呈报用户，**不许无限空转**）：

| 守卫 | 条件 | 结论 |
|---|---|---|
| 硬上限 | 细节修复循环 > 3 轮（升档重写后重新计数，且至多重写一次） | `CAPPED` |
| 无进展 | 本轮 blocker 数 ≥ 上轮，或同一 blocker（同 file+line+主旨）连续 2 轮复发 | `STUCK` |
| 假设崩 | 修复中发现需求/计划的核心假设不成立 | `HALT`（回 §4.1 重钉需求，或升级用户） |

升级 = 诚实停下 + 输出"卡在哪、试过什么、剩哪些 blocker"，**不是失败**。

多个包可以流水线化：A 包在 review 时，B 包继续 dev，不设全局屏障。

### 5.4 接缝扫描（M/L 档）与终验（仅 L 档）

**接缝验证不等终验**——每包闸门全绿 ≠ 集成通过：错配对每个 agent 都不可见，成品也能跑。
- **owner 闸门时**：该包自跑自有接缝验证（§5.0）。
- **每个波次边界**：派 `haiku` 跑接缝登记表**全表**扫描（grep / luac / wrapper 编译 / guid 反查，
  成本 ≈ 一批 grep），结果写任务板；M 档且包数 ≥2 且登记表非空即必跑。
- **L 档终验**：全部包 done 后派一个 `fable` agent 做跨包集成审视——输入 = **接缝登记表全绿
  证据 + 全量 diff**，而不是从头找缝；并派 agent 跑项目既有闸门（lint / 测试 / 构建）。
  全绿才进 §6。
- **终验结论与前序闭环复审矛盾时不开辩论、不让 dev 反驳**：直接按 §5.2 派 verifier 实证。

终验若仍新发现接缝 → 说明 §4.1.3 的接缝类型枚举漏了一类，补进去。

### 5.5 运行时验证（Editor Play）——前移、分片、缺陷先钉根因

三条规则（依据见 evidence.md §2b）：

1. **验证前移到包闸门**：触及 UI / 场景 / 资产 / 运行时注册（Drequire、ViewDefine、AA 地址）的包，
   完工闸门必含**本包冒烟**（1–3 条本包核心断言，自动化测试 skill 或 `editor-cli` probe），由 dev agent 在**本工作区自己的**
   Editor 上跑（§3 Editor 绑定：先 `verify-project`）。Editor 未开时按 §3 ③ 处理，冒烟等就绪后补跑；启动期间可先进 review，
   但**不进 §6 收口**。
2. **集成验证分片 + 只复测失败项**：波次收尾的跨包运行时验证条目 ≤ 8（只保留跨包链路，包内断言已在
   冒烟里跑过）；条目 > 8 或预计 > 30 分钟 → 拆成多片，每片一个 agent、一次 Play 会话；每条结果
   **即时追加落盘**（§4.2 额度预算）。缺陷修复后**只复测失败项 + 直接相关项**，不从 R1 重跑。
3. **缺陷先钉根因再派修（一票否决）**：验证 agent 报缺陷前必须在 Play 现场完成三件事——
   ① 用**真实调用路径**（真按钮 / 真 handler 注册表 / 真事件）复现 ≥ 2 次，排除 probe 自身的调用约定
   差异；② probe 出根因证据（nil 的是哪个变量、哪一层没走到、资产 meta 哪个字段、prefab 是否模块常驻）；
   ③ 按 [references/convergence.md](references/convergence.md) §7 的缺陷记录格式落盘。
   PM 派修时把该记录整段附给 dev agent，dev 的修复方案**必须引用其中的证据**，不许凭读码猜；
   **同一缺陷第 2 次修复复测仍失败 → 停止派修**，按 §5.2 派 verifier 实证根因，不许第 3 次盲修。
