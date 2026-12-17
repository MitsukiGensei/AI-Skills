# cross-review：多模型交叉代码审核

[English](README.md) | **中文**

让 Claude（`cc`）、OpenAI Codex（`codex`）、Google Gemini（`agy`）几个不同厂商的模型独立审同一批改动，再互相质证到结论收敛，只把经受住交叉检验的问题交给用户。默认只审不改代码。
执行细节写在 `SKILL.md`，本文件给人看：它是什么、怎么用、由哪些部分组成、怎么维护。

> 三问：**触发** = 用户说「交叉审核 / 让 codex 也审一遍 / cross-review」，或其他技能在每项改完时调用；**消费** = 用户按报告第一节修问题，或调用方把报告发回原修改者；**退场** = 本机长期只剩一家可用的 AI CLI，或项目改用别的多模型审查机制时删除本技能。

## 安装

把本目录复制到 `<项目根>\.claude\skills\cross-review`（项目级）或 `%USERPROFILE%\.claude\skills\cross-review`（用户级）。

## 怎么用

在项目工作区的会话里说一句即可：

- 「交叉审核一下这次改动」：审当前未提交改动（git 工作区，没有 git 时取 P4 opened）。
- 「cross-review src/ui/foo_view.lua」：只审这些路径。
- 「cross-review engines=cc,codex rounds=2」：在许可范围内收窄引擎、限制交叉轮数。

开工时主会话先跑 `scripts/engine/engine-probe.ps1 -Live`，对本机 `claude` / `codex` / `agy` 各用最低档模型做一次真实调用，只用答对的。实测可用的厂商有两家以上、且用户还没表过态时，问一次是否允许以后多厂商并行（各厂商各自计费，待审代码会发给对应厂商），答案记在用户目录的 `%USERPROFILE%\.claude\orchestrator\engines.json`，与 `orchestrator` 技能共用，以后都不再问。不允许时只用宿主自家做单侧审核。

改主意：

```powershell
# 项目级安装（cwd = 项目根）；用户级安装换成 $env:USERPROFILE\.claude\skills\cross-review\...
& .claude\skills\cross-review\scripts\engine\engine-probe.ps1 -SetMultiVendor allow   # 或 deny；unset = 清掉，下次重新问
```

## 组成

| 文件 | 作用 |
|---|---|
| `SKILL.md` | 主会话的执行流程：参数、实测与许可、建包、首轮独立审、配对、交叉质证、收敛、报告、降级 |
| `references/review-rubric.md` / `schema-review.json` | 首轮审核题目与输出格式 |
| `references/crosscheck-rubric.md` / `schema-crosscheck.json` | 交叉质证题目与输出格式 |
| `scripts/make-packet.ps1` | 生成各方共用的审核包 `packet.md`（取改动顺序：`-Paths` > `-Ref` > git 工作区 > P4 opened；`-Paths` 在没有 git 时给整文件） |
| `scripts/engine/engine-probe.ps1` | 引擎实测（`-Live`）与多厂商许可（`-SetMultiVendor`） |
| `scripts/engine/engine-agent.ps1` | 拉起外部 CLI 做一次只读审核，写回执 |
| `scripts/engine/window-runner.ps1` | 在可见终端窗口里驱动外部 CLI |
| `scripts/engine/*-model.ps1` | 各 CLI 的可执行文件与模型解析 |
| `scripts/engine/contracts/` | 注入给外部 CLI 的只读 / 可写契约 |

依赖：本机装有并登录 `claude` / `codex` / `agy` 中的至少一个（只有宿主自家时为单侧审核）；Windows PowerShell 5.1。

## 维护

- `scripts/engine/` 下的脚本与 `orchestrator` 技能 `scripts/engine/` 的同名脚本逐字节一致（`agent-fleet.ps1` 只在 orchestrator），改一处同步另一处，改完两边 `Get-FileHash` 对一遍。
- 许可文件的位置与格式由 `engine-probe.ps1` 定，两个技能共用；改格式时两边一起改。
