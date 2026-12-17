# AI-Skills

[English](README.md) | **中文**

个人设计的 Claude Code skills 与 harness 组件仓库。每个技能独立成目录，目录内自带 `SKILL.md`（技能本体）与 `README.md` / `README.zh-CN.md`（作用与使用方式说明，英文默认、中文对照）；使用时把对应目录复制到 `~/.claude/skills/`（用户级）或 `<项目根>/.claude/skills/`（项目级）即可。

## 技能索引

| 技能 | 说明 |
|---|---|
| [orchestrator](orchestrator/README.zh-CN.md) | 任务落地引擎（项目经理模式，原名 `taskforce`）：主 agent 只当 PM，定档、拆包、并行派发宿主 subagent 与三家外援混编（Claude Code / Codex CLI / Antigravity CLI，开工实测可用、按包复杂度选模型），用客观闸门与结构化独立交叉 review 收敛质量，改动归入 P4 pending changelist 交用户拍板；三端都能当 PM 宿主，状态外置到用户级任务板，扛高频上下文压缩 |
| [profiler-analysis](profiler-analysis/README.zh-CN.md) | Unity 性能采样分析：脚本预处理 AI Profiler 导出（C#/Lua CPU、Mono/Lua VM GC、高频调用、GPU 计数器、内存趋势、帧尖刺、界面打开、场景切换），主 agent triage 后每问题派只读 subagent 深挖根因，再派独立 skeptic 对抗验证，产出带 `文件:行` 改法的 P0/P1/P2 报告；随附通用的 Unity 侧配套（AI Profiler 面板/导出器/运行时采集器/无人值守菜单/Lua 后端抽象 + Miku 适配/纯 Lua 打点适配器，无 Lua 工程也能用，见 [unity/](profiler-analysis/unity/README.zh-CN.md)） |
| [ai-workspace-init](ai-workspace-init/README.zh-CN.md) | 项目 AI 模块初始化与串联适配：以项目 `.claude/` 为唯一源，谁发起就适配谁（Claude Code、Codex、Antigravity、Gemini、Cursor、Copilot、OpenCode 或新登记的工具）——skills / rules / agents / commands / workflows 用 junction 链接，hooks 走生成器或 hook 桥，MCP 同步，其余在 `AGENTS.md` 里给出自读清单；按 P4 server 把各工具的项目记忆接到同一个两级索引的共享库（已有记忆先合并），可一次初始化本机同一 P4 server 的全部工作区 |
| [cross-review](cross-review/README.zh-CN.md) | 多模型交叉代码审核：Claude / Codex / Gemini（Claude Code、Codex CLI、Antigravity CLI 皆可作宿主）独立审同一批改动，再按 JSON schema 互相质证到结论收敛，只把经受住交叉检验的问题交给用户；开工先对各 CLI 实测调用，多厂商并行需用户一次性许可（与 orchestrator 共用记录）；默认只审不改 |
| [blueprint-doc](blueprint-doc/README.zh-CN.md) | 技术蓝图文档：把当前工程里已实现的框架沉淀成脱敏的、自包含的 HTML 蓝图（内联 SVG 图，全部 C# 伪代码、不含真实代码），完整到 AI 能据此在别的项目复刻；优先更新已有文档，经过结构校验、脱敏扫描与复刻盲审后存进夸克网盘 |

## 贡献者

- [MitsukiGensei](https://github.com/MitsukiGensei) — 作者与维护者
- [Claude Code](https://github.com/anthropics/claude-code) — 共同作者（技能设计、实现、审核）
- [Codex](https://github.com/openai/codex) — 共同作者（外援开发与交叉审核）

由 AI 协助完成的提交会带 `Co-authored-by` trailer，以便在 GitHub 上归属贡献。
