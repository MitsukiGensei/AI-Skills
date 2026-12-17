# 记忆合并与整理

共享库的条目格式沿用 Claude Code 的约定：一事一文件。

```markdown
---
name: <短横线 slug，与文件名一致>
description: <一行摘要，用于判断相关性，也是二级索引自动补行时的文字>
metadata:
  type: user | feedback | project | reference
---

<事实本身；feedback / project 类接着写 **Why:** 和 **How to apply:** 两行。相关条目用 [[name]] 互链。>
```

## 1. 两级索引

```
<库>/
  MEMORY.md                  一级：每次会话自动加载，只放常驻主题的条目行 + 主题目录表（memory-index 生成）
  decisions/_index.md        二级：frontmatter 里 pinned: true 的主题，行会被抄进一级
  decisions/<条目>.md
  perf/_index.md             二级：任务涉及该主题时才读
  perf/<条目>.md
  <条目>.md                  根目录 = 待归类，一级里单独列出
```

`_index.md` 的 frontmatter：

```markdown
---
name: index-perf
description: 主题索引：性能采样与优化定案——做采样、提优化方案前
title: 性能采样与优化定案
when: 做 Profiler 采样、性能 A/B、提优化方案前（先查已否决清单）
pinned: false
---
```

- 一级要小：只把每次都该看的放进常驻主题（用户裁决、工作区专属事实）。常驻行太多就把其中不必每次看的挪到普通主题。
- 二级每行 `- [标题](文件.md) — 一句钩子`，可以有 `### ` 小分组，同系列条目并成一行、多个链接并列。`memory-index` 只会删悬空行、给缺行的文件补一行（文字取 `description`），不动你手写的行和分组。
- 跨主题引用写相对路径（`../decisions/x.md`）。
- 新主题：建目录 + `_index.md`（照上面的 frontmatter），把条目挪进去，跑 `memory-index`。
- 会话按旧习惯把条目行写进了 `MEMORY.md`：`memory-index` 会把指向主题目录文件的行挪进对应 `_index.md`，指向根目录文件的行留在「待归类」。

### 从扁平索引迁移

```
ai_init memory-index --key <库> --migrate --map <映射.json> --plan    # 预演
ai_init memory-index --key <库> --migrate --map <映射.json>           # 执行（先整库备份）
```

每个 `## 分组` 成为一个主题目录，分组里的行原样保留（链接改成相对新目录）；第一个分组之前的条目行和「待归类」段留在根目录。映射文件按分组标题给出目录名和说明，没给的分组用英文单词或 `topic-<序号>` 当目录名：

```json
{
  "用户裁决 / 工作方式": {"dir": "decisions", "title": "用户裁决 / 工作方式", "when": "任何任务都适用的用户偏好与裁决", "pinned": true},
  "性能采样与优化定案": {"dir": "perf", "title": "性能采样与优化定案", "when": "做采样、提优化方案前", "pinned": false}
}
```

映射文件放在 `~/.claude/shared-memory/.merge/<库>/topic-map.json` 留档。

## 2. 冲突副本

`~/.claude/shared-memory/.merge/<库>/conflicts/<时间>-<来源>/` 下的每个文件，与共享库里同名的文件是同一主题的两个版本（两级库按文件名在整库里找，不论在哪个主题目录）。

1. 两份都读完，按事实逐条比对，不按文件整体取舍。
2. 新的、更具体的、带日期或 CL 号实证的优先；互相矛盾又判断不了的，两条都留，注明来源工作区和日期。
3. 合并结果写回共享库里那个文件，frontmatter 保持一个；`description` 改成能覆盖合并后内容的一句话。
4. 删掉冲突副本。冲突目录空了就一起删。

## 3. 导入 Codex 原生记忆

Codex 的原生记忆在 `~/.codex/memories/`，由 Codex 自己汇编，格式是按任务组织的长段落，不能整段搬。

`import-candidates` 列出的每一段：

1. `--show <id>` 读全文。scope 为 `unknown` 的（没写工作区）先判断是否属于本库的项目，不属于就 `--decision skipped`。
2. 只提炼**跨会话还用得上**的东西：用户偏好与裁决、踩过的坑和正确做法、项目里不显而易见的事实、外部资源指引。不要搬：一次性任务过程、已过时的 CL 状态、代码里一读就知道的结构。
3. 每条先在共享库里找同主题条目（`grep -ril <关键词> ~/.claude/shared-memory/<库>`）：有就把新增的事实补进去，没有才在合适的主题目录新建文件，并在该目录 `_index.md` 加一行。
4. 来自 Codex 的内容在正文末尾注明「来源：Codex 记忆 <日期>」，方便以后追溯。
5. `mark-imported --key <库> <id> --note "<写进了哪些条目>"`；整段都不值得搬的用 `--decision skipped` 并写明理由。
6. 全部处理完跑一次 `memory-index --key <库>`。

Codex 之后再汇编出新内容，段落 id 会变，`import-candidates` 会重新列出；已经搬过的事实这时只需确认没有新增，再标记一次。

## 4. 不要做的事

- 不要把 Codex 的 `~/.codex/memories/` 改成指向共享库，也不要让 Codex 的自动汇编去改写共享库：两边格式和生命周期不同，混在一起会互相覆盖。
- 不要删 `memory.bak-<时间>` 与 `.backup/` 里的备份，除非已逐个核对过：备份里的每个文件在共享库里都有同名文件，且内容相同或已合并。
- 不要用递归删除命令删任何含 junction 的目录，删链接本身只用 `cmd /c rmdir`。
