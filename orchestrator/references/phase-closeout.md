# orchestrator 交付收口（SKILL.md §6）

> SKILL.md 的分段正文，进入该阶段时整篇读一次；上下文被压缩后按当前阶段重读。章节号与 SKILL.md 的交叉引用一致。

## 6. 交付收口（checkout ≠ submit）

**触发**：收敛且未传 `--no-checkout`。升级类结论（`CAPPED` / `STUCK` / `HALT`）**默认不收口**——
代码未收敛，不把半成品塞进 CL；报告里提示"如需暂存，手动 `/p4-checkout`"。

1. **文档同步**：改动涉及模块公开接口（external-api）且工程有 `generate-doc`
   → `/generate-doc sync {module}`。代码是唯一真理。
2. **归入一个新的 P4 pending changelist**：

   | 能力 | 动作 |
   |---|---|
   | 有 `p4-checkout` skill | `Skill(p4-checkout)`——自动处理 edit/add/delete + `.meta` 配对 + 建新 CL |
   | 仅 P4、无 skill | `p4 reconcile` 收集改动 → 建新 CL，description 填需求摘要 + 收敛轮数 |
   | 仅 git | 跳过（各包的检查点 commit 已是收口），报告里注明 |

   新增/删除 C# 脚本**连同 Unity 同名 `.meta`** 一并处理。CL 号写进任务板。
   **补齐提交门记录**（工程有 `.claude/hooks/review-receipt.py` 时；CL 建好之后、下面 工作区池工具 ③ 删锁之前；没有该脚本的工程跳过）：
   跑 `python .claude/hooks/review-receipt.py summary <CL>`，取其中未审或审后改过的 `.lua` / `.cs`（生成物目录除外），派一次 `code-reviewer`（Antigravity / Codex 宿主按 [references/host-adapters.md](references/host-adapters.md) §3 调 `claude` 或补记）
   （model 按 `code-reviewer.md` 的调用方档位表传，读不到就传 `opus`；Agent description 写 `receipt review`）按团队审查内核标准审——prompt 只给 CL 号与文件清单，
   **不加**本 skill 的窄口径约束与行数上限。结论去向：BLOCK 回 §5.2 定性派修，修完重跑 summary（计入 §5.3 细节修复轮数上限）；WARN 写进完成报告「待关注」。
   **CoW worktree 形态补三步**（单 workspace 若用了早锁只做 ①）：① 先 `p4 revert -a -c <WIP CL>` 撤早锁中
   零改动的文件，`p4-checkout` 会把其余已开文件 `reopen` 到新 CL，WIP CL 变空后 `p4 change -d`；② 派到独立
   CoW worktree 的包在**它自己的 client** 里各走一遍本步（不同 client 的文件不能 reopen 进同一个 CL），
   报告按 client 分列 CL 号；③ 从机器级 `_active.md` 删本任务行、运行 `tf.py lock release <task-dir>` 删 `pm-lock.json`（§3）。worktree 本体不由 orchestrator 删除——
   是否 `<池 CLI> worktree rm` 归用户。
3. **绝不 submit**：收口只把改动聚合进 **pending** changelist 供复核，
   提交决定永远归用户。这是一票否决项。
4. **输出完成报告**（模板见 [references/convergence.md](references/convergence.md)）：结论 +
   验收标准达成 + 产出文件 + 收敛轨迹 + **接缝统计**（登记 N 条 / owner 全覆盖 / 波次扫描 K 次 /
   终验新发现接缝 0）+ **待关注**（空实现 TODO / UNVERIFIED 与 UNVERIFIED-EDITOR 断言 /
   视觉副作用 / 已知风险 / 升级类未解 blocker）+ CL 号 + 下一步。
   第一行写「要你定 N 件事：<各件的问题>」或「没有要你定的。要你做：<一句>」（convergence.md §8，冒号不能省）；「待用户裁决」表里还是 `open` 的行逐件列在这里。
   留给后续的事逐条标「建议另开任务」或「并入 <slug>」，同时写进 `packets/handoff.md`。
5. 可选：高频 blocker / 规范缺口 / 新陷阱 → 建议 `/learn` 纳入知识体系。
